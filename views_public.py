# -*- coding: utf-8 -*-
"""公开端路由：登录、身份首页、三类问卷、结果页、佐证材料提交。

所有填写与查看动作都必须先登录；账号身份决定能看到什么。
"""
import json
import os
import threading
import uuid

from flask import (
    Blueprint, abort, current_app, flash, redirect, render_template, request, send_from_directory,
    url_for,
)

import analysis
import auth
import qbank
import store
from content import (
    ALLOWED_EVIDENCE_EXT, EVIDENCE_ACCEPT, EVIDENCE_ITEMS, MAX_EVIDENCE_MB,
    QUESTIONNAIRE_ROLES, ROLES,
)
from exports import answer_rows

bp = Blueprint("public", __name__)


def _upload_dir():
    path = current_app.config["EVIDENCE_DIR"]
    os.makedirs(path, exist_ok=True)
    return path


def _can_view(account, owner_account_id):
    """本人或管理员可查看。问卷星导入的数据没有归属账号，仅管理员可看。"""
    if not account:
        return False
    return auth.is_admin(account) or (owner_account_id is not None
                                      and owner_account_id == account["id"])


# ------------------------------------------------------------------ 登录
@bp.route("/")
def index():
    if auth.current_account():
        return redirect(url_for("public.home"))
    return redirect(url_for("public.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if auth.current_account():
        return redirect(url_for("public.home"))

    if request.method == "POST":
        from werkzeug.security import check_password_hash

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        account = store.get_account_by_username(username)

        if not account or not check_password_hash(account["password_hash"], password):
            flash("账号或密码不正确", "error")
        elif account.get("status") != "active":
            flash("该账号已停用，请联系课题组管理员", "error")
        else:
            auth.login_account(account)
            if auth.is_admin(account):
                return redirect(url_for("admin.dashboard"))
            nxt = request.args.get("next")
            return redirect(nxt if nxt and nxt.startswith("/") else url_for("public.home"))

    return render_template("login.html", roles=ROLES)


@bp.route("/model")
def model():
    """公开的评估模型说明页（A1–A3 / B1–B13、AHP 权重与五档区间）。"""
    return render_template("model.html")


_MODEL_DOWNLOADS = {
    "svg": ("eval-model.svg", "中小学教学数字化转型成熟度评估模型图.svg", "image/svg+xml"),
    "docx": ("eval-model.docx", "中小学教学数字化转型成熟度评估模型图.docx",
             "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "pptx": ("eval-model.pptx", "中小学教学数字化转型成熟度评估模型图.pptx",
             "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}


@bp.route("/model/download/<kind>")
def model_download(kind):
    """下载模型图的矢量版、Word 版或可二次编辑的 PPTX 源文件。"""
    item = _MODEL_DOWNLOADS.get(kind)
    if not item:
        abort(404)
    filename, download_name, mimetype = item
    folder = os.path.join(current_app.static_folder, "downloads")
    return send_from_directory(folder, filename, as_attachment=True,
                               download_name=download_name, mimetype=mimetype)


@bp.route("/logout")
def logout():
    auth.logout_account()
    flash("已退出登录", "success")
    return redirect(url_for("public.login"))


# ------------------------------------------------------------------ 身份首页
@bp.route("/home")
@auth.login_required
def home():
    account = auth.current_account()
    if auth.is_admin(account):
        return redirect(url_for("admin.dashboard"))

    role = account["role"]
    links = store.get_links()
    return render_template(
        "home.html",
        account=account,
        role_info=ROLES.get(role, {}),
        submissions=store.list_submissions_by_account(account["id"]),
        materials=(store.list_evidence_sets_by_account(account["id"])
                   if role == "school_admin" else []),
        links=links,
        ext_key="wjx_" + role if role in QUESTIONNAIRE_ROLES else "evidence_collect",
        can_fill=role in QUESTIONNAIRE_ROLES,
    )


# ------------------------------------------------------------------ 问卷
def _collect_answers(questions):
    answers, missing = {}, []
    for q in questions:
        name = f"q{q['id']}"
        if q["type"] == "multi":
            values = [v for v in request.form.getlist(name) if v]
            if values:
                answers[str(q["id"])] = values
            elif q["required"]:
                missing.append(q["no"])
        elif q["type"] == "likert":
            raw = request.form.get(name, "").strip()
            # 0 表示“不清楚”，按缺失值记录，不计分但算已答
            if raw.isdigit() and 0 <= int(raw) <= 5:
                answers[str(q["id"])] = int(raw)
            elif q["required"]:
                missing.append(q["no"])
        elif q["type"] == "text":
            raw = (request.form.get(name) or "").strip()
            if raw:
                answers[str(q["id"])] = raw
            elif q["required"]:
                missing.append(q["no"])
        else:
            raw = request.form.get(name, "").strip()
            if raw:
                answers[str(q["id"])] = raw
            elif q["required"]:
                missing.append(q["no"])
    return answers, missing


@bp.route("/q/<role>", methods=["GET", "POST"])
@auth.login_required
def questionnaire(role):
    account = auth.current_account()
    if role not in QUESTIONNAIRE_ROLES:
        abort(404)
    if account["role"] != role:
        abort(403)

    quiz = qbank.questionnaire(role, school=account.get("school"))
    info = ROLES[role]

    if request.method == "POST":
        school = (request.form.get("school") or "").strip()
        district = (request.form.get("district") or "").strip()
        contact = (request.form.get("contact") or "").strip()
        answers, missing = _collect_answers(quiz["questions"])

        errors = []
        if not school:
            errors.append("请填写学校名称")
        if missing:
            errors.append("还有 %d 道必答题未完成（题号：%s）" % (
                len(missing), "、".join(str(n) for n in missing)))

        if errors:
            return render_template(
                "questionnaire.html", role=role, info=info, quiz=quiz,
                answers=answers, missing=missing, errors=errors,
                form={"school": school, "district": district, "contact": contact},
                account=account,
            ), 400

        if school != (account.get("school") or "") or district != (account.get("district") or ""):
            store.update_account(account["id"], school=school, district=district)

        respondent = store.create_respondent(
            role=role, school=school, district=district, contact=contact,
            account_id=account["id"])
        scores = analysis.score_submission(role, answers, quiz["questions"])
        submission_id = store.add_submission(
            respondent_id=respondent["id"], role=role, answers=answers,
            scores=scores, total=scores["total"], level_code=scores["level"]["code"],
            channel="online",
        )
        meta = {"school": school, "district": district}
        threading.Thread(
            target=_background_analysis,
            args=(submission_id, role, answers, scores, meta, quiz["questions"]), daemon=True
        ).start()
        return redirect(url_for("public.result", code=respondent["code"]))

    return render_template(
        "questionnaire.html", role=role, info=info, quiz=quiz, answers={}, missing=[],
        errors=[], account=account,
        form={"school": account.get("school") or "",
              "district": account.get("district") or "", "contact": ""},
    )


def _background_analysis(submission_id, role, answers, scores, meta, questions=None):
    try:
        text, status, model = analysis.analyze_submission(role, answers, scores, meta, questions)
        store.update_submission_ai(submission_id, text, status, model)
    except Exception as exc:  # 后台线程不能影响提交结果
        print("后台 AI 分析异常：", exc)
        try:
            store.update_submission_ai(submission_id, None, "failed", None)
        except Exception:
            pass


# ------------------------------------------------------------------ 结果页
@bp.route("/r/<code>")
@auth.login_required
def result(code):
    account = auth.current_account()
    sub = store.get_submission_by_code(code)
    if not sub:
        abort(404)
    if not _can_view(account, sub["account_id"]):
        abort(403)
    answers = json.loads(sub["answers_json"] or "{}")
    all_questions = qbank.all_questions_for_export(sub["role"])
    scores = analysis.parse_scores(sub["scores_json"]) or analysis.score_submission(
        sub["role"], answers, all_questions)
    return render_template(
        "result.html", sub=sub, scores=scores, role_info=ROLES.get(sub["role"], {}),
        rows=answer_rows(sub["role"], answers, all_questions),
        likert_count=sum(1 for q in all_questions if q["type"] == "likert"),
    )


@bp.route("/r/<code>/analyze", methods=["POST"])
@auth.login_required
def analyze_now(code):
    account = auth.current_account()
    sub = store.get_submission_by_code(code)
    if not sub:
        return {"ok": False, "msg": "找不到答卷"}, 404
    if not _can_view(account, sub["account_id"]):
        return {"ok": False, "msg": "无权操作"}, 403
    answers = json.loads(sub["answers_json"] or "{}")
    all_questions = qbank.all_questions_for_export(sub["role"])
    scores = analysis.parse_scores(sub["scores_json"]) or analysis.score_submission(
        sub["role"], answers, all_questions)
    meta = {"school": sub["school"], "district": sub["district"]}
    text, status, model = analysis.analyze_submission(sub["role"], answers, scores, meta, all_questions)
    store.update_submission_ai(sub["id"], text, status, model)
    return {"ok": status != "failed", "status": status, "text": text}


@bp.route("/r/<code>/status")
@auth.login_required
def result_status(code):
    account = auth.current_account()
    sub = store.get_submission_by_code(code)
    if not sub:
        return {"ok": False}, 404
    if not _can_view(account, sub["account_id"]):
        return {"ok": False}, 403
    return {"ok": True, "status": sub["ai_status"], "text": sub["ai_analysis"] or ""}


# ------------------------------------------------------------------ 佐证材料
@bp.route("/evidence", methods=["GET", "POST"])
@auth.role_required("school_admin")
def evidence():
    account = auth.current_account()

    if request.method == "POST":
        school = (request.form.get("school") or "").strip()
        district = (request.form.get("district") or "").strip()
        contact = (request.form.get("contact") or "").strip()
        note = (request.form.get("note") or "").strip()
        if not school:
            flash("请填写学校名称", "error")
            return render_template("evidence.html", items=EVIDENCE_ITEMS, form=request.form,
                                   limit_mb=MAX_EVIDENCE_MB, accept=EVIDENCE_ACCEPT,
                                   account=account), 400

        saved, rejected, item_status = [], [], {}
        upload_dir = _upload_dir()
        for item in EVIDENCE_ITEMS:
            files = [f for f in request.files.getlist(f"item{item['no']}") if f and f.filename]
            if files:
                item_status[str(item["no"])] = "submitted"
            for f in files:
                ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
                if ext not in ALLOWED_EVIDENCE_EXT:
                    rejected.append(f"{f.filename}（格式不支持）")
                    continue
                stored = uuid.uuid4().hex + "." + ext
                path = os.path.join(upload_dir, stored)
                f.save(path)
                size = os.path.getsize(path)
                if size > MAX_EVIDENCE_MB * 1024 * 1024:
                    os.remove(path)
                    rejected.append(f"{f.filename}（超过 {MAX_EVIDENCE_MB}MB）")
                    continue
                excerpt = analysis.extract_material_text(path, ext)
                saved.append((item["no"], f.filename, stored, size, excerpt))

        if not saved:
            reason = "；".join(rejected) if rejected else "请至少上传一份材料"
            flash(f"未保存任何文件：{reason}", "error")
            return render_template("evidence.html", items=EVIDENCE_ITEMS, form=request.form,
                                   limit_mb=MAX_EVIDENCE_MB, accept=EVIDENCE_ACCEPT,
                                   account=account), 400

        if school != (account.get("school") or ""):
            store.update_account(account["id"], school=school,
                                 district=district or account.get("district"))
        ev = store.create_evidence_set(school=school, district=district, contact=contact,
                                       note=note, item_status=item_status,
                                       account_id=account["id"])
        for item_no, original, stored, size, excerpt in saved:
            store.add_evidence_file(ev["id"], item_no, original, stored, size, excerpt)
        store.add_import("evidence", "在线提交", len(saved), f"{school} 佐证材料")
        return redirect(url_for("public.evidence_done", code=ev["code"]))

    return render_template("evidence.html", items=EVIDENCE_ITEMS,
                           form={"school": account.get("school") or "",
                                 "district": account.get("district") or "",
                                 "contact": "", "note": ""},
                           limit_mb=MAX_EVIDENCE_MB, accept=EVIDENCE_ACCEPT, account=account)


@bp.route("/evidence/<code>")
@auth.login_required
def evidence_done(code):
    account = auth.current_account()
    ev, files = store.get_evidence_set_by_code(code)
    if not ev:
        abort(404)
    if not _can_view(account, ev["account_id"]):
        abort(403)
    counts = {}
    for f in files:
        counts[f["item_no"]] = counts.get(f["item_no"], 0) + 1
    return render_template("evidence_done.html", ev=ev, files=files, counts=counts,
                           items=EVIDENCE_ITEMS)


@bp.route("/my/records")
@auth.login_required
def my_records():
    account = auth.current_account()
    if auth.is_admin(account):
        return redirect(url_for("admin.dashboard"))
    return render_template(
        "my_records.html", account=account, role_info=ROLES.get(account["role"], {}),
        submissions=store.list_submissions_by_account(account["id"]),
        materials=(store.list_evidence_sets_by_account(account["id"])
                   if account["role"] == "school_admin" else []),
    )


# ------------------------------------------------------------------ 本校附加题（学校账号）
def _own_school(account):
    return (account.get("school") or "").strip()


def _require_own_question(account, question_id):
    row = store.get_question(question_id)
    if not row:
        abort(404)
    if row["scope"] != "school" or (row["school"] or "").strip() != _own_school(account):
        abort(403)
    return row


def _render_school_questions(account, role, editing=None):
    school = _own_school(account)
    rows = store.list_questions(role=role, scope="school", school=school,
                                include_inactive=True) if school else []
    return render_template("school_questions.html", account=account, role=role, roles=ROLES,
                           rows=rows, dimensions=qbank.dimension_names(role),
                           question_types=qbank.QUESTION_TYPES, sections=qbank.SECTIONS,
                           scope="school", school=school, editing=editing)


@bp.route("/my/questions")
@auth.role_required("school_admin")
def school_questions():
    account = auth.current_account()
    role = request.args.get("role") or "teacher"
    if role not in QUESTIONNAIRE_ROLES:
        role = "teacher"
    return _render_school_questions(account, role)


@bp.route("/my/questions/new", methods=["POST"])
@auth.role_required("school_admin")
def school_question_new():
    account = auth.current_account()
    school = _own_school(account)
    role = request.form.get("role") or "teacher"
    if not school:
        flash("请先在「提交学校佐证材料」里填写学校名称", "error")
        return redirect(url_for("public.school_questions", role=role))
    try:
        qbank.create_question(
            role=role,
            section=request.form.get("section") or "basic",
            qtype=request.form.get("type") or "single",
            title=request.form.get("title") or "",
            options_text=request.form.get("options_text") or "",
            required=bool(request.form.get("required")),
            scored=bool(request.form.get("scored")),
            dimension=(request.form.get("dimension") or "").strip() or None,
            scope="school", school=school,
        )
        flash("已新增本校附加题", "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("public.school_questions", role=role))


@bp.route("/my/questions/<int:question_id>/edit", methods=["GET", "POST"])
@auth.role_required("school_admin")
def school_question_edit(question_id):
    account = auth.current_account()
    row = _require_own_question(account, question_id)
    if request.method == "POST":
        try:
            qbank.update_question(
                question_id,
                section=request.form.get("section") or row["section"],
                type=request.form.get("type") or row["type"],
                title=request.form.get("title") or "",
                required=1 if request.form.get("required") else 0,
                scored=bool(request.form.get("scored")),
                dimension=(request.form.get("dimension") or "").strip() or None,
                options_json=qbank._options_payload(request.form.get("type") or row["type"],
                                                    request.form.get("options_text") or ""),
            )
            flash("已保存修改", "success")
        except ValueError as exc:
            flash(str(exc), "error")
        return redirect(url_for("public.school_questions", role=row["role"]))
    return _render_school_questions(account, row["role"], editing=row)


@bp.route("/my/questions/<int:question_id>/toggle", methods=["POST"])
@auth.role_required("school_admin")
def school_question_toggle(question_id):
    account = auth.current_account()
    row = _require_own_question(account, question_id)
    store.update_question(question_id, active=0 if row["active"] else 1)
    flash("已" + ("停用" if row["active"] else "启用") + "该题", "success")
    return redirect(url_for("public.school_questions", role=row["role"]))


@bp.route("/my/questions/<int:question_id>/delete", methods=["POST"])
@auth.role_required("school_admin")
def school_question_delete(question_id):
    account = auth.current_account()
    row = _require_own_question(account, question_id)
    answered = store.count_answers_for_question(question_id)
    result = qbank.delete_question(question_id, answered)
    flash("该题已被作答，已改为停用" if result == "disabled" else "已删除该题", "success")
    return redirect(url_for("public.school_questions", role=row["role"]))
