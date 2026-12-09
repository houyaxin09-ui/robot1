# -*- coding: utf-8 -*-
"""题库：数据库题库的读取、组装与写操作。

题目不再写死在代码里，而是存在 data.db 的 bank_questions 表：
- scope='global'：公用题库（管理员维护，所有人可见）
- scope='school'：本校附加题（学校账号维护，只对该校填答者可见）
首次启动时用 content.py 的题目做一次播种（builtin=1），之后以数据库为准。
"""
import json

import store
from content import DIMENSIONS, LIKERT_OPTIONS, QUESTIONNAIRES, ROLES

QUESTION_TYPES = {"single": "单选题", "multi": "多选题", "likert": "量表题（1-5）", "text": "开放题"}
SECTIONS = {"basic": "基本情况", "maturity": "成熟度（量表）", "open": "开放题"}


# ------------------------------------------------------------------ 播种
def ensure_seed():
    """题库为空时播种内置题目。返回新增条数。

    用 BEGIN IMMEDIATE 加写锁后再判断是否为空，多 worker 同时启动也不会重复播种。
    """
    conn = store.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT COUNT(*) FROM bank_questions").fetchone()[0] > 0:
            conn.rollback()
            return 0
        added = 0
        for role, quiz in QUESTIONNAIRES.items():
            for q in quiz["questions"]:
                options = None
                if q.get("options"):
                    options = json.dumps(q["options"], ensure_ascii=False)
                conn.execute(
                    "INSERT INTO bank_questions(scope,school,role,section,no,type,title,options_json,"
                    "required,scored,dimension,active,reverse,builtin,created_at)"
                    " VALUES('global',NULL,?,?,?,?,?,?,?,?,?,1,?,1,?)",
                    (role, q["section"], q["no"], q["type"], q["title"], options,
                     1 if q["required"] else 0,
                     1 if (q["type"] == "likert" and q["section"] == "maturity") else 0,
                     q.get("dimension"), 1 if q.get("reverse") else 0, store.now_str()))
                added += 1
        conn.commit()
        return added
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def restore_builtin():
    """把被删掉的内置题按 content.py 补回来（已存在的按题干去重）。"""
    existing = {(q["role"], q["title"]) for q in store.list_questions(include_inactive=True)}
    added = 0
    for role, quiz in QUESTIONNAIRES.items():
        for q in quiz["questions"]:
            if (role, q["title"]) in existing:
                continue
            options = None
            if q.get("options"):
                options = json.dumps(q["options"], ensure_ascii=False)
            store.add_question(
                role=role, section=q["section"], qtype=q["type"], title=q["title"],
                options_json=options, required=1 if q["required"] else 0,
                scored=1 if (q["type"] == "likert" and q["section"] == "maturity") else 0,
                dimension=q.get("dimension"), scope="global", no=q["no"], builtin=1,
                reverse=1 if q.get("reverse") else 0,
            )
            added += 1
    return added


# ------------------------------------------------------------------ 读取
def _parse_options(row):
    if row["type"] == "likert":
        raw = row.get("options_json")
        if raw:
            try:
                return json.loads(raw)
            except (TypeError, ValueError):
                pass
        return LIKERT_OPTIONS
    raw = row.get("options_json")
    if not raw:
        return []
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return []


def to_question(row):
    return {
        "id": row["id"],
        "no": row["no"],
        "section": row["section"],
        "type": row["type"],
        "title": row["title"],
        "options": _parse_options(row),
        "required": bool(row["required"]),
        "scored": bool(row["scored"]),
        "dimension": row["dimension"],
        "reverse": bool(row["reverse"]) if "reverse" in row.keys() else False,
        "scope": row["scope"],
        "school": row["school"],
        "active": bool(row["active"]),
        "builtin": bool(row["builtin"]),
    }


def questions_for(role, school=None, include_inactive=False):
    """取某身份适用的题目：公用题 + （学校名匹配的）本校附加题。"""
    rows = store.list_questions(role=role, include_inactive=include_inactive)
    picked = []
    school_key = (school or "").strip()
    for row in rows:
        if row["scope"] == "global":
            picked.append(row)
        elif school_key and (row["school"] or "").strip() == school_key:
            picked.append(row)
    _SECTION_ORDER = {"basic": 0, "maturity": 1, "open": 2}
    picked.sort(key=lambda r: (_SECTION_ORDER.get(r["section"], 3), r["no"], r["id"]))
    return [to_question(r) for r in picked]


def all_questions_for_export(role):
    """导出用：包含所有范围的题目（含已停用），按 范围/学校/题号 排序，便于对照历史答案。"""
    rows = store.list_questions(role=role, include_inactive=True)
    rows.sort(key=lambda r: (r["scope"] != "global", (r["school"] or ""), r["section"] != "basic", r["no"], r["id"]))
    return [to_question(r) for r in rows]


def questionnaire(role, school=None):
    """组装成模板/评分共用的问卷结构。"""
    base = QUESTIONNAIRES[role]
    return {
        "role": role,
        "title": base["title"],
        "greeting": base["greeting"],
        "section_titles": base["section_titles"],
        "maturity_hint": base["maturity_hint"],
        "questions": questions_for(role, school),
    }


def likert_scored(questions):
    return [q for q in questions if q["type"] == "likert" and q["scored"]]


def dimensions_for(role, questions=None):
    """返回该身份生效的维度（含题目数与权重），供页面展示与评分使用。"""
    questions = questions if questions is not None else questions_for(role)
    out = []
    for cfg in DIMENSIONS.get(role, []):
        items = [q for q in questions if q["type"] == "likert" and q["scored"] and q["dimension"] == cfg["name"]]
        out.append({"name": cfg["name"], "desc": cfg["desc"], "weight": cfg["weight"],
                    "question_ids": [q["id"] for q in items], "count": len(items)})
    return out


def dimension_names(role):
    return [cfg["name"] for cfg in DIMENSIONS.get(role, [])]


# ------------------------------------------------------------------ 写入
def _options_payload(qtype, options_text):
    if qtype == "likert":
        return None
    lines = [line.strip() for line in (options_text or "").splitlines() if line.strip()]
    return json.dumps(lines, ensure_ascii=False)


def create_question(role, section, qtype, title, options_text="", required=True,
                    scored=False, dimension=None, scope="global", school=None, reverse=False):
    if role not in ROLES:
        raise ValueError("身份不合法")
    if section not in SECTIONS:
        raise ValueError("分区不合法")
    if qtype not in QUESTION_TYPES:
        raise ValueError("题型不合法")
    if not (title or "").strip():
        raise ValueError("题干不能为空")
    if qtype in ("single", "multi"):
        options = _options_payload(qtype, options_text)
        if not options or options == "[]":
            raise ValueError("单选/多选题至少要有一个选项")
    elif qtype == "text":
        options = None
    else:
        options = None
        if section == "maturity" and scored and not dimension:
            raise ValueError("计分的量表题必须选择所属维度")
    if section == "basic":
        scored = False
        dimension = None
    return store.add_question(role=role, section=section, qtype=qtype, title=title.strip(),
                              options_json=options, required=1 if required else 0,
                              scored=1 if scored else 0, dimension=dimension,
                              scope=scope, school=school, reverse=1 if reverse else 0)


def update_question(question_id, **kwargs):
    row = store.get_question(question_id)
    if not row:
        raise ValueError("题目不存在")
    section = kwargs.get("section", row["section"])
    qtype = kwargs.get("type", row["type"])
    scored = kwargs.get("scored", bool(row["scored"]))
    dimension = kwargs.get("dimension", row["dimension"])
    if section == "basic":
        scored, dimension = False, None
    if qtype == "likert" and scored and not dimension:
        raise ValueError("计分的量表题必须选择所属维度")
    payload = dict(kwargs)
    if "options_text" in payload:
        payload.pop("options_text")
    if "title" in payload:
        payload["title"] = (payload["title"] or "").strip()
    payload["scored"] = 1 if scored else 0
    payload["dimension"] = dimension
    store.update_question(question_id, **payload)


def delete_question(question_id, answered_count=0):
    """已被作答过的题不物理删除，改为停用，避免历史答卷失去题面。"""
    if answered_count:
        store.update_question(question_id, active=0)
        return "disabled"
    store.delete_question(question_id)
    return "deleted"
