# -*- coding: utf-8 -*-
"""管理端路由：登录、看板、答卷明细、佐证材料、校级汇总、导出、设置、导入。"""
import csv
import io
import json
import os
import re
import zipfile
from flask import (
    Blueprint, abort, current_app, flash, jsonify, redirect, render_template,
    request, send_file, send_from_directory, url_for,
)

import analysis
import auth
import exports
import qbank
import store
from content import EVIDENCE_ACCEPT, EVIDENCE_ITEMS, QUESTIONNAIRES, ROLES, SCHOOL_WEIGHTS, level_of, normalize_text
from exports import NoExcelError, answer_rows, build_all_zip, build_csv, build_xlsx

bp = Blueprint("admin", __name__, url_prefix="/admin")


# 管理端一律要求 admin 身份；登录动作统一走 /login
login_required = auth.admin_required


@bp.route("/login")
def login():
    return redirect(url_for("public.login", next=url_for("admin.dashboard")))


@bp.route("/logout")
def logout():
    auth.logout_account()
    flash("已退出登录", "success")
    return redirect(url_for("public.login"))


# ------------------------------------------------------------------ 看板
@bp.route("/")
@login_required
def dashboard():
    stats = store.dashboard_stats()
    summary = store.school_summary(limit=12)
    return render_template("admin_dashboard.html", stats=stats, summary=summary,
                           roles=ROLES, school_weights=SCHOOL_WEIGHTS,
                           ai_enabled=analysis.AI_ENABLED, ai_model=analysis.AI_MODEL)


# ------------------------------------------------------------------ 答卷
@bp.route("/submissions")
@login_required
def submissions():
    role = request.args.get("role") or ""
    channel = request.args.get("channel") or ""
    school = (request.args.get("school") or "").strip()
    level_code = request.args.get("level") or ""
    rows = store.list_submissions(role=role or None, channel=channel or None,
                                  school=school or None, level_code=level_code or None, limit=300)
    return render_template("admin_submissions.html", rows=rows, roles=ROLES,
                           filters={"role": role, "channel": channel, "school": school, "level": level_code},
                           levels=analysis.LEVELS)


@bp.route("/submissions/<int:submission_id>")
@login_required
def submission_detail(submission_id):
    sub = store.get_submission(submission_id)
    if not sub:
        abort(404)
    answers = json.loads(sub["answers_json"] or "{}")
    scores = analysis.parse_scores(sub["scores_json"]) or analysis.score_submission(sub["role"], answers)
    return render_template("admin_submission_detail.html", sub=sub, scores=scores,
                           rows=answer_rows(sub["role"], answers), role_info=ROLES.get(sub["role"], {}))


@bp.route("/submissions/<int:submission_id>/analyze", methods=["POST"])
@login_required
def submission_analyze(submission_id):
    sub = store.get_submission(submission_id)
    if not sub:
        abort(404)
    answers = json.loads(sub["answers_json"] or "{}")
    scores = analysis.parse_scores(sub["scores_json"]) or analysis.score_submission(sub["role"], answers)
    meta = {"school": sub["school"], "district": sub["district"]}
    text, status, model = analysis.analyze_submission(sub["role"], answers, scores, meta)
    store.update_submission_ai(sub["id"], text, status, model)
    return jsonify({"ok": status != "failed", "status": status, "text": text})


# ------------------------------------------------------------------ 佐证材料
@bp.route("/evidence")
@login_required
def evidence_list():
    sets = store.list_evidence_sets()
    return render_template("admin_evidence.html", sets=sets, items=EVIDENCE_ITEMS)


@bp.route("/evidence/<int:set_id>")
@login_required
def evidence_detail(set_id):
    ev, files = store.get_evidence_set(set_id)
    if not ev:
        abort(404)
    by_item = {}
    for f in files:
        by_item.setdefault(f["item_no"], []).append(f)
    return render_template("admin_evidence_detail.html", ev=ev, files=files, by_item=by_item,
                           items=EVIDENCE_ITEMS)


@bp.route("/evidence/<int:set_id>/analyze", methods=["POST"])
@login_required
def evidence_analyze(set_id):
    ev, files = store.get_evidence_set(set_id)
    if not ev:
        abort(404)
    items = {f["item_no"] for f in files}
    excerpts = [(f["original_name"], f["text_excerpt"] or "") for f in files]
    text, status = analysis.analyze_evidence(ev["school"], items,
                                             [f["original_name"] for f in files],
                                             ev["note"] or "", excerpts)
    if status == "done":
        store.update_evidence_ai(set_id, text, status)
        return jsonify({"ok": True, "status": status, "text": text})
    missing = [str(i) for i in range(1, len(EVIDENCE_ITEMS) + 1) if i not in items]
    fallback = ("一、材料完整性判断：已提交 %d 类材料（清单号 %s），缺失清单号 %s。\n"
                "二、建议优先补充：%s。\n"
                "三、提示：大模型分析暂不可用，以上为规则判断结果。") % (
        len(items), "、".join(str(i) for i in sorted(items)) or "无",
        "、".join(missing) or "无", "、".join(missing[:4]) or "无")
    store.update_evidence_ai(set_id, fallback, "failed")
    return jsonify({"ok": False, "status": status, "text": fallback})


@bp.route("/file/<int:file_id>")
@login_required
def download_file(file_id):
    f = store.get_evidence_file(file_id)
    if not f:
        abort(404)
    return send_from_directory(current_app.config["EVIDENCE_DIR"], f["stored_name"],
                               as_attachment=True, download_name=f["original_name"])


# ------------------------------------------------------------------ 校级汇总
@bp.route("/schools")
@login_required
def schools():
    summary = store.school_summary(limit=200)
    return render_template("admin_schools.html", summary=summary, roles=ROLES,
                           school_weights=SCHOOL_WEIGHTS, analysis_text=None, target=None)


@bp.route("/schools/analyze", methods=["POST"])
@login_required
def school_analyze():
    name = (request.form.get("school") or "").strip()
    summary = store.school_summary(limit=200)
    target = next((s for s in summary if s["school"] == name), None)
    text = None
    if target:
        text, status = analysis.analyze_school(name, target["roles"], {
            "total": round(target["total"], 2) if target["total"] is not None else None,
            "level_code": target["level"]["code"], "level_name": target["level"]["name"],
            "evidence": target["evidence"],
        })
        if not text:
            parts = ["一、总体判断：%s 加权综合得分 %s 分（1–5 分制，%s %s）。" % (
                name, round(target["total"], 2) if target["total"] is not None else "暂无",
                target["level"]["code"], target["level"]["name"])]
            parts.append("二、分角色得分：%s。" % "；".join(
                f"{ROLES.get(r, {}).get('label', r)} {v['avg']:.2f} 分（{v['n']} 份）"
                for r, v in target["roles"].items() if v.get("avg") is not None))
            parts.append("三、材料提交情况：%s。" % ("已提交佐证材料" if target["evidence"] else "尚未提交佐证材料"))
            parts.append("四、建议：大模型分析暂不可用，请先补齐样本不足的角色问卷，并按清单补齐佐证材料。")
            text = "\n".join(parts)
    return render_template("admin_schools.html", summary=summary, roles=ROLES,
                           school_weights=SCHOOL_WEIGHTS, analysis_text=text, target=target)


# ------------------------------------------------------------------ 导出
@bp.route("/export/answers.xlsx")
@login_required
def export_answers_xlsx():
    role = request.args.get("role") or ""
    channel = request.args.get("channel") or ""
    roles = [role] if role in exports.ROLE_ORDER else exports.ROLE_ORDER
    data = {r: store.submissions_for_export(role=r, channel=channel or None) for r in roles}
    try:
        payload = build_xlsx(data)
    except NoExcelError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.submissions"))
    return send_file(io.BytesIO(payload), as_attachment=True,
                     download_name="答卷汇总.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@bp.route("/export/answers.csv")
@login_required
def export_answers_csv():
    role = request.args.get("role") or ""
    channel = request.args.get("channel") or ""
    if role in exports.ROLE_ORDER:
        subs = store.submissions_for_export(role=role, channel=channel or None)
        payload = build_csv(role, subs)
        return send_file(io.BytesIO(payload.encode("utf-8")), as_attachment=True,
                         download_name=f"答卷_{ROLES[role]['short']}.csv", mimetype="text/csv")
    return send_file(io.BytesIO(exports.build_answers_zip()), as_attachment=True,
                     download_name="答卷_分角色.zip", mimetype="application/zip")


@bp.route("/export/all.zip")
@login_required
def export_all():
    payload = build_all_zip(current_app.config["EVIDENCE_DIR"])
    return send_file(io.BytesIO(payload), as_attachment=True,
                     download_name="评估数据_答卷与佐证材料.zip", mimetype="application/zip")


@bp.route("/export/evidence/<int:set_id>.zip")
@login_required
def export_evidence_zip(set_id):
    ev, files = store.get_evidence_set(set_id)
    if not ev:
        abort(404)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            path = os.path.join(current_app.config["EVIDENCE_DIR"], f["stored_name"])
            if os.path.exists(path):
                zf.write(path, arcname=f"{f['item_no']}_{f['original_name']}")
    buf.seek(0)
    return send_file(buf, as_attachment=True,
                     download_name=f"佐证材料_{ev['school']}_{ev['code']}.zip", mimetype="application/zip")


# ------------------------------------------------------------------ 账号管理
@bp.route("/accounts")
@login_required
def accounts():
    return render_template("admin_accounts.html", accounts=store.list_accounts(), roles=ROLES,
                           default_password=store.DEFAULT_PASSWORD)


@bp.route("/accounts/add", methods=["POST"])
@login_required
def account_add():
    username = (request.form.get("username") or "").strip()
    password = (request.form.get("password") or "").strip() or store.DEFAULT_PASSWORD
    role = request.form.get("role") or "teacher"
    if not username:
        flash("请填写账号", "error")
        return redirect(url_for("admin.accounts"))
    if store.get_account_by_username(username):
        flash(f"账号 {username} 已存在", "error")
        return redirect(url_for("admin.accounts"))
    if role not in ROLES:
        flash("身份不合法", "error")
        return redirect(url_for("admin.accounts"))
    store.create_account(username, password, role,
                         (request.form.get("display_name") or "").strip() or username,
                         (request.form.get("school") or "").strip(),
                         (request.form.get("district") or "").strip())
    flash(f"已创建账号 {username}（密码 {password}）", "success")
    return redirect(url_for("admin.accounts"))


@bp.route("/accounts/<int:account_id>/reset", methods=["POST"])
@login_required
def account_reset(account_id):
    password = (request.form.get("password") or "").strip() or store.DEFAULT_PASSWORD
    account = store.get_account(account_id)
    if not account:
        abort(404)
    store.set_account_password(account_id, password)
    flash(f"账号 {account['username']} 的密码已重置为 {password}", "success")
    return redirect(url_for("admin.accounts"))


@bp.route("/accounts/<int:account_id>/toggle", methods=["POST"])
@login_required
def account_toggle(account_id):
    account = store.get_account(account_id)
    if not account:
        abort(404)
    if account["username"] == "manager":
        flash("默认管理员账号不允许停用", "error")
        return redirect(url_for("admin.accounts"))
    status = store.toggle_account(account_id)
    flash(f"账号 {account['username']} 已{'停用' if status == 'disabled' else '启用'}", "success")
    return redirect(url_for("admin.accounts"))


@bp.route("/accounts/import", methods=["POST"])
@login_required
def account_import():
    """批量建账号：CSV 列顺序为 账号,密码,身份,姓名,学校,地区（后三列可空）。"""
    file = request.files.get("file")
    if not file or not file.filename:
        flash("请选择 CSV 文件", "error")
        return redirect(url_for("admin.accounts"))
    try:
        headers, rows = _read_table(file.stream, file.filename)
    except Exception as exc:
        flash(f"读取失败：{exc}", "error")
        return redirect(url_for("admin.accounts"))

    created, skipped = 0, []
    for row in rows:
        if not row or not (row[0] or "").strip():
            continue
        username = row[0].strip()
        password = (row[1] if len(row) > 1 and row[1] else store.DEFAULT_PASSWORD).strip()
        role = (row[2] if len(row) > 2 else "teacher").strip() or "teacher"
        role = {"admin": "admin", "manager": "admin", "教师": "teacher",
                "教学管理者": "education_manager", "管理者": "education_manager",
                "学生": "student", "学校": "school_admin"}.get(role, role)
        if role not in ROLES:
            skipped.append(f"{username}（身份 {role} 不合法）")
            continue
        if store.get_account_by_username(username):
            skipped.append(f"{username}（已存在）")
            continue
        store.create_account(username, password, role,
                             (row[3].strip() if len(row) > 3 and row[3] else username),
                             (row[4].strip() if len(row) > 4 and row[4] else ""),
                             (row[5].strip() if len(row) > 5 and row[5] else ""))
        created += 1

    note = f"创建 {created} 个账号"
    if skipped:
        note += "；跳过：" + "、".join(skipped[:5]) + ("…" if len(skipped) > 5 else "")
    store.add_import("accounts", file.filename, created, note)
    flash(note, "success" if created else "error")
    return redirect(url_for("admin.accounts"))


# ------------------------------------------------------------------ 题库管理
def _question_form_values(form):
    return {
        "role": form.get("role") or "teacher",
        "section": form.get("section") or "basic",
        "type": form.get("type") or "single",
        "title": (form.get("title") or "").strip(),
        "options_text": form.get("options_text") or "",
        "required": bool(form.get("required")),
        "scored": bool(form.get("scored")),
        "dimension": (form.get("dimension") or "").strip() or None,
    }


@bp.route("/questions")
@login_required
def questions():
    role = request.args.get("role") or "teacher"
    if role not in ROLES:
        role = "teacher"
    rows = store.list_questions(role=role, include_inactive=True)
    return render_template("admin_questions.html", role=role, roles=ROLES, rows=rows,
                           dimensions=qbank.dimension_names(role),
                           question_types=qbank.QUESTION_TYPES, sections=qbank.SECTIONS,
                           scope="global", school=None, editing=None,
                           action_url=url_for("admin.question_new"))


@bp.route("/questions/new", methods=["POST"])
@login_required
def question_new():
    values = _question_form_values(request.form)
    qtype = values.pop("type")
    try:
        qbank.create_question(scope="global", school=None, qtype=qtype, **values)
        flash("已新增题目", "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.questions", role=values["role"]))


@bp.route("/questions/<int:question_id>/edit", methods=["GET", "POST"])
@login_required
def question_edit(question_id):
    row = store.get_question(question_id)
    if not row:
        abort(404)
    if request.method == "POST":
        values = _question_form_values(request.form)
        try:
            qbank.update_question(
                question_id, section=values["section"], type=values["type"],
                title=values["title"], required=1 if values["required"] else 0,
                scored=values["scored"], dimension=values["dimension"],
                options_json=qbank._options_payload(values["type"], values["options_text"]),
            )
            flash("已保存修改", "success")
        except ValueError as exc:
            flash(str(exc), "error")
        return redirect(url_for("admin.questions", role=row["role"]))

    return render_template("admin_questions.html", role=row["role"], roles=ROLES,
                           rows=store.list_questions(role=row["role"], include_inactive=True),
                           dimensions=qbank.dimension_names(row["role"]),
                           question_types=qbank.QUESTION_TYPES, sections=qbank.SECTIONS,
                           scope="global", school=None, editing=row,
                           action_url=url_for("admin.question_edit", question_id=question_id))


@bp.route("/questions/<int:question_id>/toggle", methods=["POST"])
@login_required
def question_toggle(question_id):
    row = store.get_question(question_id)
    if not row:
        abort(404)
    store.update_question(question_id, active=0 if row["active"] else 1)
    flash("已" + ("停用" if row["active"] else "启用") + "该题", "success")
    return redirect(url_for("admin.questions", role=row["role"]))


@bp.route("/questions/<int:question_id>/delete", methods=["POST"])
@login_required
def question_delete(question_id):
    row = store.get_question(question_id)
    if not row:
        abort(404)
    answered = store.count_answers_for_question(question_id)
    result = qbank.delete_question(question_id, answered)
    if result == "disabled":
        flash(f"该题已有 {answered} 份答卷引用，已改为停用（不再出现在问卷里，历史答卷仍可查看）", "success")
    else:
        flash("已删除该题", "success")
    return redirect(url_for("admin.questions", role=row["role"]))


@bp.route("/questions/restore", methods=["POST"])
@login_required
def question_restore():
    role = request.form.get("role") or ""
    added = qbank.restore_builtin()
    flash(f"已恢复 {added} 道内置题目" if added else "内置题目都在，无需恢复", "success")
    return redirect(url_for("admin.questions", role=role or "teacher"))


# ------------------------------------------------------------------ 设置
@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    if request.method == "POST":
        keys = request.form.getlist("key")
        for key in keys:
            store.set_link(key, request.form.get(f"label_{key}", key),
                           (request.form.get(f"url_{key}") or "").strip(),
                           (request.form.get(f"note_{key}") or "").strip())
        flash("已保存门户与问卷星链接", "success")
        return redirect(url_for("admin.settings"))
    return render_template("admin_settings.html", links=store.get_links(), roles=ROLES,
                           ai_enabled=analysis.AI_ENABLED, ai_model=analysis.AI_MODEL,
                           base_url=request.url_root.rstrip("/"))


@bp.route("/settings/test-ai", methods=["POST"])
@login_required
def test_ai():
    ok, message = analysis.test_connection()
    return jsonify({"ok": ok, "message": message})


# ------------------------------------------------------------------ 导入
def _read_table(stream, filename):
    """读取 xlsx / csv，返回 (headers, rows)。"""
    name = (filename or "").lower()
    if name.endswith(".xlsx"):
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise RuntimeError("服务器未安装 openpyxl，无法读取 xlsx，请改用 CSV 导入")
        wb = load_workbook(stream, data_only=True, read_only=True)
        ws = wb[wb.sheetnames[0]]
        data = [[("" if c is None else str(c).strip()) for c in row] for row in ws.iter_rows(values_only=True)]
        if not data:
            return [], []
        return data[0], data[1:]

    raw = stream.read()
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise RuntimeError("无法识别文件编码，请另存为 UTF-8 或 xlsx 后重试")
    table = list(csv.reader(io.StringIO(text)))
    if not table:
        return [], []
    return table[0], table[1:]


def _canon(text):
    """规范化题面：去空白标点，去掉“1、”“第10题”一类编号前缀。"""
    s = normalize_text(text)
    s = re.sub(r"^(第)?(\d+)(题)?", "", s)
    # 去掉“A.”“B、”这类选项字母前缀（规范化后标点已移除，只剩字母）
    s = re.sub(r"^[A-Za-z](?=[\u4e00-\u9fff])", "", s)
    return s


def _map_option(value, options):
    """把外部系统的选项文本映射回本系统选项；映射不到时保留原文。"""
    raw = (value or "").strip()
    if not raw:
        return ""
    canon = _canon(raw)
    for opt in options or []:
        if canon == _canon(opt):
            return opt
    for opt in options or []:
        oc = _canon(opt)
        if len(oc) >= 4 and (oc in canon or canon in oc):
            return opt
    return raw


def _split_multi(value, options):
    """拆解多选题的外部取值。选项文本内部也可能有逗号，所以优先按 | ┋ 换行 拆分。"""
    raw = (value or "").strip()
    if not raw:
        return []
    canon = _canon(raw)
    for opt in options or []:
        if _canon(opt) == canon:
            return [opt]
    parts = [p for p in re.split(r"[\n|｜┋]", raw) if p.strip()]
    if len(parts) <= 1:
        parts = [p for p in re.split(r"(?=[A-Za-z][.、．])", raw) if p.strip()]
    if len(parts) <= 1:
        parts = [p for p in re.split(r"[;；]", raw) if p.strip()]
    mapped = [_map_option(p, options) for p in parts]
    return [m for m in mapped if m]


def _match_columns(role, headers):
    """把导入文件的列名匹配到本系统的题号。返回 {列索引: 题目} 与学校列索引。"""
    quiz = qbank.all_questions_for_export(role)
    mapping, school_col = {}, None
    for idx, header in enumerate(headers):
        norm = _canon(header)
        if not norm:
            continue
        raw_norm = normalize_text(header)
        if "学校" in raw_norm and "所在地" not in raw_norm and school_col is None:
            school_col = idx
            continue
        best, best_len = None, 0
        for q in quiz:
            qn = _canon(q["title"])
            if not qn:
                continue
            if qn == norm:
                best, best_len = q, len(qn)
                break
            shorter = min(len(qn), len(norm))
            if shorter >= 4 and (qn in norm or norm in qn) and shorter > best_len:
                best, best_len = q, shorter
        if best is not None:
            mapping[idx] = best
    return mapping, school_col


@bp.route("/import", methods=["GET"])
@login_required
def import_page():
    return render_template("admin_import.html", roles=ROLES, items=EVIDENCE_ITEMS,
                           imports=store.list_imports(), channels=exports.CHANNEL_LABELS)


@bp.route("/import/wjx", methods=["POST"])
@login_required
def import_wjx():
    role = request.form.get("role") or ""
    if role not in exports.ROLE_ORDER:
        flash("请选择要导入的问卷身份", "error")
        return redirect(url_for("admin.import_page"))
    file = request.files.get("file")
    if not file or not file.filename:
        flash("请选择问卷星导出的 Excel 或 CSV 文件", "error")
        return redirect(url_for("admin.import_page"))

    default_school = (request.form.get("school") or "").strip()
    district = (request.form.get("district") or "").strip()
    try:
        headers, rows = _read_table(file.stream, file.filename)
    except Exception as exc:
        flash(f"读取失败：{exc}", "error")
        return redirect(url_for("admin.import_page"))

    mapping, school_col = _match_columns(role, headers)
    if not mapping:
        flash("没有匹配到任何题目，请确认导入文件是该身份的问卷星导出结果", "error")
        return redirect(url_for("admin.import_page"))

    quiz = qbank.all_questions_for_export(role)
    imported, skipped = 0, 0
    for row in rows:
        if not any((c or "").strip() for c in row):
            continue
        answers = {}
        for col_idx, q in mapping.items():
            if col_idx >= len(row):
                continue
            value = (row[col_idx] or "").strip()
            if not value or value in ("(跳过)", "跳过", "未作答"):
                continue
            if q["type"] == "likert":
                digits = re.findall(r"[1-5]", value)
                if not digits:
                    continue
                answers[str(q["id"])] = int(digits[0])
            elif q["type"] == "multi":
                selected = _split_multi(value, q.get("options"))
                if selected:
                    answers[str(q["id"])] = selected
            else:
                answers[str(q["id"])] = _map_option(value, q.get("options"))
        if not answers:
            skipped += 1
            continue
        school = default_school
        if school_col is not None and school_col < len(row) and (row[school_col] or "").strip():
            school = row[school_col].strip()
        school = school or "未标注学校"
        respondent = store.create_respondent(role=role, school=school, district=district,
                                             extra={"import": file.filename})
        scores = analysis.score_submission(role, answers)
        store.add_submission(respondent_id=respondent["id"], role=role, answers=answers,
                             scores=scores, total=scores["total"], level_code=scores["level"]["code"],
                             channel="wenjuanxing", source_note=file.filename, ai_status="none")
        imported += 1

    store.add_import("wjx", file.filename, imported,
                     f"身份={role}；匹配列 {len(mapping)} 个；跳过 {skipped} 行")
    flash(f"导入完成：成功 {imported} 份，跳过 {skipped} 行，匹配到 {len(mapping)} 个题目列", "success")
    return redirect(url_for("admin.import_page"))


@bp.route("/import/evidence", methods=["POST"])
@login_required
def import_evidence():
    school = (request.form.get("school") or "").strip()
    if not school:
        flash("请填写学校名称", "error")
        return redirect(url_for("admin.import_page"))
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        flash("请选择要上传的佐证材料（支持多选，文件名以清单号开头，如 1_规划文本.pdf）", "error")
        return redirect(url_for("admin.import_page"))

    upload_dir = current_app.config["EVIDENCE_DIR"]
    os.makedirs(upload_dir, exist_ok=True)
    item_status, saved = {}, []
    for f in files:
        ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
        if ext not in EVIDENCE_ACCEPT:
            continue
        match = re.match(r"\s*(\d{1,2})", os.path.basename(f.filename))
        item_no = int(match.group(1)) if match else 0
        if not 1 <= item_no <= len(EVIDENCE_ITEMS):
            item_no = 0
        stored = store.new_code("E") + "." + ext
        path = os.path.join(upload_dir, stored)
        f.save(path)
        excerpt = analysis.extract_material_text(path, ext)
        saved.append((item_no, f.filename, stored, os.path.getsize(path), excerpt))
        if item_no:
            item_status[str(item_no)] = "submitted"

    if not saved:
        flash("没有可接受的文件（支持 Word/PDF/图片/zip）", "error")
        return redirect(url_for("admin.import_page"))

    ev = store.create_evidence_set(school=school,
                                   district=(request.form.get("district") or "").strip(),
                                   contact=(request.form.get("contact") or "").strip(),
                                   note=(request.form.get("note") or "后台批量导入").strip(),
                                   item_status=item_status)
    for item_no, original, stored, size, excerpt in saved:
        store.add_evidence_file(ev["id"], item_no, original, stored, size, excerpt)
    store.add_import("evidence", "批量上传", len(saved), school)
    flash(f"已归档 {len(saved)} 个文件到 {school} 的佐证材料（编号 {ev['code']}）", "success")
    return redirect(url_for("admin.evidence_detail", set_id=ev["id"]))
