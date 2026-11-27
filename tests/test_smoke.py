# -*- coding: utf-8 -*-
"""冒烟测试：不依赖网络与大模型，覆盖两个方向的核心链路。

运行：
    python tests/test_smoke.py
"""
import csv as csv_module
import io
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

import store  # noqa: E402
from app import app  # noqa: E402
from content import QUESTIONNAIRES, ROLES  # noqa: E402


def build_form(role, school="测试中学", likert_value=4):
    """构造一份完整作答的表单数据。"""
    data = {"school": school, "district": "陕西省西安市", "contact": "13800000000"}
    for q in QUESTIONNAIRES[role]["questions"]:
        name = f"q{q['no']}"
        if q["type"] == "multi":
            data[name] = [q["options"][0], q["options"][1]]
        elif q["type"] == "likert":
            data[name] = str(likert_value)
        else:
            data[name] = q["options"][0]
    return data


def wjx_csv_payload(role, school="西安市第X中学"):
    """生成问卷星风格的导出 CSV（含序号、提交时间、学校名称列）。"""
    headers = ["序号", "提交答卷时间", "学校名称"]
    headers += [q["title"] for q in QUESTIONNAIRES[role]["questions"]]
    row = ["1", "2026-11-24 10:00:00", school]
    for q in QUESTIONNAIRES[role]["questions"]:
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
        store.ensure_admin_account()
        app.config.update(TESTING=True)
        cls.client = app.test_client()

    # ---------------- 公共前置数据
    def _ensure_online_submission(self):
        if store.submissions_for_export(role="teacher"):
            return
        self.client.post("/q/teacher", data=build_form("teacher", likert_value=5))

    def _ensure_imported_submission(self):
        if any(s["channel"] == "wenjuanxing" for s in store.submissions_for_export(role="student")):
            return
        self.client.post(
            "/admin/login", data={"username": "manager", "password": "123456"})
        self.client.post(
            "/admin/import/wjx",
            data={"role": "student", "file": (io.BytesIO(wjx_csv_payload("student")), "wjx.csv"),
                  "school": "", "district": "陕西省西安市"},
            content_type="multipart/form-data",
        )

    # ---------------- 方向1：在线答卷 + 结果
    def test_landing_has_four_roles(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        for role in ROLES.values():
            self.assertIn(role["label"], html)

    def test_questionnaire_render_and_validation(self):
        for role in ("teacher", "education_manager", "student"):
            resp = self.client.get(f"/q/{role}")
            self.assertEqual(resp.status_code, 200)
            self.assertIn(QUESTIONNAIRES[role]["title"], resp.get_data(as_text=True))

        # 缺少必答题时应返回 400 且提示缺题
        resp = self.client.post("/q/teacher", data={"school": "测试中学"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("未完成", resp.get_data(as_text=True))

    def test_full_submission_scores_and_result(self):
        key = "TEST1001"
        resp = self.client.post("/q/teacher", data=build_form("teacher", likert_value=5, school=f"满分中学{key}"))
        self.assertEqual(resp.status_code, 302)
        location = resp.headers["Location"]
        self.assertIn("/r/", location)

        page = self.client.get(location)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("维度得分", html)
        self.assertIn("大模型诊断分析", html)

        code = location.rsplit("/", 1)[-1]
        sub = store.get_submission_by_code(code)
        self.assertIsNotNone(sub)
        self.assertEqual(sub["total"], 100.0)  # 全部选 5 → 100 分
        self.assertEqual(sub["level_code"], "L5")

    def test_unknown_code_is_404(self):
        self.assertEqual(self.client.get("/r/ZZZZZZZZ").status_code, 404)

    # ---------------- 佐证材料
    def test_evidence_upload(self):
        data = {
            "school": "测试中学",
            "district": "陕西省",
            "contact": "张老师",
            "note": "材料齐全",
            "item1": (io.BytesIO(b"%PDF-1.4 demo"), "1_规划文本.pdf"),
            "item4": (io.BytesIO(b"%PDF-1.4 demo2"), "4_网络参数.pdf"),
        }
        resp = self.client.post("/evidence", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 302)
        sets = store.list_evidence_sets()
        self.assertTrue(sets)
        self.assertEqual(sets[0]["file_count"], 2)

    def test_evidence_extracts_docx_text(self):
        """上传 Word 佐证材料时应提取正文，供后续大模型判断材料内容。"""
        from docx import Document

        doc = Document()
        doc.add_paragraph("学校教学数字化转型三年规划（2026-2028）")
        doc.add_paragraph("目标：实现三个年级智慧课堂常态化应用。")
        buf = io.BytesIO()
        doc.save(buf)
        buf.seek(0)

        data = {
            "school": "正文提取中学",
            "item1": (buf, "1_规划文本.docx"),
        }
        resp = self.client.post("/evidence", data=data, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 302)

        sets = [s for s in store.list_evidence_sets() if s["school"] == "正文提取中学"]
        self.assertTrue(sets)
        _, files = store.get_evidence_set(sets[0]["id"])
        self.assertTrue(files[0]["text_excerpt"])
        self.assertIn("数字化转型三年规划", files[0]["text_excerpt"])

    def test_evidence_rejects_empty_submit(self):
        resp = self.client.post("/evidence", data={"school": "测试中学"},
                                content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)

    # ---------------- 管理端
    def test_admin_login_and_pages(self):
        self.assertEqual(self.client.get("/admin/").status_code, 302)  # 未登录跳转
        resp = self.client.post("/admin/login", data={"username": "manager", "password": "123456"})
        self.assertEqual(resp.status_code, 302)
        self._ensure_online_submission()

        for path in ("/admin/", "/admin/submissions", "/admin/evidence", "/admin/schools",
                     "/admin/settings", "/admin/import"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

        sub = store.list_submissions(limit=1)[0]
        self.assertEqual(self.client.get(f"/admin/submissions/{sub['id']}").status_code, 200)

    def test_admin_rejects_wrong_password(self):
        client = app.test_client()
        resp = client.post("/admin/login", data={"username": "manager", "password": "bad"})
        self.assertEqual(resp.status_code, 200)  # 停留在登录页并提示

    def test_exports(self):
        self._ensure_online_submission()
        self.client.post("/admin/login", data={"username": "manager", "password": "123456"})

        resp = self.client.get("/admin/export/answers.xlsx")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("spreadsheetml", resp.headers["Content-Type"])

        resp = self.client.get("/admin/export/answers.csv?role=teacher")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("答卷编号", resp.get_data(as_text=True))

        resp = self.client.get("/admin/export/all.zip")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["Content-Type"], "application/zip")

    # ---------------- 方向2：问卷星导入
    def test_wenjuanxing_import(self):
        self.client.post("/admin/login", data={"username": "manager", "password": "123456"})
        before = len(store.submissions_for_export(role="student"))
        payload = wjx_csv_payload("student", school="西安市第X中学")
        resp = self.client.post(
            "/admin/import/wjx",
            data={"role": "student", "file": (io.BytesIO(payload), "wjx.csv"),
                  "school": "", "district": "陕西省西安市"},
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 302)
        after = store.submissions_for_export(role="student")
        self.assertEqual(len(after), before + 1)
        imported = after[-1]
        self.assertEqual(imported["channel"], "wenjuanxing")
        self.assertEqual(imported["school"], "西安市第X中学")
        self.assertIsNotNone(imported["total"])

    def test_wenjuanxing_import_with_numbered_headers(self):
        """问卷星导出常见“1、您的性别：”“第10题 …”这类带编号列名。"""
        self.client.post("/admin/login", data={"username": "manager", "password": "123456"})
        headers = ["序号", "提交答卷时间", "学校名称"]
        row = ["9", "2026-11-24 11:00:00", "带编号中学"]
        for i, q in enumerate(QUESTIONNAIRES["teacher"]["questions"], start=1):
            prefix = ("%d、" % i) if i % 2 else ("第%d题 " % i)
            headers.append(prefix + q["title"])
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

        import json as json_module
        answers = json_module.loads(after[-1]["answers_json"])
        # 单选题应被映射回本系统的选项原文
        self.assertEqual(answers.get("1"), "男")
        # 多选题应拆成列表并映射
        self.assertIsInstance(answers.get("10"), list)
        self.assertEqual(len(answers.get("10")), 2)
        # 李克特题取数字
        self.assertEqual(answers.get("12"), 4)

    def test_school_summary_groups(self):
        self._ensure_imported_submission()
        summary = store.school_summary()
        names = [s["school"] for s in summary]
        self.assertIn("西安市第X中学", names)
        entry = next(s for s in summary if s["school"] == "西安市第X中学")
        self.assertIsNotNone(entry["total"])
        self.assertIn("student", entry["roles"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
