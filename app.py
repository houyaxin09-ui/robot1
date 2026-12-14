# -*- coding: utf-8 -*-
"""中小学教学数字化转型成熟度评估系统 —— 应用入口。

启动：
    python app.py                    # 本地开发
    gunicorn app:app --timeout 120   # Render / 生产

两条路线共用同一个 Web 应用：
  方向1（在线答卷 + 大模型分析）：/q/<role> 填写 → /r/<code> 查看成熟度结果与 AI 诊断
  方向2（问卷星 + 微信小程序门户）：入口页跳转外部收集工具，管理端“导入答卷/导入佐证材料”
                                    把外部数据归集回来，统一导出
"""
import os

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

import analysis
import auth
import qbank
import store
from content import (EVIDENCE_ACCEPT, EVIDENCE_ITEMS, INDICATORS, LEVELS, MODEL_LAYERS,
                     PORTAL_DEFAULT_LINKS, ROLES, level_of)

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_DIR = os.getenv("UPLOAD_DIR") or os.path.join(BASE_DIR, "static", "upload")
EVIDENCE_DIR = os.path.join(UPLOAD_DIR, "evidence")


def create_app():
    app = Flask(__name__)
    secret = os.getenv("FLASK_SECRET_KEY")
    if not secret:
        # 生产环境必须配置；本地开发给出可运行的临时值，避免启动失败
        secret = "dev-secret-key-please-set-FLASK_SECRET_KEY"
        print("警告：未配置 FLASK_SECRET_KEY，正在使用开发用默认密钥。")
    app.secret_key = secret

    os.makedirs(EVIDENCE_DIR, exist_ok=True)
    app.config.update(
        UPLOAD_FOLDER=UPLOAD_DIR,
        EVIDENCE_DIR=EVIDENCE_DIR,
        MAX_CONTENT_LENGTH=120 * 1024 * 1024,  # 一次最多 120MB（佐证材料可多选）
        JSON_AS_ASCII=False,
    )

    store.init_db(PORTAL_DEFAULT_LINKS)
    created = store.ensure_default_accounts()  # 固定账号，密码 123456
    seeded = qbank.ensure_seed()               # 首次启动把内置题目写入题库
    if seeded:
        print(f"已初始化题库：{seeded} 道题目（可在管理端「题库管理」增删改）")
    if created:
        print("已创建默认账号：" + "、".join(created) + f"（密码 {store.DEFAULT_PASSWORD}）")

    from views_admin import bp as admin_bp
    from views_public import bp as public_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(admin_bp)

    @app.context_processor
    def inject_account():
        return {"current_user": auth.current_account(), "is_admin_user": auth.is_admin}

    app.jinja_env.globals.update(
        ROLES=ROLES,
        LEVELS=LEVELS,
        level_of=level_of,
        ai_enabled=analysis.AI_ENABLED,
        ai_model=analysis.AI_MODEL,
        evidence_items_count=len(EVIDENCE_ITEMS),
        MODEL_LAYERS=MODEL_LAYERS,
        INDICATORS=INDICATORS,
    )

    @app.route("/healthz")
    def healthz():
        return jsonify({"ok": True, "service": "maturity-assessment", "ai": analysis.AI_ENABLED})

    @app.errorhandler(403)
    def forbidden(err):
        return render_template("error.html", code=403,
                               message="当前身份无权访问该页面，请用对应身份的账号登录。"), 403

    @app.errorhandler(404)
    def not_found(err):
        return render_template("error.html", code=404,
                               message="页面不存在，或答卷编号输入有误。"), 404

    @app.errorhandler(413)
    def too_large(err):
        return render_template("error.html", code=413,
                               message="上传内容超过 120MB，请压缩后分批上传。"), 413

    @app.errorhandler(500)
    def server_error(err):  # pragma: no cover
        return render_template("error.html", code=500,
                               message="服务器内部错误，请稍后重试。"), 500

    @app.after_request
    def add_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        return resp

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=True)
