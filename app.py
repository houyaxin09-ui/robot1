from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import sqlite3, json, os, requests
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "zhineng_pinggu_2026_secretkey_888"
UPLOAD_FOLDER = "static/upload"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
# 允许上传的附件后缀
ALLOW_ATTACH_EXT = {"pdf", "doc", "docx", "txt"}

# ========== 数据库初始化 ==========
def init_all_db():
    # 用户库 user.db（密码哈希，不存明文）
    db_user = sqlite3.connect("user.db")
    cur_u = db_user.cursor()
    cur_u.execute('''CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT NOT NULL
    )''')
    # 预置三个账号（管理员manager、教师teacher、学生student，密码都是123456）
    cur_u.execute("SELECT * FROM users WHERE username='manager'")
    if not cur_u.fetchone():
        cur_u.execute("INSERT INTO users(username,password,role) VALUES (?,?,?)",
                      ("manager", generate_password_hash("123456"), "manager"))
    cur_u.execute("SELECT * FROM users WHERE username='teacher'")
    if not cur_u.fetchone():
        cur_u.execute("INSERT INTO users(username,password,role) VALUES (?,?,?)",
                      ("teacher", generate_password_hash("123456"), "teacher"))
    cur_u.execute("SELECT * FROM users WHERE username='student'")
    if not cur_u.fetchone():
        cur_u.execute("INSERT INTO users(username,password,role) VALUES (?,?,?)",
                      ("student", generate_password_hash("123456"), "student"))
    db_user.commit()
    db_user.close()

    # 题库+答卷库 questions.db
    db_q = sqlite3.connect("questions.db")
    cur_q = db_q.cursor()
    cur_q.execute('''CREATE TABLE IF NOT EXISTS questions(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT,
        title TEXT,
        A TEXT,B TEXT,C TEXT,D TEXT,
        answer TEXT,
        role TEXT
    )''')
    cur_q.execute('''CREATE TABLE IF NOT EXISTS records(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uid TEXT,
        content TEXT,
        create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    # ========= 新增打分表 score =========
    cur_q.execute('''CREATE TABLE IF NOT EXISTS score(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        record_id INTEGER,
        qid TEXT,
        score REAL,
        comment TEXT,
        create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(record_id, qid)
    )''')
    db_q.commit()
    db_q.close()

init_all_db()

# ========== 路由 ==========
@app.route('/')
def index():
    if "user" not in session:
        return redirect(url_for("login"))
    return render_template("index.html", user_role=session["user"]["role"])

@app.route('/login', methods=["GET","POST"])
def login():
    if request.method == "POST":
        uname = request.form["username"]
        pwd = request.form["password"]
        db = sqlite3.connect("user.db")
        cur = db.cursor()
        cur.execute("SELECT id, password, role FROM users WHERE username=?", (uname,))
        row = cur.fetchone()
        db.close()
        if row and check_password_hash(row[1], pwd):
            session["user"] = {"id": row[0], "role": row[2]}
            return redirect(url_for("index"))
        return "<script>alert('账号或密码错误');location.href='/login'</script>"
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("login"))

# 新增题目
@app.route("/add_question", methods=["POST"])
def add_q():
    d = request.get_json()
    db = sqlite3.connect("questions.db")
    cur = db.cursor()
    cur.execute("INSERT INTO questions(type,title,A,B,C,D,answer,role) VALUES (?,?,?,?,?,?,?,?)",
                (d["type"], d["title"], d["A"], d["B"], d["C"], d["D"], d["answer"], d["role"]))
    db.commit()
    db.close()
    return jsonify({"ok": True})

# 编辑题目
@app.route("/edit_question", methods=["POST"])
def edit_q():
    d = request.get_json()
    db = sqlite3.connect("questions.db")
    cur = db.cursor()
    cur.execute("UPDATE questions SET type=?,title=?,A=?,B=?,C=?,D=?,answer=?,role=? WHERE id=?",
                (d["type"], d["title"], d["A"], d["B"], d["C"], d["D"], d["answer"], d["role"], d["id"]))
    db.commit()
    db.close()
    return jsonify({"ok": True})

# 删除题目
@app.route("/del_question", methods=["POST"])
def del_q():
    d = request.get_json()
    db = sqlite3.connect("questions.db")
    cur = db.cursor()
    cur.execute("DELETE FROM questions WHERE id=?", (d["id"],))
    db.commit()
    db.close()
    return jsonify({"ok": True})

# 获取全部题目
@app.route("/get_questions")
def get_q():
    db = sqlite3.connect("questions.db")
    cur = db.cursor()
    cur.execute("SELECT * FROM questions")
    rows = cur.fetchall()
    db.close()
    res = []
    for r in rows:
        res.append({
            "id": r[0], "type": r[1], "title": r[2],
            "A": r[3], "B": r[4], "C": r[5], "D": r[6], "answer": r[7], "role": r[8]
        })
    return jsonify(res)

# 提交答卷 + AI评语生成
@app.route("/submit_quiz", methods=["POST"])
def submit_quiz():
    ans = json.loads(request.form["answers"])
    qlist = json.loads(request.form["questions"])
    uid = str(session["user"]["id"])
    score_right = 0
    choice_total = 0
    detail_text = ""

    for q in qlist:
        qid = str(q["id"])
        if q["type"] == "choice":
            choice_total += 1
            if ans.get(qid, {}).get("val") == q["answer"]:
                score_right += 1
            detail_text += f"【选择题】{q['title']} 学生选：{ans.get(qid, {}).get('val', '未作答')} 标准答案：{q['answer']}\n"
        else:
            text = ans.get(qid, {}).get("text", "")
            detail_text += f"【主观题】qid:{qid} {q['title']} 回答：{text}"

            # 循环读取当前题所有上传文件 file_{qid}_{idx}
            idx = 0
            while True:
                fname_key = f"file_{qid}_{idx}"
                if fname_key not in request.files:
                    break
                f = request.files[fname_key]
                if f.filename.strip() == "":
                    idx += 1
                    continue
                ext = f.filename.rsplit(".",1)[-1].lower()
                if ext in ALLOW_ATTACH_EXT or ext in {"jpg","jpeg","png","gif","bmp"}:
                    fn = secure_filename(f.filename)
                    save_path = os.path.join(app.config["UPLOAD_FOLDER"], fn)
                    f.save(save_path)
                    url_path = "/" + save_path.replace("\\","/")
                    detail_text += f"|attachPath:{url_path}|attachName:{fn}|"
                idx += 1
            detail_text += "\n"

    rate = 0 if choice_total == 0 else score_right / choice_total
    prompt = f"""
学生本次测评：
选择题一共 {choice_total} 题，答对 {score_right} 题，正确率 {rate:.1%}
学生作答详情：
{detail_text}
请综合选择题正确率和主观回答内容，给出简短专业测评评语。
"""
    try:
        resp = requests.post("http://localhost:11434/api/generate",
                             json={"model": "qwen", "prompt": prompt, "stream": False}, timeout=30)
        ai_text = resp.json()["response"]
    except Exception as e:
        ai_text = f"AI调用失败，请检查Ollama是否启动、qwen模型是否拉取。错误信息：{str(e)}"

    full_report = f"选择题正确率：{rate:.1%}\n\n====AI评语====\n{ai_text}"
    save_content = full_report + "\n【原始作答明细】\n" + detail_text

    db = sqlite3.connect("questions.db")
    cur = db.cursor()
    cur.execute("INSERT INTO records(uid,content) VALUES (?,?)", (uid, save_content))
    db.commit()
    db.close()
    return jsonify({"report": full_report})

# 教师获取答卷记录
@app.route("/get_records")
def get_records():
    # 权限校验：只有教师和管理员可以查看答卷
    if session["user"]["role"] not in ("teacher", "manager"):
        return jsonify([])
    db = sqlite3.connect("questions.db")
    cur = db.cursor()
    cur.execute("SELECT id, uid,content FROM records ORDER BY id DESC")
    rows = cur.fetchall()
    db.close()
    out = [{"id": r[0], "uid": r[1], "content": r[2]} for r in rows]
    return jsonify(out)

# ========== 新增：保存主观题打分 ==========
@app.route("/save_score", methods=["POST"])
def save_score():
    if session["user"]["role"] not in ("teacher", "manager"):
        return jsonify({"ok":False, "msg":"无权限"})
    data = request.get_json()
    record_id = data["record_id"]
    qid = data["qid"]
    score = float(data["score"])
    comment = data.get("comment","")

    db = sqlite3.connect("questions.db")
    cur = db.cursor()
    cur.execute('''INSERT INTO score(record_id,qid,score,comment)
                   VALUES (?,?,?,?)
                   ON CONFLICT(record_id,qid) DO UPDATE SET score=?,comment=?''',
                (record_id, qid, score, comment, score, comment))
    db.commit()
    db.close()
    return jsonify({"ok":True})

# ========== 新增：获取答卷已有的打分 ==========
@app.route("/get_score/<int:record_id>")
def get_score(record_id):
    if session["user"]["role"] not in ("teacher", "manager"):
        return jsonify({})
    db = sqlite3.connect("questions.db")
    cur = db.cursor()
    cur.execute("SELECT qid,score,comment FROM score WHERE record_id=?", (record_id,))
    rows = cur.fetchall()
    db.close()
    res = {}
    for r in rows:
        res[r[0]] = {"score":r[1], "comment":r[2]}
    return jsonify(res)
# ========== 学生：获取本人答卷列表 ==========
@app.route('/api/my_record_list', methods=["GET"])
def my_record_list():
    # 修正session读取方式
    if "user" not in session or session["user"].get("role") != "student":
        return jsonify({"code":403,"msg":"权限不足"})
    stu_id = session["user"]["id"]
    conn = sqlite3.connect("questions.db")
    cur = conn.cursor()
    cur.execute("SELECT id, create_time FROM records WHERE uid = ? ORDER BY id DESC", (str(stu_id),))
    rows = cur.fetchall()
    conn.close()
    data = []
    for r in rows:
        data.append({
            "record_id": r[0],
            "create_time": r[1]
        })
    return jsonify({"code":200,"data":data})

# ========== 学生：查看单条答卷详情（含教师打分评语） ==========
@app.route('/api/my_record_detail/<int:record_id>', methods=["GET"])
def my_record_detail(record_id):
    if "user" not in session or session["user"].get("role") != "student":
        return jsonify({"code":403,"msg":"权限不足"})
    stu_id = session["user"]["id"]
    conn = sqlite3.connect("questions.db")
    cur = conn.cursor()
    # 校验归属，uid存的是字符串
    cur.execute("SELECT content FROM records WHERE id=? AND uid=?", (record_id, str(stu_id)))
    rec = cur.fetchone()
    if not rec:
        conn.close()
        return jsonify({"code":404,"msg":"找不到这条答卷！"})
    content = rec[0]
    # 打分表名字是 score！！不是 score_comment
    cur.execute("SELECT qid, score, comment FROM score WHERE record_id=?", (record_id,))
    comment_rows = cur.fetchall()
    score_map = {}
    for item in comment_rows:
        score_map[item[0]] = {"score": item[1], "comment": item[2]}
    conn.close()
    return jsonify({
        "code": 200,
        "content": content,
        "score_map": score_map
    })


if __name__ == '__main__':
    app.run(debug=True)