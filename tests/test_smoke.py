# -*- coding: utf-8 -*-
"""冒烟测试：登录鉴权 + 两个方向的核心链路（不联网、不调用大模型）。

运行：
    python tests/test_smoke.py
"""
import csv as csv_module
import io
import json
import os
import sys
import tempfile
import unittest

TMP = tempfile.mkdtemp(prefix="maturity-test-")
os.environ.setdefault("FLASK_SECRET_KEY", "test-secret")
os.environ["DATA_DB_PATH"] = os.path.join(TMP, "data.db")
os.environ["USER_DB_PATH"] = os.path.join(TMP, "user.db")
os.environ["UPLOAD_DIR"] = os.path.join(TMP, "upload")
os.environ["AI_ENABLED"] = "0"  # 不调用大模型

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import qbank  # noqa: E402
import store  # noqa: E402
from app import app  # noqa: E402
from content import ROLES  # noqa: E402

PASSWORD = store.DEFAULT_PASSWORD


USERNAME_BY_ROLE = {"teacher": "teacher", "education_manager": "education_manager", "student": "student"}


def build_form(role, school=None, likert_value=4):
    """按登录账号的学校组装完整作答：学校附加题只有该校填答者会看到。"""
    account = store.get_account_by_username(USERNAME_BY_ROLE.get(role, role)) or {}
    account_school = (account.get("school") or "").strip()
    form_school = school or account_school or "测试中学"
    data = {"school": form_school, "district": "陕西省西安市", "contact": "13800000000"}
    for q in qbank.questions_for(role, account_school or form_school):
        name = f"q{q['id']}"
        if q["type"] == "multi":
            data[name] = [q["options"][0], q["options"][1]]
        elif q["type"] == "likert":
            data[name] = str(likert_value)
        else:
            data[name] = q["options"][0]
    return data


def wjx_csv_payload(role, school="西安市第X中学"):
    headers = ["序号", "提交答卷时间", "学校名称"] + [q["title"] for q in qbank.questions_for(role, school)]
    row = ["1", "2026-11-24 10:00:00", school]
    for q in qbank.questions_for(role, school):
        if q["type"] == "multi":
            row.append(q["options"][0])
        elif q["type"] == "likert":
            row.append("4")
        else:
            row.append(q["options"][0])
    buf = io.StringIO()
    writer = csv_module.writer(buf)
    writer.writerow(headers)
    writer.writerow(row)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


class MaturityAppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store.init_db()
        store.ensure_default_accounts()
        app.config.update(TESTING=True)
        cls.client = app.test_client()

    # ---------------- 登录与鉴权
    def test_root_redirects_to_login(self):
        client = app.test_client()
        resp = client.get("/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_login_page_lists_default_accounts(self):
        client = app.test_client()
        page = client.get("/login")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        for username in ("teacher", "education_manager", "student", "school", "manager"):
            self.assertIn(username, html)

    def test_wrong_password_rejected(self):
        client = app.test_client()
        resp = client.post("/login", data={"username": "teacher", "password": "wrong"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("账号或密码不正确", resp.get_data(as_text=True))
        self.assertEqual(client.get("/home").status_code, 302)  # 仍未登录

    def test_anonymous_cannot_fill(self):
        client = app.test_client()
        for path in ("/home", "/q/teacher", "/my/records"):
            resp = client.get(path)
            self.assertEqual(resp.status_code, 302, path)
            self.assertIn("/login", resp.headers["Location"])
        resp = client.post("/q/teacher", data=build_form("teacher"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_role_isolation(self):
        client = app.test_client()
        client.post("/login", data={"username": "teacher", "password": PASSWORD})
        self.assertEqual(client.get("/q/student").status_code, 403)
        self.assertEqual(client.get("/evidence").status_code, 403)
        self.assertEqual(client.get("/admin/").status_code, 403)

    def test_home_shows_role_actions(self):
        client = app.test_client()
        client.post("/login", data={"username": "teacher", "password": PASSWORD})
        html = client.get("/home").get_data(as_text=True)
        self.assertIn("填写正式问卷", html)
        self.assertIn("我的答卷与评估结果", html)
        self.assertIn("切换暗色模式", html)

        school = app.test_client()
        school.post("/login", data={"username": "school", "password": PASSWORD})
        html = school.get("/home").get_data(as_text=True)
        self.assertIn("提交学校佐证材料", html)
        self.assertIn("查看材料提交记录", html)

    # ---------------- 问卷：可多次填写、越权查看被拒
    def test_teacher_can_submit_repeatedly(self):
        client = app.test_client()
        client.post("/login", data={"username": "teacher", "password": PASSWORD})

        codes = []
        for value in (5, 3):
            resp = client.post("/q/teacher", data=build_form("teacher", likert_value=value))
            self.assertEqual(resp.status_code, 302, resp.get_data(as_text=True)[:200])
            code = resp.headers["Location"].rsplit("/", 1)[-1]
            codes.append(code)
            page = client.get(resp.headers["Location"])
            self.assertEqual(page.status_code, 200)
            self.assertIn("维度得分", page.get_data(as_text=True))

        first = store.get_submission_by_code(codes[0])
        second = store.get_submission_by_code(codes[1])
        self.assertEqual(first["total"], 100.0)
        self.assertEqual(second["total"], 50.0)
        self.assertEqual(store.get_respondent_by_code(codes[0])["account_id"],
                         store.get_account_by_username("teacher")["id"])

        html = client.get("/my/records").get_data(as_text=True)
        self.assertIn(codes[0], html)
        self.assertIn(codes[1], html)

    def test_incomplete_form_rejected(self):
        client = app.test_client()
        client.post("/login", data={"username": "teacher", "password": PASSWORD})
        resp = client.post("/q/teacher", data={"school": "测试中学"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("未完成", resp.get_data(as_text=True))

    def test_result_access_is_owner_only(self):
        owner = app.test_client()
        owner.post("/login", data={"username": "student", "password": PASSWORD})
        resp = owner.post("/q/student", data=build_form("student", school="权限中学"))
        self.assertEqual(resp.status_code, 302)
        code = resp.headers["Location"].rsplit("/", 1)[-1]

        teacher = app.test_client()
        teacher.post("/login", data={"username": "teacher", "password": PASSWORD})
        self.assertEqual(teacher.get(f"/r/{code}").status_code, 403)

        admin = app.test_client()
        admin.post("/login", data={"username": "manager", "password": PASSWORD})
        self.assertEqual(admin.get(f"/r/{code}").status_code, 200)

    # ---------------- 佐证材料
    def test_school_account_uploads_evidence(self):
        client = app.test_client()
        client.post("/login", data={"username": "school", "password": PASSWORD})
        data = {
            "school": "材料中学", "district": "陕西省", "contact": "张老师", "note": "材料齐全",
            "item1": (io.BytesIO(b"%PDF-1.4 demo"), "1_规划文本.pdf"),
            "item4": (io.BytesIO(b"%PDF-1.4 demo2"), "4_网络参数.pdf"),
        }
        resp = client.post("/evidence", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 302)

        account = store.get_account_by_username("school")
        sets = [s for s in store.list_evidence_sets_by_account(account["id"])
                if s["school"] == "材料中学"]
        self.assertTrue(sets)
        self.assertGreaterEqual(sets[0]["file_count"], 2)

    def test_evidence_extracts_docx_text(self):
        from docx import Document

        doc = Document()
        doc.add_paragraph("学校教学数字化转型三年规划（2026-2028）")
        doc.add_paragraph("目标：实现三个年级智慧课堂常态化应用。")
        buf = io.BytesIO()
        doc.save(buf)
        buf.seek(0)

        client = app.test_client()
        client.post("/login", data={"username": "school", "password": PASSWORD})
        resp = client.post("/evidence", data={"school": "正文提取中学", "item1": (buf, "1_规划文本.docx")},
                           content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 302)

        account = store.get_account_by_username("school")
        sets = [s for s in store.list_evidence_sets_by_account(account["id"])
                if s["school"] == "正文提取中学"]
        self.assertTrue(sets)
        _, files = store.get_evidence_set(sets[0]["id"])
        self.assertTrue(files[0]["text_excerpt"])
        self.assertIn("数字化转型三年规划", files[0]["text_excerpt"])

    def test_evidence_requires_file(self):
        client = app.test_client()
        client.post("/login", data={"username": "school", "password": PASSWORD})
        resp = client.post("/evidence", data={"school": "空提交中学"}, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)

    # ---------------- 管理端
    def test_admin_pages_and_accounts(self):
        client = app.test_client()
        resp = client.post("/login", data={"username": "manager", "password": PASSWORD})
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin", resp.headers["Location"])

        for path in ("/admin/", "/admin/submissions", "/admin/evidence", "/admin/schools",
                     "/admin/accounts", "/admin/settings", "/admin/import"):
            self.assertEqual(client.get(path).status_code, 200, path)

        resp = client.post("/admin/accounts/add",
                           data={"username": "teacher_test", "password": "pw123456",
                                 "role": "teacher", "display_name": "测试教师", "school": "测试中学"})
        self.assertEqual(resp.status_code, 302)
        new_client = app.test_client()
        new_client.post("/login", data={"username": "teacher_test", "password": "pw123456"})
        self.assertEqual(new_client.get("/home").status_code, 200)

        account = store.get_account_by_username("teacher_test")
        client.post(f"/admin/accounts/{account['id']}/reset", data={"password": PASSWORD})
        reset_client = app.test_client()
        reset_client.post("/login", data={"username": "teacher_test", "password": PASSWORD})
        self.assertEqual(reset_client.get("/home").status_code, 200)

        client.post(f"/admin/accounts/{account['id']}/toggle")
        blocked = app.test_client()
        resp = blocked.post("/login", data={"username": "teacher_test", "password": PASSWORD})
        self.assertIn("已停用", resp.get_data(as_text=True))

    def test_exports(self):
        client = app.test_client()
        client.post("/login", data={"username": "manager", "password": PASSWORD})
        resp = client.get("/admin/export/answers.xlsx")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("spreadsheetml", resp.headers["Content-Type"])

        resp = client.get("/admin/export/answers.csv?role=teacher")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("答卷编号", resp.get_data(as_text=True))

        resp = client.get("/admin/export/all.zip")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["Content-Type"], "application/zip")

    # ---------------- 方向2：问卷星导入
    def test_wenjuanxing_import(self):
        self.client.post("/login", data={"username": "manager", "password": PASSWORD})
        before = len(store.submissions_for_export(role="student"))
        payload = wjx_csv_payload("student")
        resp = self.client.post(
            "/admin/import/wjx",
            data={"role": "student", "file": (io.BytesIO(payload), "wjx.csv"),
                  "school": "", "district": "陕西省西安市"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 302)
        after = store.submissions_for_export(role="student")
        self.assertEqual(len(after), before + 1)
        self.assertEqual(after[-1]["channel"], "wenjuanxing")
        self.assertEqual(after[-1]["school"], "西安市第X中学")
        self.assertIsNotNone(after[-1]["total"])

    def test_wenjuanxing_import_with_numbered_headers(self):
        self.client.post("/login", data={"username": "manager", "password": PASSWORD})
        headers = ["序号", "提交答卷时间", "学校名称"]
        row = ["9", "2026-11-24 11:00:00", "带编号中学"]
        for i, q in enumerate(qbank.questions_for("teacher"), start=1):
            headers.append((("%d、" % i) if i % 2 else ("第%d题 " % i)) + q["title"])
            if q["type"] == "multi":
                row.append("|".join(["A." + q["options"][0], "C." + q["options"][2]]))
            elif q["type"] == "likert":
                row.append("4=比较符合")
            else:
                row.append("A." + q["options"][0])

        buf = io.StringIO()
        writer = csv_module.writer(buf)
        writer.writerow(headers)
        writer.writerow(row)
        payload = ("\ufeff" + buf.getvalue()).encode("utf-8")

        before = len(store.submissions_for_export(role="teacher"))
        resp = self.client.post(
            "/admin/import/wjx",
            data={"role": "teacher", "file": (io.BytesIO(payload), "wjx2.csv"),
                  "school": "", "district": "陕西省"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 302)
        after = store.submissions_for_export(role="teacher")
        self.assertEqual(len(after), before + 1)
        answers = json.loads(after[-1]["answers_json"])
        self.assertEqual(answers.get("1"), "男")
        self.assertIsInstance(answers.get("10"), list)
        self.assertEqual(len(answers.get("10")), 2)
        self.assertEqual(answers.get("12"), 4)

    def test_school_summary_groups(self):
        # 该用例可能先于导入用例执行，这里自给自足地保证有一条问卷星数据
        if not any(s["school"] == "西安市第X中学" for s in store.school_summary()):
            self.client.post("/login", data={"username": "manager", "password": PASSWORD})
            self.client.post(
                "/admin/import/wjx",
                data={"role": "student", "file": (io.BytesIO(wjx_csv_payload("student")), "wjx.csv"),
                      "school": "", "district": "陕西省西安市"},
                content_type="multipart/form-data",
            )

        summary = store.school_summary()
        names = [s["school"] for s in summary]
        self.assertIn("西安市第X中学", names)
        entry = next(s for s in summary if s["school"] == "西安市第X中学")
        self.assertIsNotNone(entry["total"])


    # ---------------- 题库：增删改、学校附加题
    def test_admin_can_add_and_edit_questions(self):
        client = app.test_client()
        client.post("/login", data={"username": "manager", "password": PASSWORD})

        before = len(store.list_questions(role="teacher", include_inactive=True))
        resp = client.post("/admin/questions/new", data={
            "role": "teacher", "section": "maturity", "type": "likert",
            "title": "【测试】我会主动向同事分享数字化教学经验。",
            "required": "on", "scored": "on", "dimension": "规划与治理参与",
        })
        self.assertEqual(resp.status_code, 302)
        rows = store.list_questions(role="teacher", include_inactive=True)
        self.assertEqual(len(rows), before + 1)
        added = [q for q in rows if "测试" in q["title"]]
        self.assertTrue(added)
        self.assertEqual(added[0]["scored"], 1)
        self.assertEqual(added[0]["dimension"], "规划与治理参与")

        # 教师问卷里能看到这道题，并参与计分
        teacher = app.test_client()
        teacher.post("/login", data={"username": "teacher", "password": PASSWORD})
        html = teacher.get("/q/teacher").get_data(as_text=True)
        self.assertIn("我会主动向同事分享数字化教学经验", html)

        form = build_form("teacher", likert_value=5, school="题库中学")
        resp = teacher.post("/q/teacher", data=form)
        self.assertEqual(resp.status_code, 302, resp.get_data(as_text=True)[:300])
        code = resp.headers["Location"].rsplit("/", 1)[-1]
        sub = store.get_submission_by_code(code)
        self.assertEqual(sub["total"], 100.0)

        # 编辑题干
        qid = added[0]["id"]
        resp = teacher.post("/admin/questions/%d/edit" % qid, data={
            "role": "teacher", "section": "maturity", "type": "likert",
            "title": "【测试】修改后的题干", "required": "on", "scored": "on",
            "dimension": "规划与治理参与",
        })
        self.assertEqual(resp.status_code, 403)  # 教师无权改题库
        resp = client.post("/admin/questions/%d/edit" % qid, data={
            "role": "teacher", "section": "maturity", "type": "likert",
            "title": "【测试】修改后的题干", "required": "on", "scored": "on",
            "dimension": "规划与治理参与",
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(store.get_question(qid)["title"], "【测试】修改后的题干")

    def test_delete_answered_question_becomes_inactive(self):
        client = app.test_client()
        client.post("/login", data={"username": "manager", "password": PASSWORD})
        rows = [q for q in store.list_questions(role="teacher", include_inactive=True)
                if q["title"].startswith("【测试】")]
        self.assertTrue(rows)
        qid = rows[0]["id"]
        client.post("/admin/questions/%d/delete" % qid)
        row = store.get_question(qid)
        self.assertIsNotNone(row)          # 有过作答 → 保留但停用
        self.assertEqual(row["active"], 0)

    def test_school_scope_question_only_for_that_school(self):
        # 学校账号给本校加一道附加题
        school_client = app.test_client()
        school_client.post("/login", data={"username": "school", "password": PASSWORD})
        store.update_account(store.get_account_by_username("school")["id"], school="附属实验中学")
        resp = school_client.post("/my/questions/new", data={
            "role": "teacher", "section": "basic", "type": "single",
            "title": "【本校】您参加过几次校内数字化教学工作坊？",
            "options_text": "0 次\n1-2 次\n3 次以上", "required": "on",
        })
        self.assertEqual(resp.status_code, 302)

        rows = store.list_questions(role="teacher", scope="school", school="附属实验中学",
                                    include_inactive=True)
        self.assertTrue([q for q in rows if "工作坊" in q["title"]])

        # 学校名匹配的教师能看到；其他学校的教师看不到
        store.update_account(store.get_account_by_username("teacher")["id"], school="附属实验中学")
        teacher = app.test_client()
        teacher.post("/login", data={"username": "teacher", "password": PASSWORD})
        self.assertIn("工作坊", teacher.get("/q/teacher").get_data(as_text=True))

        store.update_account(store.get_account_by_username("student")["id"], school="另一所中学")
        student = app.test_client()
        student.post("/login", data={"username": "student", "password": PASSWORD})
        self.assertNotIn("工作坊", student.get("/q/student").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
