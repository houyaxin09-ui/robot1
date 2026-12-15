# 中小学教学数字化转型成熟度评估系统 V1.0

面向中小学校的教学数字化转型成熟度测评系统。四类身份（教师 / 教学管理者 / 学生 / 学校教务处）分别登录，
填写对应问卷或提交佐证材料，系统按 AHP 加权的三层十三指标模型算分，判定 L1–L5 等级，并生成诊断文字；管理端可按学校汇总、按身份导出。

## 一、题库（2026-12-09 完善版）

| 身份 | 基本情况 | 量表 | 其他 | 合计 |
| --- | --- | --- | --- | --- |
| 中小学教师 `teacher` | 11 题 | 43 题（6 档：不清楚 + 1–5） | — | **54 题** |
| 教学管理者 `education_manager` | 11 题 | 26 题（6 档） | 开放题 1 题 | **38 题** |
| 中小学学生 `student` | 4 题 | 19 题（第 18 题反向计分） | — | **23 题** |
| 学校教务处 `school_admin` | — | — | 佐证材料 **15 项**清单 | — |

题库合计 **115 题**，首次启动自动写入数据库，之后可在管理端「题库管理」增删改。

## 一（续）、评估模型（AHP 三层十三指标）

- **A1 支撑条件（输入层，权重 0.184）**：B1 发展规划、B2 统筹保障、B3 数字化基础设施、B4 数字化教学资源、B5 教学数据治理
- **A2 教学实践（过程层，权重 0.548）**：B6 教学内容创新、B7 教学组织转型、B8 教学模式转型、B9 教学流程转型、B10 教学评价转型
- **A3 发展成效（输出层，权重 0.268）**：B11 学生发展成效、B12 教师发展成效、B13 学校发展成效
- 一级模块权重按 AHP 结果 **D = 0.184A1 + 0.548A2 + 0.268A3**，层内指标权重由 AHP 判断矩阵求得；综合分 **D = Σ(指标得分 × 指标权重)**，为 **1.0–5.0 分制**
- 单题为 1–5 分原始值；反向题取 `6 − 值`；选「不清楚」按缺失处理（不计分、不进均值）
- 等级区间：初始级 L1 [1.0,1.8)、发展级 L2 [1.8,2.6)、成熟级 L3 [2.6,3.4)、优化级 L4 [3.4,4.2)、引领级 L5 [4.2,5.0]
- 各角色问卷覆盖的指标不同（教师覆盖全部 13 项、管理者 9 项、学生 7 项），综合分按已覆盖指标的权重归一合成

## 二、环境要求

- Python 3.9 及以上（实测 3.11、3.15）
- SQLite 3（Python 自带，无需单独安装）
- 可选：OpenAI 兼容的大模型接口（不配则诊断退化为规则文本）

依赖见 `requirements.txt`，版本已固定。

## 三、安装与启动

```bash
git clone https://github.com/houyaxin09-ui/robot1.git
cd robot1

python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

在项目根目录新建 `.env`（最少两行，其余可选）：

```ini
FLASK_SECRET_KEY=换成一串随机字符
AI_API_KEY=你的大模型密钥
# 可选
AI_BASE_URL=https://tokenhub.tencentmaas.com/v1/chat/completions
AI_MODEL=hy4-flash
AI_ENABLED=1
```

启动：

```bash
python app.py
# 生产模式
gunicorn app:app --timeout 120 --workers 1 --threads 8
```

首次启动会自建数据库、创建 5 个默认账号、写入 115 道题。默认访问 `http://127.0.0.1:5000`。

## 四、默认账号

| 账号 | 身份 | 初始口令 |
| --- | --- | --- |
| `manager` | 系统管理员 | `123456` |
| `teacher` | 中小学教师 | `123456` |
| `education_manager` | 教学管理者 | `123456` |
| `student` | 中小学学生 | `123456` |
| `school` | 学校教务处／数字化负责人 | `123456` |

首次登录后请立即修改口令；`manager` 账号不允许停用。

## 五、自检

```bash
curl http://127.0.0.1:5000/healthz
# {"ai": true, "ok": true, "service": "maturity-assessment"}

python tests/test_smoke.py     # 20 条用例，离线运行，约 3 秒
```

打开根路径应跳转登录页；用 `manager` 登录后，题库管理里应能看到 115 道题。

## 六、目录结构

```
app.py              应用入口：配置、建库、蓝图注册、错误页、健康检查
auth.py             登录态与权限校验
content.py          题库与佐证清单、维度权重、等级阈值等常量
qbank.py            题库读写、校验、内置题播种
analysis.py         折算、维度汇总、等级判定、大模型诊断、材料正文提取
store.py            建表与数据访问（accounts / bank_questions / respondents /
                    submissions / evidence_sets / evidence_files / portal_links / imports）
exports.py          CSV、Excel、打包导出
views_public.py     公开端路由（登录、首页、问卷、结果、佐证、记录、本校附加题）
views_admin.py      管理端路由（看板、明细、题库、账号、导入、导出、配置）
templates/          页面模板（22 个）
static/             样式与脚本
tests/test_smoke.py 自动化用例 20 条
docs/               使用说明、实施说明、文档用截图
seed_demo.py        生成演示数据（--count / --schools）
```

数据落在两处：项目目录下的 `data.db` 与 `static/upload/evidence/`，备份这两处即为全量备份。

## 七、部署

- `Procfile`：`web: gunicorn app:app --timeout 120 --workers 1 --threads 8 --access-logfile -`
- `render.yaml`：Blueprint 配置，环境变量在平台侧填写
- 生产必须配置 `FLASK_SECRET_KEY`；`AI_API_KEY` 缺失时诊断自动降级

注意：若使用免费实例，磁盘不持久，重新部署会清空数据；正式收集前请先在管理端「打包下载（答卷+材料）」备份。

## 八、开发约定

- 题库改动走管理端或 `content.py`，改完重启会写入数据库（已有题库时不会重复播种）
- 历史答卷的分数在提交时即固定，后续调权重或阈值不回溯
- 提交前跑 `python tests/test_smoke.py`
