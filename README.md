# 中小学教学数字化转型成熟度评估系统

依据《中小学教学数字化转型成熟度评估系统设计》与四份原始材料（教师版问卷、教学管理者版问卷、学生版问卷、佐证材料提交说明）实现的评估与材料收集平台。

- **先登录、再按身份进入**：账号决定能看到什么，四种身份分别是中小学教师（问卷1）、教学管理者（问卷2）、中小学学生（问卷3）、学校教务处／数字化负责人（佐证材料）；管理员进入管理端。
- **两条收集通道**：
  - 方向1：本系统在线问卷，提交即出成熟度得分（L1 起步期 ~ L5 引领期）+ 维度得分 + 大模型诊断分析。
  - 方向2：问卷星 / 微信小程序收集，导出后在管理端导入，与本系统数据合并统计、统一导出。
- **管理端**：看板、答卷明细、佐证材料、校级汇总与诊断、题库管理、账号管理、Excel/CSV/打包导出、门户链接配置、批量导入。

## 界面预览

| 登录页 | 身份首页（教师） | 结果页（得分 · 维度 · 诊断） |
| --- | --- | --- |
| ![登录页](docs/images/登录页.png) | ![身份首页](docs/images/我的首页.png) | ![结果页](docs/images/结果页.png) |

| 问卷页（桌面） | 账号管理（管理端） | 题库管理（管理端） |
| --- | --- | --- |
| ![问卷页](docs/images/问卷页-桌面.png) | ![账号管理](docs/images/账号管理.png) | ![题库管理](docs/images/题库管理.png) |

| 本校附加题（学校账号） | 首页（暗色模式） |
| --- | --- |
| ![本校附加题](docs/images/本校附加题.png) | ![首页暗色](docs/images/我的首页-暗色.png) |

> 登录进入后的首页按最初版本的样子：居中标题、当前身份、一排按钮（填写问卷／我的答卷／切换暗色模式／退出登录）。

> 截图来自 `python seed_demo.py` 生成的演示数据；结果页的诊断文本在配置 `AI_API_KEY` 后为真实大模型输出，未配置时为规则分析。

## 快速开始

```bash
pip install -r requirements.txt
cp .env.example .env          # 填入 FLASK_SECRET_KEY、AI_API_KEY
python app.py                 # http://127.0.0.1:5000
python tests/test_smoke.py    # 17 项冒烟测试，不联网、不调用大模型
python seed_demo.py           # 可选：写入演示数据，便于查看看板效果
```

### 默认账号（密码均为 `123456`）

| 账号 | 身份 | 登录后进入 |
| --- | --- | --- |
| `teacher` | 中小学教师 | 问卷1 + 我的答卷 |
| `education_manager` | 教学管理者 | 问卷2 + 我的答卷 |
| `student` | 中小学学生 | 问卷3 + 我的答卷 |
| `school` | 学校教务处／数字化负责人 | 佐证材料提交 + 我的材料 |
| `manager` | 系统管理员 | 管理端（含账号管理） |

账号由 `store.ensure_default_accounts()` 在启动时自动创建，已存在则不会重置密码；管理员可在「账号管理」里新增账号、批量导入 CSV、重置密码、停用账号。同一账号可多次填写问卷，每次都生成独立记录与结果。

## 主要路由

| 路由 | 说明 |
| --- | --- |
| `/login`、`/logout` | 登录／退出（未登录访问其他页面会跳回登录页） |
| `/home` | 身份首页：本身份可做的操作 + 我的答卷／材料 |
| `/q/teacher`、`/q/education_manager`、`/q/student` | 在线问卷（仅对应身份可进） |
| `/r/<编号>` | 单份答卷结果（仅本人或管理员） |
| `/evidence` | 佐证材料提交（仅学校账号） |
| `/my/records` | 我的全部答卷与材料 |
'| `/admin/questions` | 题库管理：增删改题目、设计分与维度、停用、恢复内置题（仅 admin） |
| `/my/questions` | 本校附加题管理（仅学校账号，只影响本校填答者） |
| `/admin/*` | 管理端（仅 admin） |'

## 目录结构

```
app.py                     应用入口（create_app / gunicorn app:app）
auth.py                    登录态与权限：login_required / admin_required / role_required
content.py                 题目、维度权重、等级、佐证清单、门户默认配置（唯一题目来源）
analysis.py                成熟度评分 + 大模型分析（单人／校级／佐证材料正文）
store.py                   data.db 建表与查询（账号、答卷、佐证、门户配置、导入记录）
exports.py                 Excel / CSV / 打包导出
views_public.py            登录、身份首页、问卷、结果页、佐证材料提交、我的记录
views_admin.py             管理端全部路由（含账号管理）
templates/                 Jinja 模板（移动端优先，微信内可直接打开）
static/app.css, app.js     全站样式与脚本
tests/test_smoke.py        冒烟测试
docs/                      使用说明、两方向实施说明、界面截图
archive/                   旧版前端（已被新页面取代，仅作备份）
```

## 部署（Render）

- 构建：`pip install -r requirements.txt`
- 启动：取 `Procfile`（`gunicorn app:app --timeout 120 --workers 2 --threads 4`）
- 环境变量：`FLASK_SECRET_KEY`、`AI_API_KEY`（可选 `AI_BASE_URL`、`AI_MODEL`、`AI_ENABLED`）
- 注意：Render 默认磁盘非持久，重新部署会丢失 `data.db` 与 `static/upload/evidence`。
  正式收集期间请定期在管理端「打包下载（答卷+材料）」备份，或挂载 Render Disk 并把
  `DATA_DB_PATH`、`UPLOAD_DIR` 指向挂载目录。
- 首次部署后请立即用 `manager / 123456` 登录，在「账号管理」改掉默认密码。

详细操作见 [docs/使用说明.md](docs/使用说明.md)，两个方向的取舍与集成方式见 [docs/两方向实施说明.md](docs/两方向实施说明.md)。
