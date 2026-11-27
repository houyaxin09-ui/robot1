
import json

source = "private_exports/users_export.json"
target = "private_exports/users_import.jsonl"

with open(source, "r", encoding="utf-8") as f:
    users = json.load(f)

with open(target, "w", encoding="utf-8") as f:
    for user in users:
        f.write(json.dumps(user, ensure_ascii=False) + "\n")

print("用户数据格式转换完成！")
print("转换数量：", len(users))
print("新文件：", target)
