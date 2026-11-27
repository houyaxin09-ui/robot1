# -*- coding: utf-8 -*-
"""公开端路由：登录、身份首页、三类问卷、结果页、佐证材料提交。

所有填写与查看动作都必须先登录；账号身份决定能看到什么。
"""
import json
import os
import threading
import uuid

from flask import (
    Blueprint, abort, current_app, flash, redirect, render_template, request, url_for,
)

import analysis
import auth
import store
from content import (
    ALLOWED_EVIDENCE_EXT, EVIDENCE_ACCEPT, EVIDENCE_ITEMS, MAX_EVIDENCE_MB,
    QUESTIONNAIRE_ROLES, QUESTIONNAIRES, ROLES, likert_questions,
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
def _collect_answers(role):
    answers, missing = {}, []
    for q in QUESTIONNAIRES[role]["questions"]:
        name = f"q{q['no']}"
        if q["type"] == "multi":
            values = [v for v in request.form.getlist(name) if v]
            if values:
                answers[str(q["no"])] = values
            elif q["required"]:
                missing.append(q["no"])
        elif q["type"] == "likert":
            raw = request.form.get(name, "").strip()
            if raw.isdigit() and 1 <= int(raw) <= 5:
                answers[str(q["no"])] = int(raw)
            elif q["required"]:
                missing.append(q["no"])
        else:
            raw = request.form.get(name, "").strip()
            if raw:
                answers[str(q["no"])] = raw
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

    quiz = QUESTIONNAIRES[role]
    info = ROLES[role]

    if request.method == "POST":
        school = (request.form.get("school") or "").strip()
        district = (request.form.get("district") or "").strip()
        contact = (request.form.get("contact") or "").strip()
        answers, missing = _collect_answers(role)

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
        scores = analysis.score_submission(role, answers)
        submission_id = store.add_submission(
            respondent_id=respondent["id"], role=role, answers=answers,
            scores=scores, total=scores["total"], level_code=scores["level"]["code"],
            channel="online",
        )
        meta = {"school": school, "district": district}
        threading.Thread(
            target=_background_analysis, args=(submission_id, role, answers, scores, meta), daemon=True
        ).start()
        return redirect(url_for("public.result", code=respondent["code"]))

    return render_template(
        "questionnaire.html", role=role, info=info, quiz=quiz, answers={}, missing=[],
        errors=[], account=account,
        form={"school": account.get("school") or "",
              "district": account.get("district") or "", "contact": ""},
    )


def _background_analysis(submission_id, role, answers, scores, meta):
    try:
        text, status, model = analysis.analyze_submission(role, answers, scores, meta)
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
    scores = analysis.parse_scores(sub["scores_json"]) or analysis.score_submission(sub["role"], answers)
    return render_template(
        "result.html", sub=sub, scores=scores, role_info=ROLES.get(sub["role"], {}),
        rows=answer_rows(sub["role"], answers),
        likert_count=len(likert_questions(sub["role"])),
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
    scores = analysis.parse_scores(sub["scores_json"]) or analysis.score_submission(sub["role"], answers)
    meta = {"school": sub["school"], "district": sub["district"]}
    text, status, model = analysis.analyze_submission(sub["role"], answers, scores, meta)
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
