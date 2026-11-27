# -*- coding: utf-8 -*-
"""公开端路由：入口页、三类问卷、结果页、佐证材料提交。"""
import json
import os
import threading
import uuid

from flask import (
    Blueprint, abort, current_app, flash, redirect, render_template, request, url_for,
)
from werkzeug.utils import secure_filename

import analysis
import store
from content import (
    ALLOWED_EVIDENCE_EXT, EVIDENCE_ACCEPT, EVIDENCE_ITEMS, MAX_EVIDENCE_MB,
    QUESTIONNAIRE_ROLES, QUESTIONNAIRES, ROLES, likert_questions, public_roles,
)
from exports import answer_rows

bp = Blueprint("public", __name__)


def _upload_dir():
    path = current_app.config["EVIDENCE_DIR"]
    os.makedirs(path, exist_ok=True)
    return path


# ------------------------------------------------------------------ 入口页
@bp.route("/")
def index():
    stats = store.dashboard_stats()
    role_counts = {role: stats["by_role"].get(role, {}).get("count", 0) for role in ROLES}
    # 学校身份的计数用“材料批次”而不是答卷数
    role_counts["school_admin"] = stats["total_evidence"]
    return render_template(
        "landing.html",
        roles=public_roles(),
        links=store.get_links(),
        role_counts=role_counts,
        total_submissions=stats["total_submissions"],
        total_evidence=stats["total_evidence"],
    )


# ------------------------------------------------------------------ 问卷
def _collect_answers(role):
    """返回 (answers, missing_nos)。缺填的题号会回传给页面。"""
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
def questionnaire(role):
    if role not in QUESTIONNAIRE_ROLES:
        abort(404)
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
            ), 400

        respondent = store.create_respondent(role=role, school=school, district=district, contact=contact)
        scores = analysis.score_submission(role, answers)
        submission_id = store.add_submission(
            respondent_id=respondent["id"], role=role, answers=answers,
            scores=scores, total=scores["total"], level_code=scores["level"]["code"],
            channel="online",
        )
        # 大模型分析放到后台线程，避免提交页等待过久
        meta = {"school": school, "district": district}
        threading.Thread(
            target=_background_analysis, args=(submission_id, role, answers, scores, meta), daemon=True
        ).start()
        return redirect(url_for("public.result", code=respondent["code"]))

    return render_template(
        "questionnaire.html", role=role, info=info, quiz=quiz, answers={}, missing=[],
        errors=[], form={"school": "", "district": "", "contact": ""},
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
def result(code):
    sub = store.get_submission_by_code(code)
    if not sub:
        abort(404)
    answers = json.loads(sub["answers_json"] or "{}")
    scores = analysis.parse_scores(sub["scores_json"]) or analysis.score_submission(sub["role"], answers)
    return render_template(
        "result.html", sub=sub, scores=scores, role_info=ROLES.get(sub["role"], {}),
        rows=answer_rows(sub["role"], answers),
        likert_count=len(likert_questions(sub["role"])),
    )


@bp.route("/r/<code>/analyze", methods=["POST"])
def analyze_now(code):
    sub = store.get_submission_by_code(code)
    if not sub:
        return {"ok": False, "msg": "找不到答卷"}, 404
    answers = json.loads(sub["answers_json"] or "{}")
    scores = analysis.parse_scores(sub["scores_json"]) or analysis.score_submission(sub["role"], answers)
    meta = {"school": sub["school"], "district": sub["district"]}
    text, status, model = analysis.analyze_submission(sub["role"], answers, scores, meta)
    store.update_submission_ai(sub["id"], text, status, model)
    return {"ok": status != "failed", "status": status, "text": text}


@bp.route("/r/<code>/status")
def result_status(code):
    sub = store.get_submission_by_code(code)
    if not sub:
        return {"ok": False}, 404
    return {"ok": True, "status": sub["ai_status"], "text": sub["ai_analysis"] or ""}


# ------------------------------------------------------------------ 佐证材料
@bp.route("/evidence", methods=["GET", "POST"])
def evidence():
    if request.method == "POST":
        school = (request.form.get("school") or "").strip()
        district = (request.form.get("district") or "").strip()
        contact = (request.form.get("contact") or "").strip()
        note = (request.form.get("note") or "").strip()
        if not school:
            flash("请填写学校名称", "error")
            return render_template("evidence.html", items=EVIDENCE_ITEMS, form=request.form,
                                   limit_mb=MAX_EVIDENCE_MB, accept=EVIDENCE_ACCEPT), 400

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
                                   limit_mb=MAX_EVIDENCE_MB, accept=EVIDENCE_ACCEPT), 400

        ev = store.create_evidence_set(school=school, district=district, contact=contact,
                                       note=note, item_status=item_status)
        for item_no, original, stored, size, excerpt in saved:
            store.add_evidence_file(ev["id"], item_no, original, stored, size, excerpt)
        store.add_import("evidence", "在线提交", len(saved), f"{school} 佐证材料")
        return redirect(url_for("public.evidence_done", code=ev["code"]))

    return render_template("evidence.html", items=EVIDENCE_ITEMS, form={},
                           limit_mb=MAX_EVIDENCE_MB, accept=EVIDENCE_ACCEPT)


@bp.route("/evidence/<code>")
def evidence_done(code):
    ev, files = store.get_evidence_set_by_code(code)
    if not ev:
        abort(404)
    counts = {}
    for f in files:
        counts[f["item_no"]] = counts.get(f["item_no"], 0) + 1
    return render_template("evidence_done.html", ev=ev, files=files, counts=counts,
                           items=EVIDENCE_ITEMS)
