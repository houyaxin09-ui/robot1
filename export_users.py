import sqlite3
import json

# 连接原用户数据库
conn = sqlite3.connect("user.db")
conn.row_factory = sqlite3.Row
cursor = conn.cursor()

# 读取用户数据
cursor.execute("""
    SELECT id, username, password, role
    FROM users
""")

users = []

for row in cursor.fetchall():
    users.append({
        "legacyId": row["id"],
        "username": row["username"],
        "passwordHash": row["password"],
        "role": row["role"]
    })

conn.close()

# 导出为 JSON 文件
with open("users_export.json", "w", encoding="utf-8") as f:
    json.dump(users, f, ensure_ascii=False, indent=4)

print("用户数据导出完成！")
print("用户数量：", len(users))
print("文件：users_export.json")