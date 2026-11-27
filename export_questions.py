import sqlite3
import json

conn = sqlite3.connect("questions.db")
conn.row_factory = sqlite3.Row
cursor = conn.cursor()

cursor.execute("""
    SELECT id, type, title, A, B, C, D, answer, role
    FROM questions
""")

questions = []

for row in cursor.fetchall():
    questions.append({
        "legacyId": row["id"],
        "type": row["type"],
        "title": row["title"],
        "A": row["A"],
        "B": row["B"],
        "C": row["C"],
        "D": row["D"],
        "answer": row["answer"],
        "role": row["role"]
    })

conn.close()

with open("questions_export.json", "w", encoding="utf-8") as f:
    json.dump(questions, f, ensure_ascii=False, indent=4)

print("题库数据导出完成！")
print("题目数量：", len(questions))
print("文件：questions_export.json")