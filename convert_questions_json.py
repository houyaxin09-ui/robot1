
import json

source = "private_exports/questions_export.json"
target = "private_exports/questions_import.json"

with open(source, "r", encoding="utf-8") as f:
    questions = json.load(f)

with open(target, "w", encoding="utf-8") as f:
    for question in questions:
        f.write(json.dumps(question, ensure_ascii=False) + "\n")

print("题库格式转换完成！")
print("题目数量：", len(questions))
print("文件：", target)
