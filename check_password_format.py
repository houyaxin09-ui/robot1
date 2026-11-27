
import json

with open("private_exports/users_export.json", "r", encoding="utf-8") as f:
    users = json.load(f)

print("密码哈希算法格式：")

for user in users:
    password_hash = user["passwordHash"]
    method = password_hash.split("$")[0]
    print(user["username"], ":", method)
