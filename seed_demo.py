# -*- coding: utf-8 -*-
"""生成演示数据，方便在本地或演示环境查看看板效果。

用法：
    python seed_demo.py            # 默认 2 所学校 × 每种身份 6 份
    python seed_demo.py --schools "示范一中,示范二中" --count 8

说明：写入的是真实表结构，channel 标记为 online，AI 分析使用规则版本（不调用大模型）。
不想留下数据时，删除 data.db 与 static/upload/evidence 下的文件即可。
"""
import argparse
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import analysis
import qbank
import store
from content import QUESTIONNAIRES

LIKERT_POOL = [
    [5, 5, 4, 5, 4, 5, 5, 4, 5, 4],
    [4, 4, 4, 3, 4, 4, 3, 4, 4, 4],
    [3, 3, 4, 2, 3, 3, 3, 2, 3, 3],
    [4, 5, 4, 4, 5, 4, 4, 4, 5, 4],
]


def make_answers(role, profile):
    answers = {}
    for q in qbank.questions_for(role):
        if q["type"] == "multi":
            answers[str(q["id"])] = random.sample(q["options"], k=min(2, len(q["options"])))
        elif q["type"] == "likert":
            answers[str(q["id"])] = profile.pop(0) if profile else random.randint(3, 5)
        elif q["type"] == "text":
            answers[str(q["id"])] = "（演示数据）学校正在推进平台整合，教师使用意愿较高。"
        else:
            opts = q.get("options") or []
            if opts:
                answers[str(q["id"])] = random.choice(opts)
    return answers


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--schools", default="示范一中,示范二中")
    parser.add_argument("--count", type=int, default=6)
    args = parser.parse_args()

    store.init_db()
    store.ensure_default_accounts()
    qbank.ensure_seed()
    schools = [s.strip() for s in args.schools.split(",") if s.strip()]
    accounts = {role: store.get_account_by_username(username)
                for role, username in (("teacher", "teacher"),
                                       ("education_manager", "education_manager"),
                                       ("student", "student"),
                                       ("school_admin", "school"))}
    total = 0

    for school in schools:
        for role in ("teacher", "education_manager", "student"):
            for _ in range(args.count):
                profile = list(random.choice(LIKERT_POOL))
                answers = make_answers(role, profile)
                scores = analysis.score_submission(role, answers)
                respondent = store.create_respondent(
                    role=role, school=school,
                    district=random.choice(["城市", "县城", "乡镇"]),
                    contact="", account_id=(accounts.get(role) or {}).get("id"))
                text = analysis.fallback_analysis(role, scores, {"school": school})
                store.add_submission(
                    respondent_id=respondent["id"], role=role, answers=answers,
                    scores=scores, total=scores["total"],
                    level_code=scores["level"]["code"], channel="online",
                    ai_analysis=text, ai_status="skipped", ai_model=None,
                )
                total += 1

        ev = store.create_evidence_set(school=school, district="陕西省", contact="教务处",
                                       note="演示数据：材料部分提交",
                                       item_status={str(i): "submitted" for i in range(1, 7)},
                                       account_id=(accounts.get("school_admin") or {}).get("id"))
        for item_no in range(1, 7):
            store.add_evidence_file(ev["id"], item_no, f"{item_no}_演示材料.pdf",
                                    f"demo-{ev['id']}-{item_no}.pdf", 1024)
        print(f"{school}: 答卷 {args.count * 3} 份，佐证材料 1 批（6 项）")

    print(f"完成，共写入 {total} 份答卷。")
    print("查看：python app.py 后打开 http://127.0.0.1:5000/login，用 teacher / school / manager（密码 123456）分别登录")


if __name__ == "__main__":
    main()
