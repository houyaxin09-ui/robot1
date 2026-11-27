# 中小学教学数字化转型成熟度评估系统

依据《中小学教学数字化转型成熟度评估系统设计》与四份原始材料（教师版问卷、教学管理者版问卷、学生版问卷、佐证材料提交说明）实现的评估与材料收集平台。

- **四种身份**：中小学教师（问卷1）、教学管理者（问卷2）、中小学学生（问卷3）、学校教务处／数字化负责人（佐证材料）。
- **两条通道**：
  - 方向1：本系统在线问卷，提交即出成熟度得分（L1 起步期 ~ L5 引领期）+ 维度得分 + 大模型诊断分析。
  - 方向2：问卷星 / 微信小程序收集，导出后在管理端导入，与本系统数据合并统计、统一导出。
- **管理端**：看板、答卷明细、佐证材料、校级汇总与诊断、Excel/CSV/打包导出、门户链接配置、批量导入。


## 界面预览

| 入口页（四身份 · 两通道） | 结果页（得分 · 维度 · 诊断） | 问卷页（桌面） |
| --- | --- | --- |
| ![入口页](docs/images/入口页.png) | ![结果页](docs/images/结果页.png) | ![问卷页](docs/images/问卷页-桌面.png) |

> 截图来自 `python seed_demo.py` 生成的演示数据；结果页中的诊断文本在配置 `AI_API_KEY` 后为真实大模型输出，未配置时为规则分析。

## 快速开始

```bash
pip install -r requirements.txt
cp .env.example .env          # 填入 FLASK_SECRET_KEY、AI_API_KEY
python app.py                 # http://127.0.0.1:5000
python tests/test_smoke.py    # 12 项冒烟测试，不联网、不调用大模型
python seed_demo.py           # 可选：写入演示数据，便于查看看板效果
```

- 入口页：`/`（四种身份 + 两个通道 + 查回结果）
- 在线问卷：`/q/teacher`、`/q/education_manager`、`/q/student`
- 佐证材料：`/evidence`
- 管理端：`/admin/login`（默认 `manager` / `123456`，请立即修改）

## 目录结构

```
app.py                     应用入口（create_app / gunicorn app:app）
content.py                 题目、维度权重、等级、佐证清单、门户默认配置（唯一题目来源）
analysis.py                成熟度评分 + 大模型分析（单人／校级／佐证材料）
store.py                   data.db 建表与查询（答卷、佐证、门户配置、导入记录）
exports.py                 Excel / CSV / 打包导出
views_public.py            入口页、问卷、结果页、佐证材料提交
views_admin.py             管理端全部路由
templates/                 Jinja 模板（移动端优先，微信内可直接打开）
static/app.css, app.js     全站样式与脚本
tests/test_smoke.py        冒烟测试
docs/                      使用说明、两方向实施说明
archive/                   旧版前端（已被新页面取代，仅作备份）
```

## 部署（Render）

- 构建：`pip install -r requirements.txt`
- 启动：取 `Procfile`（`gunicorn app:app --timeout 120 --workers 2 --threads 4`）
- 环境变量：`FLASK_SECRET_KEY`、`AI_API_KEY`（可选 `AI_BASE_URL`、`AI_MODEL`、`AI_ENABLED`）
- 注意：Render 默认磁盘非持久，重新部署会丢失 `data.db` 与 `static/upload/evidence`。
  正式收集期间请定期在管理端「打包下载（答卷+材料）」备份，或挂载 Render Disk 并把
  `DATA_DB_PATH`、`UPLOAD_DIR` 指向挂载目录。

详细操作见 [docs/使用说明.md](docs/使用说明.md)，两个方向的取舍与集成方式见 [docs/两方向实施说明.md](docs/两方向实施说明.md)。
