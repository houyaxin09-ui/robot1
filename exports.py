# -*- coding: utf-8 -*-
"""导出：答卷 Excel / CSV、佐证材料压缩包。

题目一律来自数据库题库；导出时会带上该身份的全部题目（含已停用、含各校附加题），
以保证历史答案里出现的题号都能找到题面。
"""
import csv
import io
import json
import os
import zipfile

import qbank
import store
from content import EVIDENCE_ITEMS, ROLES

try:  # 可选依赖
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    HAS_EXCEL = True
except Exception:  # pragma: no cover
    Workbook = None
    HAS_EXCEL = False


class NoExcelError(RuntimeError):
    pass


ROLE_ORDER = ("teacher", "education_manager", "student")
CHANNEL_LABELS = {"online": "本系统在线填写", "wenjuanxing": "问卷星", "import": "批量导入"}


def _answers_dict(row):
    try:
        return json.loads(row["answers_json"] or "{}")
    except (TypeError, ValueError):
        return {}


def answer_rows(role, answers, questions=None):
    """把作答整理成 [(题号, 题干, 答案文本, 分区)]，用于页面展示与导出。"""
    questions = questions if questions is not None else qbank.all_questions_for_export(role)
    norm = {str(k): v for k, v in (answers or {}).items()}
    rows = []
    for q in questions:
        raw = norm.get(str(q["id"]))
        if raw in (None, "", []):
            continue
        if isinstance(raw, list):
            text = "、".join(str(x) for x in raw)
        elif q["type"] == "likert":
            text = f"{raw}"
        else:
            text = str(raw)
        rows.append((q["no"], q["title"], text, q["section"]))
    return rows


def _level_text(row):
    from content import level_of

    try:
        level = level_of(row["total"])
    except Exception:
        return ""
    return f"{level['code']} {level['name']}" if row["total"] is not None else ""


def headers_for(role, questions=None):
    questions = questions if questions is not None else qbank.all_questions_for_export(role)
    heads = ["答卷编号", "身份", "学校", "地区", "联系方式", "收集渠道", "提交时间", "综合得分", "成熟度等级"]
    for q in questions:
        prefix = "第一部分" if q["section"] == "basic" else "第二部分"
        scope = ""
        if q["scope"] == "school":
            scope = "（本校附加）"
        heads.append(f"{prefix}第{q['no']}题{scope} {q['title']}")
    heads += ["维度得分", "AI分析"]
    return heads


def rows_for(role, subs, questions=None):
    questions = questions if questions is not None else qbank.all_questions_for_export(role)
    out = []
    for row in subs:
        answers = _answers_dict(row)
        line = [
            row["code"], ROLES.get(role, {}).get("label", role), row["school"] or "",
            row["district"] or "", row["contact"] or "",
            CHANNEL_LABELS.get(row["channel"], row["channel"]),
            row["created_at"], row["total"], _level_text(row),
        ]
        for q in questions:
            raw = answers.get(str(q["id"]))
            if isinstance(raw, list):
                raw = "、".join(str(x) for x in raw)
            line.append("" if raw is None else raw)
        scores = []
        try:
            for d in json.loads(row["scores_json"] or "{}").get("dimensions", []):
                if d.get("score") is not None:
                    scores.append(f"{d['name']}:{d['score']}")
        except (TypeError, ValueError):
            pass
        line.append("；".join(scores))
        line.append(row["ai_analysis"] or "")
        out.append(line)
    return out


def build_csv(role, subs, questions=None):
    questions = questions if questions is not None else qbank.all_questions_for_export(role)
    buf = io.StringIO()
    buf.write("\ufeff")  # Excel 直接打开不乱码
    writer = csv.writer(buf)
    writer.writerow(headers_for(role, questions))
    writer.writerows(rows_for(role, subs, questions))
    return buf.getvalue()


def build_xlsx(submissions_by_role):
    """submissions_by_role: {role: [row, ...]} → xlsx bytes。"""
    if not HAS_EXCEL:
        raise NoExcelError("缺少 openpyxl，无法生成 Excel，可改用 CSV 导出")

    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="1F4E79")
    head_font = Font(color="FFFFFF", bold=True)

    summary = wb.create_sheet("汇总")
    summary.append(["身份", "样本数", "平均综合得分", "最高", "最低", "备注"])
    for cell in summary[1]:
        cell.fill, cell.font = head_fill, head_font
    for role in ROLE_ORDER:
        subs = submissions_by_role.get(role) or []
        totals = [s["total"] for s in subs if s["total"] is not None]
        summary.append([
            ROLES.get(role, {}).get("label", role), len(subs),
            round(sum(totals) / len(totals), 1) if totals else "",
            max(totals) if totals else "", min(totals) if totals else "",
            CHANNEL_LABELS.get(subs[0]["channel"], "") if subs else "暂无数据",
        ])

    for role in ROLE_ORDER:
        subs = submissions_by_role.get(role) or []
        if not subs:
            continue
        questions = qbank.all_questions_for_export(role)
        ws = wb.create_sheet(ROLES.get(role, {}).get("short", role)[:20])
        ws.append(headers_for(role, questions))
        for cell in ws[1]:
            cell.fill, cell.font = head_fill, head_font
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        for line in rows_for(role, subs, questions):
            ws.append(line)
        widths = [12, 12, 18, 10, 14, 16, 20, 10, 12]
        widths += [28] * max(0, len(questions)) + [30, 60]
        for idx, width in enumerate(widths[:len(headers_for(role, questions))], start=1):
            ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width
        ws.freeze_panes = "A2"

    # 佐证材料清单
    sets = store.list_evidence_sets()
    if sets:
        ws = wb.create_sheet("佐证材料")
        heads = ["材料编号", "学校", "地区", "联系人", "提交时间"] + \
                [f"{item['no']}.{item['title']}" for item in EVIDENCE_ITEMS]
        ws.append(heads)
        for cell in ws[1]:
            cell.fill, cell.font = head_fill, head_font
            cell.alignment = Alignment(wrap_text=True)
        for s in sets:
            _, files = store.get_evidence_set(s["id"])
            counts = {}
            for f in files:
                counts[f["item_no"]] = counts.get(f["item_no"], 0) + 1
            ws.append([s["code"], s["school"], s["district"] or "", s["contact"] or "",
                       s["created_at"]] + [counts.get(item["no"], 0) for item in EVIDENCE_ITEMS])
        ws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def build_answers_zip():
    """仅答卷：按身份分文件（无 openpyxl 时用 CSV）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for role in ROLE_ORDER:
            subs = store.submissions_for_export(role=role)
            if not subs:
                continue
            name = f"答卷_{ROLES.get(role, {}).get('short', role)}.csv"
            zf.writestr(name, build_csv(role, subs))
    buf.seek(0)
    return buf.getvalue()


def build_all_zip(upload_dir=None):
    """全部数据：答卷 + 佐证材料文件 + 清单。"""
    buf = io.BytesIO()
    submissions_by_role = {role: store.submissions_for_export(role=role) for role in ROLE_ORDER}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        try:
            zf.writestr("答卷汇总.xlsx", build_xlsx(submissions_by_role))
        except NoExcelError:
            for role in ROLE_ORDER:
                subs = submissions_by_role.get(role) or []
                if subs:
                    zf.writestr(f"答卷_{ROLES.get(role, {}).get('short', role)}.csv", build_csv(role, subs))

        manifest = ["材料编号\t学校\t地区\t联系人\t提交时间\t清单号\t文件名"]
        for s in store.list_evidence_sets():
            _, files = store.get_evidence_set(s["id"])
            for f in files:
                manifest.append(f"{s['code']}\t{s['school']}\t{s['district'] or ''}\t{s['contact'] or ''}"
                                f"\t{s['created_at']}\t{f['item_no']}\t{f['original_name']}")
                path = os.path.join(upload_dir or "", f["stored_name"])
                if os.path.exists(path):
                    zf.write(path, arcname=f"佐证材料/{s['code']}_{f['item_no']}_{f['original_name']}")
        zf.writestr("佐证材料清单.tsv", "\n".join(manifest))
    buf.seek(0)
    return buf.getvalue()
