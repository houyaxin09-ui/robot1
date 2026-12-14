# -*- coding: utf-8 -*-
"""数据层：data.db 建表与常用查询。

设计要点
- 账号仍保存在原有的 user.db（管理员登录用），不破坏旧数据。
- 业务数据统一放在 data.db：答卷主体 respondents、答卷 submissions、
  佐证材料 evidence_sets / evidence_files、门户配置 portal_links、导入记录 imports。
- 所有时间统一使用本地时间字符串，便于导出与人工核对。
"""
import json
import os
import secrets
import sqlite3
from datetime import datetime

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DB = os.getenv("DATA_DB_PATH") or os.path.join(BASE_DIR, "data.db")
USER_DB = os.getenv("USER_DB_PATH") or os.path.join(BASE_DIR, "user.db")

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect(path=DATA_DB):
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def new_code(prefix="", length=8):
    return prefix + "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


# ------------------------------------------------------------------ 建表
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    display_name TEXT,
    school TEXT,
    district TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS bank_questions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL DEFAULT 'global',      -- global=公用题库 / school=本校附加题
    school TEXT,
    role TEXT NOT NULL,
    section TEXT NOT NULL,                     -- basic / maturity
    no INTEGER NOT NULL,                       -- 题号（同一身份同一范围内递增）
    type TEXT NOT NULL,                        -- single / multi / likert
    title TEXT NOT NULL,
    options_json TEXT,
    required INTEGER DEFAULT 1,
    scored INTEGER DEFAULT 0,                  -- 是否计入成熟度得分
    dimension TEXT,                            -- 计分题所属指标（B1–B13，见 content.INDICATORS）
    active INTEGER DEFAULT 1,
    reverse INTEGER DEFAULT 0,                 -- 是否反向计分
    builtin INTEGER DEFAULT 0,                 -- 是否为系统内置题（恢复默认时用）
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS respondents(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER,
    code TEXT UNIQUE NOT NULL,
    role TEXT NOT NULL,
    school TEXT,
    district TEXT,
    contact TEXT,
    extra_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS submissions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    respondent_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT 'online',   -- online / wenjuanxing / import
    answers_json TEXT NOT NULL,
    scores_json TEXT,
    total REAL,
    level_code TEXT,
    ai_analysis TEXT,
    ai_status TEXT DEFAULT 'none',            -- none / pending / done / failed
    ai_model TEXT,
    source_note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence_sets(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER,
    code TEXT UNIQUE NOT NULL,
    school TEXT NOT NULL,
    district TEXT,
    contact TEXT,
    note TEXT,
    item_status_json TEXT,
    ai_analysis TEXT,
    ai_status TEXT DEFAULT 'none',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence_files(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id INTEGER NOT NULL,
    item_no INTEGER NOT NULL,
    original_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    size INTEGER DEFAULT 0,
    text_excerpt TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS portal_links(
    key TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    url TEXT,
    note TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS imports(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    filename TEXT,
    rows INTEGER DEFAULT 0,
    note TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_submissions_role ON submissions(role);
CREATE INDEX IF NOT EXISTS idx_submissions_created ON submissions(created_at);
CREATE INDEX IF NOT EXISTS idx_evidence_files_set ON evidence_files(set_id);
CREATE INDEX IF NOT EXISTS idx_bank_scope ON bank_questions(scope, school, role);
"""


def _ensure_column(conn, table, column, ddl):
    cols = [row[1] for row in conn.execute("PRAGMA table_info(%s)" % table)]
    if column not in cols:
        conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, ddl))


def init_db(portal_defaults=None):
    conn = connect()
    conn.executescript(SCHEMA)
    # 旧库升级：早期版本没有账号关联字段
    _ensure_column(conn, "respondents", "account_id", "INTEGER")
    _ensure_column(conn, "evidence_sets", "account_id", "INTEGER")
    _ensure_column(conn, "evidence_files", "text_excerpt", "TEXT")
    _ensure_column(conn, "bank_questions", "reverse", "INTEGER DEFAULT 0")
    conn.executescript(
        "CREATE INDEX IF NOT EXISTS idx_respondents_account ON respondents(account_id);"
        "CREATE INDEX IF NOT EXISTS idx_evidence_account ON evidence_sets(account_id);")
    if portal_defaults:
        for item in portal_defaults:
            conn.execute(
                "INSERT OR IGNORE INTO portal_links(key,label,url,note,updated_at) VALUES(?,?,?,?,?)",
                (item["key"], item["label"], item.get("url", ""), item.get("note", ""), now_str()),
            )
    conn.commit()
    conn.close()


# ------------------------------------------------------------------ 答卷主体
def create_respondent(role, school="", district="", contact="", extra=None, account_id=None):
    conn = connect()
    try:
        for _ in range(6):
            code = new_code()
            try:
                cur = conn.execute(
                    "INSERT INTO respondents(account_id,code,role,school,district,contact,extra_json,created_at)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (account_id, code, role, school, district, contact,
                     json.dumps(extra or {}, ensure_ascii=False), now_str()),
                )
                conn.commit()
                return conn.execute("SELECT * FROM respondents WHERE id=?", (cur.lastrowid,)).fetchone()
            except sqlite3.IntegrityError:
                continue
        raise RuntimeError("生成答卷编号失败，请重试")
    finally:
        conn.close()


def get_respondent(respondent_id):
    conn = connect()
    try:
        return conn.execute("SELECT * FROM respondents WHERE id=?", (respondent_id,)).fetchone()
    finally:
        conn.close()


def get_respondent_by_code(code):
    conn = connect()
    try:
        return conn.execute("SELECT * FROM respondents WHERE code=?", (code.upper(),)).fetchone()
    finally:
        conn.close()


# ------------------------------------------------------------------ 答卷
def add_submission(respondent_id, role, answers, scores=None, total=None, level_code=None,
                   channel="online", source_note="", ai_analysis=None, ai_status="none", ai_model=None):
    conn = connect()
    try:
        cur = conn.execute(
            "INSERT INTO submissions(respondent_id,role,channel,answers_json,scores_json,total,"
            "level_code,ai_analysis,ai_status,ai_model,source_note,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (respondent_id, role, channel,
             json.dumps(answers, ensure_ascii=False),
             json.dumps(scores, ensure_ascii=False) if scores is not None else None,
             total, level_code, ai_analysis, ai_status, ai_model, source_note, now_str()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_submission(submission_id):
    conn = connect()
    try:
        row = conn.execute(
            "SELECT s.*, r.code AS code, r.school AS school, r.district AS district,"
            " r.contact AS contact, r.account_id AS account_id"
            " FROM submissions s JOIN respondents r ON r.id=s.respondent_id"
            " WHERE s.id=?", (submission_id,)).fetchone()
        return row
    finally:
        conn.close()


def get_submission_by_code(code):
    conn = connect()
    try:
        return conn.execute(
            "SELECT s.*, r.code AS code, r.school AS school, r.district AS district,"
            " r.contact AS contact, r.account_id AS account_id"
            " FROM submissions s JOIN respondents r ON r.id=s.respondent_id"
            " WHERE r.code=?", (code.upper(),)).fetchone()
    finally:
        conn.close()


def update_submission_ai(submission_id, text, status, model=None):
    conn = connect()
    try:
        conn.execute("UPDATE submissions SET ai_analysis=?, ai_status=?, ai_model=? WHERE id=?",
                     (text, status, model, submission_id))
        conn.commit()
    finally:
        conn.close()


def _where(filters):
    clauses, params = [], []
    for key, value in filters.items():
        if value:
            clauses.append(f"{key}=?")
            params.append(value)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def list_submissions(role=None, channel=None, school=None, level_code=None, limit=500, offset=0):
    where, params = _where({"s.role": role, "s.channel": channel, "s.level_code": level_code})
    if school:
        where = (where + " AND " if where else " WHERE ") + "r.school LIKE ?"
        params.append(f"%{school}%")
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT s.*, r.code AS code, r.school AS school, r.district AS district,"
            " r.contact AS contact, r.account_id AS account_id"
            " FROM submissions s JOIN respondents r ON r.id=s.respondent_id"
            + where + " ORDER BY s.id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset)).fetchall()
        return rows
    finally:
        conn.close()


def submissions_for_export(role=None, channel=None):
    where, params = _where({"s.role": role, "s.channel": channel})
    conn = connect()
    try:
        return conn.execute(
            "SELECT s.*, r.code AS code, r.school AS school, r.district AS district, r.contact AS contact"
            " FROM submissions s JOIN respondents r ON r.id=s.respondent_id"
            + where + " ORDER BY s.id ASC", params).fetchall()
    finally:
        conn.close()



def list_submissions_by_account(account_id, limit=100):
    """某个账号提交过的全部答卷（由新到旧）。"""
    conn = connect()
    try:
        return conn.execute(
            "SELECT s.*, r.code AS code, r.school AS school, r.district AS district,"
            " r.contact AS contact, r.account_id AS account_id"
            " FROM submissions s JOIN respondents r ON r.id=s.respondent_id"
            " WHERE r.account_id=? ORDER BY s.id DESC LIMIT ?",
            (account_id, limit)).fetchall()
    finally:
        conn.close()


def list_evidence_sets_by_account(account_id, limit=50):
    conn = connect()
    try:
        return conn.execute(
            "SELECT e.*, COUNT(f.id) AS file_count FROM evidence_sets e"
            " LEFT JOIN evidence_files f ON f.set_id=e.id"
            " WHERE e.account_id=? GROUP BY e.id ORDER BY e.id DESC LIMIT ?",
            (account_id, limit)).fetchall()
    finally:
        conn.close()



# ------------------------------------------------------------------ 题库
QUESTION_FIELDS = ("scope", "school", "role", "section", "no", "type", "title",
                   "options_json", "required", "scored", "dimension", "active",
                   "reverse", "builtin")


def _question_dict(row):
    return dict(row) if row is not None else None


def count_questions():
    conn = connect()
    try:
        return conn.execute("SELECT COUNT(*) FROM bank_questions").fetchone()[0]
    finally:
        conn.close()


def list_questions(role=None, scope=None, school=None, include_inactive=False,
                   only_school_scope=False):
    clauses, params = [], []
    if role:
        clauses.append("role=?")
        params.append(role)
    if scope:
        clauses.append("scope=?")
        params.append(scope)
    if school is not None:
        clauses.append("(school IS NULL OR school=?)")
        params.append(school)
    if only_school_scope:
        clauses.append("scope='school'")
    if not include_inactive:
        clauses.append("active=1")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT * FROM bank_questions" + where + " ORDER BY section='maturity', no, id",
            params).fetchall()
        return [_question_dict(r) for r in rows]
    finally:
        conn.close()


def get_question(question_id):
    conn = connect()
    try:
        return _question_dict(
            conn.execute("SELECT * FROM bank_questions WHERE id=?", (question_id,)).fetchone())
    finally:
        conn.close()


def next_question_no(role, scope="global", school=None, section=None):
    conn = connect()
    try:
        sql = "SELECT MAX(no) FROM bank_questions WHERE role=? AND scope=?"
        params = [role, scope]
        if scope == "school":
            sql += " AND school=?"
            params.append(school)
        if section:
            sql += " AND section=?"
            params.append(section)
        row = conn.execute(sql, params).fetchone()
        return (row[0] or 0) + 1
    finally:
        conn.close()


def add_question(role, section, qtype, title, options_json=None, required=1,
                 scored=0, dimension=None, scope="global", school=None,
                 no=None, builtin=0, active=1, reverse=0):
    if no is None:
        no = next_question_no(role, scope, school)
    conn = connect()
    try:
        cur = conn.execute(
            "INSERT INTO bank_questions(scope,school,role,section,no,type,title,options_json,"
            "required,scored,dimension,active,reverse,builtin,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (scope, school, role, section, no, qtype, title, options_json,
             int(required), int(scored), dimension, int(active), int(reverse), int(builtin), now_str()))
        conn.commit()
        return conn.execute("SELECT * FROM bank_questions WHERE id=?", (cur.lastrowid,)).fetchone()
    finally:
        conn.close()


def update_question(question_id, **fields):
    allowed = {"role", "section", "no", "type", "title", "options_json", "required",
               "scored", "dimension", "active", "school", "scope", "reverse"}
    sets, params = [], []
    for key, value in fields.items():
        if key in allowed:
            sets.append(key + "=?")
            params.append(value)
    if not sets:
        return
    params.append(question_id)
    conn = connect()
    try:
        conn.execute("UPDATE bank_questions SET " + ", ".join(sets) + " WHERE id=?", params)
        conn.commit()
    finally:
        conn.close()


def delete_question(question_id):
    conn = connect()
    try:
        conn.execute("DELETE FROM bank_questions WHERE id=?", (question_id,))
        conn.commit()
    finally:
        conn.close()



def count_answers_for_question(question_id):
    """统计有多少份答卷引用过该题（答案以题目 id 为键）。"""
    conn = connect()
    try:
        pattern = '%"' + str(question_id) + '":%'
        return conn.execute(
            "SELECT COUNT(*) FROM submissions WHERE answers_json LIKE ?", (pattern,)).fetchone()[0]
    finally:
        conn.close()


# ------------------------------------------------------------------ 统计
def dashboard_stats():
    conn = connect()
    try:
        stats = {
            "total_submissions": conn.execute("SELECT COUNT(*) FROM submissions").fetchone()[0],
            "total_evidence": conn.execute("SELECT COUNT(*) FROM evidence_sets").fetchone()[0],
            "total_files": conn.execute("SELECT COUNT(*) FROM evidence_files").fetchone()[0],
            "by_role": {},
            "by_channel": {},
            "by_level": {},
            "schools": conn.execute(
                "SELECT COUNT(DISTINCT school) FROM respondents WHERE school IS NOT NULL AND school<>''"
            ).fetchone()[0],
            "recent": conn.execute(
                "SELECT s.id, s.role, s.channel, s.total, s.level_code, s.created_at, r.school, r.code"
                " FROM submissions s JOIN respondents r ON r.id=s.respondent_id"
                " ORDER BY s.id DESC LIMIT 8").fetchall(),
            "ai_pending": conn.execute(
                "SELECT COUNT(*) FROM submissions WHERE ai_status IN ('pending','failed')").fetchone()[0],
        }
        for row in conn.execute(
                "SELECT role, COUNT(*), AVG(total) FROM submissions GROUP BY role"):
            stats["by_role"][row[0]] = {"count": row[1], "avg": row[2]}
        for row in conn.execute(
                "SELECT channel, COUNT(*) FROM submissions GROUP BY channel"):
            stats["by_channel"][row[0]] = row[1]
        for row in conn.execute(
                "SELECT level_code, COUNT(*) FROM submissions WHERE level_code IS NOT NULL GROUP BY level_code"):
            stats["by_level"][row[0]] = row[1]
        return stats
    finally:
        conn.close()


def school_summary(limit=200):
    """按学校聚合三类问卷的平均分，并给出加权总分。"""
    from content import SCHOOL_WEIGHTS, level_of

    conn = connect()
    try:
        rows = conn.execute(
            "SELECT r.school AS school, s.role AS role, AVG(s.total) AS avg_score, COUNT(*) AS n"
            " FROM submissions s JOIN respondents r ON r.id=s.respondent_id"
            " WHERE r.school IS NOT NULL AND r.school<>'' AND s.total IS NOT NULL"
            " GROUP BY r.school, s.role").fetchall()
        evidence = {r[0] for r in conn.execute(
            "SELECT DISTINCT school FROM evidence_sets WHERE school IS NOT NULL")}
    finally:
        conn.close()

    schools = {}
    for row in rows:
        entry = schools.setdefault(row["school"], {"school": row["school"], "roles": {}})
        entry["roles"][row["role"]] = {"avg": row["avg_score"], "n": row["n"]}

    summary = []
    for name, entry in schools.items():
        weighted, weight_sum = 0.0, 0.0
        for role, weight in SCHOOL_WEIGHTS.items():
            info = entry["roles"].get(role)
            if info:
                weighted += info["avg"] * weight
                weight_sum += weight
        total = weighted / weight_sum if weight_sum else None
        summary.append({
            "school": name,
            "roles": entry["roles"],
            "total": total,
            "level": level_of(total),
            "evidence": name in evidence,
        })
    summary.sort(key=lambda x: (x["total"] is None, -(x["total"] or 0)))
    return summary[:limit]


# ------------------------------------------------------------------ 佐证材料
def create_evidence_set(school, district="", contact="", note="", item_status=None, account_id=None):
    conn = connect()
    try:
        for _ in range(6):
            code = new_code("S")
            try:
                cur = conn.execute(
                    "INSERT INTO evidence_sets(account_id,code,school,district,contact,note,"
                    "item_status_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (account_id, code, school, district, contact, note,
                     json.dumps(item_status or {}, ensure_ascii=False), now_str()),
                )
                conn.commit()
                return conn.execute("SELECT * FROM evidence_sets WHERE id=?", (cur.lastrowid,)).fetchone()
            except sqlite3.IntegrityError:
                continue
        raise RuntimeError("生成材料编号失败，请重试")
    finally:
        conn.close()


def add_evidence_file(set_id, item_no, original_name, stored_name, size=0, text_excerpt=""):
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO evidence_files(set_id,item_no,original_name,stored_name,size,text_excerpt,created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (set_id, item_no, original_name, stored_name, size, text_excerpt, now_str()))
        conn.commit()
    finally:
        conn.close()


def list_evidence_sets():
    conn = connect()
    try:
        return conn.execute(
            "SELECT e.*, COUNT(f.id) AS file_count FROM evidence_sets e"
            " LEFT JOIN evidence_files f ON f.set_id=e.id GROUP BY e.id ORDER BY e.id DESC").fetchall()
    finally:
        conn.close()


def get_evidence_set(set_id):
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM evidence_sets WHERE id=?", (set_id,)).fetchone()
        files = conn.execute(
            "SELECT * FROM evidence_files WHERE set_id=? ORDER BY item_no, id", (set_id,)).fetchall()
        return row, files
    finally:
        conn.close()


def get_evidence_set_by_code(code):
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM evidence_sets WHERE code=?", (code.upper(),)).fetchone()
        if not row:
            return None, []
        files = conn.execute(
            "SELECT * FROM evidence_files WHERE set_id=? ORDER BY item_no, id", (row["id"],)).fetchall()
        return row, files
    finally:
        conn.close()


def get_evidence_file(file_id):
    conn = connect()
    try:
        return conn.execute("SELECT * FROM evidence_files WHERE id=?", (file_id,)).fetchone()
    finally:
        conn.close()


def update_evidence_ai(set_id, text, status):
    conn = connect()
    try:
        conn.execute("UPDATE evidence_sets SET ai_analysis=?, ai_status=? WHERE id=?",
                     (text, status, set_id))
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------ 门户配置
def get_links():
    conn = connect()
    try:
        return {row["key"]: dict(row) for row in conn.execute("SELECT * FROM portal_links")}
    finally:
        conn.close()


def set_link(key, label, url, note=""):
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO portal_links(key,label,url,note,updated_at) VALUES(?,?,?,?,?)"
            " ON CONFLICT(key) DO UPDATE SET label=excluded.label,url=excluded.url,"
            " note=excluded.note,updated_at=excluded.updated_at",
            (key, label, url, note, now_str()))
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------ 导入记录
def add_import(kind, filename, rows, note=""):
    conn = connect()
    try:
        conn.execute("INSERT INTO imports(kind,filename,rows,note,created_at) VALUES(?,?,?,?,?)",
                     (kind, filename, rows, note, now_str()))
        conn.commit()
    finally:
        conn.close()


def list_imports(limit=20):
    conn = connect()
    try:
        return conn.execute("SELECT * FROM imports ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    finally:
        conn.close()


# ------------------------------------------------------------------ 账号（data.db）
DEFAULT_ACCOUNTS = (
    ("manager", "admin", "系统管理员"),
    ("teacher", "teacher", "中小学教师"),
    ("education_manager", "education_manager", "教学管理者"),
    ("student", "student", "中小学学生"),
    ("school", "school_admin", "学校教务处／数字化负责人"),
)
DEFAULT_PASSWORD = "123456"


def _account_row(row):
    return dict(row) if row is not None else None


def create_account(username, password, role, display_name="", school="", district=""):
    from werkzeug.security import generate_password_hash

    username = (username or "").strip()
    if not username:
        raise ValueError("账号不能为空")
    conn = connect()
    try:
        cur = conn.execute(
            "INSERT INTO accounts(username,password_hash,role,display_name,school,district,status,created_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (username, generate_password_hash(password or DEFAULT_PASSWORD), role,
             display_name or username, school, district, "active", now_str()))
        conn.commit()
        return conn.execute("SELECT * FROM accounts WHERE id=?", (cur.lastrowid,)).fetchone()
    finally:
        conn.close()


def get_account(account_id):
    conn = connect()
    try:
        return _account_row(conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone())
    finally:
        conn.close()


def get_account_by_username(username):
    conn = connect()
    try:
        return _account_row(
            conn.execute("SELECT * FROM accounts WHERE username=?", ((username or "").strip(),)).fetchone())
    finally:
        conn.close()


def list_accounts(role=None):
    conn = connect()
    try:
        if role:
            rows = conn.execute("SELECT * FROM accounts WHERE role=? ORDER BY id", (role,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM accounts ORDER BY id").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def set_account_password(account_id, password):
    from werkzeug.security import generate_password_hash

    conn = connect()
    try:
        conn.execute("UPDATE accounts SET password_hash=? WHERE id=?",
                     (generate_password_hash(password or DEFAULT_PASSWORD), account_id))
        conn.commit()
    finally:
        conn.close()


def update_account(account_id, display_name=None, school=None, district=None, role=None):
    fields, params = [], []
    for name, value in (("display_name", display_name), ("school", school),
                        ("district", district), ("role", role)):
        if value is not None:
            fields.append(name + "=?")
            params.append(value)
    if not fields:
        return
    params.append(account_id)
    conn = connect()
    try:
        conn.execute("UPDATE accounts SET " + ", ".join(fields) + " WHERE id=?", params)
        conn.commit()
    finally:
        conn.close()


def toggle_account(account_id):
    conn = connect()
    try:
        row = conn.execute("SELECT status FROM accounts WHERE id=?", (account_id,)).fetchone()
        if not row:
            return None
        new_status = "disabled" if row["status"] == "active" else "active"
        conn.execute("UPDATE accounts SET status=? WHERE id=?", (new_status, account_id))
        conn.commit()
        return new_status
    finally:
        conn.close()


def touch_login(account_id):
    conn = connect()
    try:
        conn.execute("UPDATE accounts SET last_login_at=? WHERE id=?", (now_str(), account_id))
        conn.commit()
    finally:
        conn.close()


def ensure_default_accounts():
    """建好固定账号（密码 123456），已存在则不改密码；并发启动时安全。"""
    created = []
    for username, role, display in DEFAULT_ACCOUNTS:
        if get_account_by_username(username):
            continue
        try:
            create_account(username, DEFAULT_PASSWORD, role, display)
            created.append(username)
        except sqlite3.IntegrityError:
            continue
    return created


# ------------------------------------------------------------------ 账号（沿用 user.db）
def ensure_admin_account(username="manager", password="123456"):
    from werkzeug.security import generate_password_hash

    conn = sqlite3.connect(USER_DB)
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL)""")
        row = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if row:
            conn.execute("UPDATE users SET role='admin' WHERE username=?", (username,))
        else:
            conn.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                         (username, generate_password_hash(password), "admin"))
        conn.commit()
    finally:
        conn.close()


def get_user(username):
    conn = sqlite3.connect(USER_DB)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    finally:
        conn.close()
