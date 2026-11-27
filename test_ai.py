
import os
import requests
from dotenv import load_dotenv

# 读取项目根目录下的 .env
load_dotenv()

api_key = os.getenv("AI_API_KEY")

if not api_key:
    print("测试失败：没有读取到 AI_API_KEY")
    raise SystemExit(1)

print("正在连接腾讯云 TokenHub...")

url = "https://tokenhub.tencentmaas.com/v1/chat/completions"

headers = {
    "Authorization": f"Bearer {api_key}",
    "Content-Type": "application/json"
}

data = {
    "model": "hy4-flash",
    "messages": [
        {
            "role": "system",
            "content": "你是一名专业的智能交互系统评价助手。"
        },
        {
            "role": "user",
            "content": "请只回复：腾讯云 AI 接口连接成功，评语生成正常。"
        }
    ],
    "stream": False
}

try:
    response = requests.post(
        url,
        headers=headers,
        json=data,
        timeout=60
    )

    print("HTTP 状态码：", response.status_code)

    response.raise_for_status()

    result = response.json()
    ai_text = result["choices"][0]["message"]["content"]

    print("\nAI 返回内容：")
    print(ai_text)

    print("\n测试成功！腾讯云 API 可以正常使用。")

except requests.exceptions.HTTPError:
    print("API 请求失败，请检查模型权限、API Key 或接口配置。")
    print("服务器返回：", response.text[:1500])

except requests.exceptions.RequestException as e:
    print("网络请求失败：", str(e))

except (KeyError, IndexError, ValueError) as e:
    print("返回数据格式异常：", str(e))
