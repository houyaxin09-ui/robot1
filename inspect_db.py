
import sqlite3

files = [
    "questions.db",
    "questions - 副本.db"
]

for filename in files:
    print("\n" + "=" * 50)
    print("数据库：", filename)

    conn = sqlite3.connect(filename)
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, type, title, A, B, C, D, answer, role
        FROM questions
    """)

    rows = cursor.fetchall()

    for row in rows:
        print("\n题目ID：", row[0])
        print("题目类型：", row[1])
        print("题目内容：", row[2])
        print("选项：", row[3:7])
        print("答案：", row[7])
        print("角色：", row[8])

    conn.close()

print("\n检查完成")
