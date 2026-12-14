# -*- coding: utf-8 -*-
"""成熟度计算与大模型分析。

题目来自数据库题库（qbank），答案按题目 id 存储，因此增删题、学校附加题都不会串号。

评分为可解释的加权模型（中小学教学数字化转型成熟度评估模型）：
  单题得分 = 选项值（1.0–5.0；反向题取 6 − 值；“不清楚”按缺失处理）
  指标得分 = 该指标（B1–B13）内已作答计分题的算术平均值
  综合得分 D = Σ(指标得分 × 指标权重)，指标权重由 AHP 层次分析法确定，总分为 1.0–5.0 分制
  等级区间：初始级[1.0,1.8)、发展级[1.8,2.6)、成熟级[2.6,3.4)、优化级[3.4,4.2)、引领级[4.2,5.0]

大模型分析通过 OpenAI 兼容接口调用（默认腾讯 tokenhub），无 API Key 或调用失败时，
自动退化为基于规则的要点式分析。
"""
import io
import json
import os
import re

import requests

import qbank
from content import DIMENSIONS, EVIDENCE_ITEMS, INDICATORS, LEVELS, MODEL_LAYERS, ROLES, SCHOOL_WEIGHTS, level_of

AI_BASE_URL = os.getenv("AI_BASE_URL", "https://tokenhub.tencentmaas.com/v1/chat/completions")
AI_MODEL = os.getenv("AI_MODEL", "hy4-flash")
AI_TIMEOUT = float(os.getenv("AI_TIMEOUT", "60"))
AI_ENABLED = os.getenv("AI_ENABLED", "1") not in ("0", "false", "False", "no")


def _to_score(value):
    """1.0–5.0 五级评分：直接使用原始取值；越界或缺失返回 None。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v < 1 or v > 5:
        return None
    return v


def score_submission(role, answers, questions=None):
    """answers: {题目id(str): 选项值}，只有“计分的量表题”参与评分。

    批量：指标得分 = 指标内已作答计分题的均值；综合分 D = Σ(指标得分 × AHP 权重)，
    只对本题覆盖且有作答的指标按权重归一（1.0–5.0 分制）。
    """
    questions = questions if questions is not None else qbank.questions_for(role)
    norm = {str(k): v for k, v in (answers or {}).items()}

    per_question = {}
    for q in questions:
        if q["type"] != "likert":
            continue
        raw = norm.get(str(q["id"]))
        # 反向题：选择值取补（6 - v），“不清楚”（0）按缺失处理
        try:
            value = float(raw) if raw not in (None, "") else None
        except (TypeError, ValueError):
            value = None
        if value is not None and value >= 1 and q.get("reverse"):
            value = 6 - value
        per_question[q["id"]] = _to_score(value)

    dims = []
    weighted_sum, weight_sum = 0.0, 0.0
    answered_total, items_total = 0, 0
    layer_acc = {}
    for cfg in DIMENSIONS.get(role, []):
        values = []
        total_in_dim = 0
        for q in questions:
            if q["type"] != "likert" or not q["scored"] or q["dimension"] != cfg["name"]:
                continue
            total_in_dim += 1
            v = per_question.get(q["id"])
            if v is not None:
                values.append(v)
        if total_in_dim == 0:
            continue  # 该身份问卷未覆盖此指标，不展示、不参与合成
        items_total += total_in_dim
        answered_total += len(values)
        if values:
            dim_score = sum(values) / len(values)
            weighted_sum += dim_score * cfg["weight"]
            weight_sum += cfg["weight"]
            acc = layer_acc.setdefault(cfg["layer"], [0.0, 0.0])
            acc[0] += dim_score * cfg["weight"]
            acc[1] += cfg["weight"]
        else:
            dim_score = None
        dims.append({
            "name": cfg["name"],
            "code": cfg.get("code"),
            "layer": cfg.get("layer"),
            "layer_name": cfg.get("layer_name"),
            "stage": cfg.get("stage"),
            "desc": cfg["desc"],
            "weight": cfg["weight"],
            "score": None if dim_score is None else round(dim_score, 2),
            "answered": len(values),
            "items": total_in_dim,
            "level": level_of(dim_score) if dim_score is not None else level_of(None),
        })

    raw_total = weighted_sum / weight_sum if weight_sum else None
    layers = []
    for layer in MODEL_LAYERS:
        acc = layer_acc.get(layer["code"])
        if acc and acc[1]:
            l_score = acc[0] / acc[1]
        else:
            l_score = None
        layers.append({
            "code": layer["code"], "name": layer["name"], "stage": layer["stage"],
            "color": layer["color"], "desc": layer["desc"], "weight": layer["weight"],
            "score": None if l_score is None else round(l_score, 2),
            "level": level_of(l_score) if l_score is not None else level_of(None),
        })

    return {
        "role": role,
        "model": "AHP-3L13B",
        "dimensions": dims,
        "layers": layers,
        "total": None if raw_total is None else round(raw_total, 2),
        "level": level_of(raw_total),
        "answered": answered_total,
        "items_total": items_total,
        "coverage": {"covered": len(dims), "total": len(INDICATORS)},
        "scale": "1.0–5.0 五级评分（指标得分为该指标作答均值；综合分 D = Σ 指标得分 × AHP 指标权重）",
    }


def answers_detail(role, answers, questions=None):
    """把作答整理成 [(id, 题号, 题干, 答案文本, 分区, 题型)]，用于页面与导出。"""
    questions = questions if questions is not None else qbank.questions_for(role)
    norm = {str(k): v for k, v in (answers or {}).items()}
    rows = []
    for q in questions:
        raw = norm.get(str(q["id"]))
        if raw in (None, "", []):
            continue
        if isinstance(raw, list):
            text = "、".join(str(x) for x in raw)
        elif q["type"] == "likert":
            text = f"{raw}"
        else:
            text = str(raw)
        rows.append((q["id"], q["no"], q["title"], text, q["section"], q["type"]))
    return rows


def _answers_with_titles(role, answers, questions=None):
    return answers_detail(role, answers, questions)


def _profile_lines(role, answers, questions):
    rows = answers_detail(role, answers, questions)
    basics = [r for r in rows if r[4] == "basic" and r[5] != "likert"]
    return "；".join(f"{r[2].rstrip('：:？?')}：{r[3]}" for r in basics)


def fallback_analysis(role, scores, meta=None):
    """无大模型时基于规则的要点式分析。"""
    meta = meta or {}
    role_label = ROLES.get(role, {}).get("label", "填答者")
    dims = scores["dimensions"]
    scored = [d for d in dims if d["score"] is not None]
    if not scored:
        return "本次提交没有可计分的量化题（题库中可能没有启用计分题），暂时无法给出要点分析。"

    ranked = sorted(scored, key=lambda d: d["score"], reverse=True)
    best, worst = ranked[0], ranked[-1]
    level = scores["level"]
    lines = [f"一、总体判断：{role_label}综合得分 {scores['total']} 分（1–5 分制），处于 {level['code']} {level['name']}。{level['summary']}"]
    lines.append("二、指标表现：" + "；".join(
        f"{d['name']} {d['score']} 分（{d['level']['code']}）" for d in scored))
    lines.append(f"三、主要优势：{best['name']}相对领先（{best['score']} 分）。{best['desc']}")
    lines.append(f"四、主要短板：{worst['name']}相对薄弱（{worst['score']} 分）。{worst['desc']}")
    weak = [d for d in scored if d["score"] < 2.6]
    if weak:
        lines.append("五、改进建议：")
        for d in weak:
            lines.append(f"　· {d['name']}：先补齐该指标的基础制度与常态化动作，再谈模式创新；建议 1 个月内形成问题清单与责任人。")
    else:
        lines.append("五、改进建议：各指标均在成熟级（2.6 分）及以上，建议挑选 1-2 个指标做深，形成可复制的校本经验。")
    if meta.get("school"):
        lines.append(f"（说明：以上为规则生成结果，学校：{meta['school']}；如需更具体的诊断，可在后台点击“生成 AI 分析”。）")
    return "\n".join(lines)


SYSTEM_PROMPT = (
    "你是中小学教学数字化转型成熟度评估领域的资深研究者。"
    "请依据给定的问卷结构化得分（1.0–5.0 分制，三级模块、十三项指标）与填答者基本情况，输出中文诊断分析。"
    "要求：1) 必须引用具体指标分数，不得编造数据；2) 语气专业、具体、可执行；"
    "3) 不要输出 Markdown 表格；4) 使用“一、二、三”式小标题；"
    "5) 总字数 400-650 字；6) 结尾给出 3-4 条可落地的改进动作，注明责任主体。"
)


def _call_llm(messages, timeout=None):
    api_key = os.getenv("AI_API_KEY")
    if not api_key:
        raise RuntimeError("未配置 AI_API_KEY")
    resp = requests.post(
        AI_BASE_URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"model": AI_MODEL, "messages": messages, "stream": False,
              "temperature": float(os.getenv("AI_TEMPERATURE", "0.4"))},
        timeout=timeout or AI_TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


def _clean(text):
    return re.sub(r"^```[a-zA-Z]*\n|\n```$", "", (text or "").strip())


def analyze_submission(role, answers, scores, meta=None, questions=None):
    """返回 (分析文本, 状态, 模型名)。状态：done / failed / skipped。"""
    meta = meta or {}
    questions = questions if questions is not None else qbank.questions_for(role)
    if not AI_ENABLED:
        return fallback_analysis(role, scores, meta), "skipped", None
    try:
        role_label = ROLES.get(role, {}).get("label", role)
        dims = "；".join(
            f"{d['name']}（权重{d['weight'] * 100:.1f}%）：{d['score']} 分"
            for d in scores["dimensions"] if d["score"] is not None)
        prompt = (
            f"评估对象身份：{role_label}\n"
            f"学校：{meta.get('school') or '未填写'}\n"
            f"基本情况：{_profile_lines(role, answers, questions) or '未填写'}\n"
            f"量化题作答：{scores['answered']}/{scores['items_total']} 题；1.0–5.0 五级评分，"
            "指标得分为该指标题目均分（反向题已折算，“不清楚”按缺失处理），"
            "综合分 D = Σ(指标得分 × AHP 指标权重)，未覆盖指标不参与合成。\n"
            f"指标得分：{dims}\n"
            f"综合得分：{scores['total']} 分（1–5 分制），等级：{scores['level']['code']} {scores['level']['name']}。\n"
            "请输出：一、总体判断；二、指标表现解读（结合三层模块 A1 支撑条件、A2 教学实践、A3 发展成效）；"
            "三、主要优势；四、关键短板及可能成因；五、改进建议（分学校与个人层面）。"
        )
        text = _call_llm([
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ])
        if not text:
            raise RuntimeError("模型返回为空")
        return _clean(text), "done", AI_MODEL
    except Exception as exc:  # 网络、额度、超时都退化为规则分析
        print("AI 分析失败：", exc)
        return fallback_analysis(role, scores, meta), "failed", AI_MODEL


def analyze_school(school, role_rows, meta=None):
    """校级汇总分析。role_rows: {role: {"avg":..,"n":..}}, total: 加权总分。"""
    meta = meta or {}
    if not AI_ENABLED:
        return None, "skipped"
    try:
        detail = "；".join(
            f"{ROLES.get(r, {}).get('label', r)}：平均 {v['avg']:.2f} 分（{v['n']} 份样本）"
            for r, v in role_rows.items() if v.get("avg") is not None)
        prompt = (
            f"学校：{school}\n"
            f"校级加权综合得分：{meta.get('total')} 分（1–5 分制），等级：{meta.get('level_code')} {meta.get('level_name')}\n"
            f"分角色得分：{detail or '暂无数据'}\n"
            f"佐证材料是否提交：{'已提交' if meta.get('evidence') else '未提交'}\n"
            "请输出校级诊断：一、总体成熟度判断；二、三类主体感知差异及可能原因；"
            "三、学校层面最需要补的 3 件事；四、下一阶段推进路线（近一学期）。"
        )
        text = _call_llm([
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ])
        return _clean(text), "done"
    except Exception as exc:
        print("校级 AI 分析失败：", exc)
        return None, "failed"


def extract_material_text(path, ext, limit=3000):
    """从佐证材料中提取正文，供大模型判断材料内容（失败返回空串）。"""
    ext = (ext or "").lower()
    try:
        if ext == "pdf":
            from pypdf import PdfReader

            reader = PdfReader(path)
            parts = []
            for page in reader.pages[:20]:
                try:
                    parts.append(page.extract_text() or "")
                except Exception:
                    continue
                if sum(len(p) for p in parts) > limit:
                    break
            text = "\n".join(parts)
        elif ext in ("docx", "doc"):
            from docx import Document

            doc = Document(path)
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            text = "\n".join(parts)
        elif ext == "txt":
            for encoding in ("utf-8-sig", "utf-8", "gbk"):
                try:
                    text = io.open(path, encoding=encoding).read()
                    break
                except UnicodeDecodeError:
                    continue
            else:
                text = ""
        else:
            return ""
        return (text or "").strip()[:limit]
    except Exception as exc:  # 扫描件、加密件、老 .doc 都可能失败
        print("材料正文提取失败：", exc)
        return ""


def analyze_evidence(school, items, file_names, note="", excerpts=None):
    """佐证材料分析。items: 已有文件的清单号集合；excerpts: [(文件名, 正文摘要)]。"""
    if not AI_ENABLED:
        return None, "skipped"
    try:
        have = "、".join(str(i) for i in sorted(items)) or "无"
        missing = "、".join(str(i) for i in range(1, len(EVIDENCE_ITEMS) + 1) if i not in items) or "无"
        body = ""
        if excerpts:
            chunks = []
            for name, text in excerpts[:8]:
                if text:
                    chunks.append(f"《{name}》节选：\n{text[:1200]}")
            if chunks:
                body = "\n\n材料正文节选：\n" + "\n---\n".join(chunks)
        prompt = (
            f"学校：{school}\n学校自述：{note or '无'}\n"
            f"已提交材料的清单编号：{have}\n缺失的清单编号：{missing}\n"
            f"已上传文件名：{'；'.join(file_names[:20]) or '无'}\n"
            f"{body}\n"
            "请输出：一、材料完整性判断（并指出材料正文体现出的亮点或明显缺口）；二、与成熟度模型"
            "三级模块（A1 支撑条件、A2 教学实践、A3 发展成效）及十三项指标（B1–B13）的对应关系；"
            "三、建议补充的材料及优先级。"
            "如正文节选为空，不要臆测材料内容。"
        )
        text = _call_llm([
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ])
        return _clean(text), "done"
    except Exception as exc:
        print("佐证材料 AI 分析失败：", exc)
        return None, "failed"


def test_connection():
    """供管理端自检：返回 (ok, message)。"""
    try:
        text = _call_llm([
            {"role": "system", "content": "你是连通性测试助手。"},
            {"role": "user", "content": "请只回复：连接正常"},
        ], timeout=20)
        return True, text[:100]
    except Exception as exc:
        return False, str(exc)


def parse_scores(scores_json):
    if not scores_json:
        return None
    try:
        return json.loads(scores_json)
    except (TypeError, ValueError):
        return None
