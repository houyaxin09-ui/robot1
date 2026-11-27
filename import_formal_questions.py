# -*- coding: utf-8 -*-
"""把 content.py 中的正式问卷同步到 questions.db 的 formal_questions 表（旧数据结构）。

新系统以 content.py 为唯一题目来源，这个脚本只是为了让历史数据库、
旧脚本（导出、核对）仍然能读到同一套题目，避免两处题目不一致。

用法：
    python import_formal_questions.py
"""
import json
import os
import sqlite3

from content import LIKERT_OPTIONS, QUESTIONNAIRES

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.getenv("LEGACY_QUESTIONS_DB") or os.path.join(BASE_DIR, "questions.db")

TYPE_MAP = {"single": "single_choice", "multi": "multiple_choice", "likert": "likert"}


def rows_from_content():
    rows = []
    for role, quiz in QUESTIONNAIRES.items():
        for q in quiz["questions"]:
            options = None
            if q["type"] == "likert":
                options = [o["label"] for o in LIKERT_OPTIONS]
            elif q.get("options"):
                options = q["options"]
            rows.append((
                role,
                q["section"],
                q["no"],
                TYPE_MAP.get(q["type"], q["type"]),
                q["title"],
                json.dumps(options, ensure_ascii=False) if options else None,
                1 if q["required"] else 0,
                1 if q["type"] == "likert" and q["section"] == "maturity" else 0,
                json.dumps({"scale": [1, 2, 3, 4, 5]}, ensure_ascii=False)
                if q["type"] == "likert" and q["section"] == "maturity" else None,
            ))
    return rows


def main():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='formal_questions'")
    if not cur.fetchone():
        cur.execute("""
            CREATE TABLE formal_questions(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                section TEXT,
                question_no INTEGER NOT NULL,
                type TEXT NOT NULL,
                title TEXT NOT NULL,
                options_json TEXT,
                required INTEGER DEFAULT 1,
                score_enabled INTEGER DEFAULT 0,
                score_config_json TEXT,
                UNIQUE(role, question_no)
            )
        """)

    rows = rows_from_content()
    cur.executemany("""
        INSERT INTO formal_questions
        (role, section, question_no, type, title, options_json, required, score_enabled, score_config_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(role, question_no) DO UPDATE SET
            section=excluded.section,
            type=excluded.type,
            title=excluded.title,
            options_json=excluded.options_json,
            required=excluded.required,
            score_enabled=excluded.score_enabled,
            score_config_json=excluded.score_config_json
    """, rows)
    conn.commit()

    print(f"已同步 {len(rows)} 道题到 {DB_PATH}")
    for role in QUESTIONNAIRES:
        cur.execute("SELECT COUNT(*) FROM formal_questions WHERE role=?", (role,))
        print(f"  {role}: {cur.fetchone()[0]} 题")
    conn.close()


if __name__ == "__main__":
    main()
