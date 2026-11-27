# -*- coding: utf-8 -*-
"""登录状态与权限检查。

登录成功后 session 只保存账号 id，每次请求重新读取账号，
这样管理员停用账号或改角色后立即生效。
"""
from functools import wraps

from flask import abort, redirect, request, session, url_for

import store

SESSION_KEY = "account_id"
ADMIN_ROLES = ("admin", "manager")


def current_account():
    """返回当前登录账号（dict），未登录或账号被停用返回 None。"""
    account_id = session.get(SESSION_KEY)
    if not account_id:
        return None
    account = store.get_account(account_id)
    if not account or account.get("status") != "active":
        session.pop(SESSION_KEY, None)
        return None
    return account


def login_account(account):
    session.clear()
    session[SESSION_KEY] = account["id"]
    store.touch_login(account["id"])


def logout_account():
    session.pop(SESSION_KEY, None)


def is_admin(account):
    return bool(account) and account.get("role") in ADMIN_ROLES


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_account():
            return redirect(url_for("public.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        account = current_account()
        if not account:
            return redirect(url_for("public.login", next=request.full_path.rstrip("?")))
        if not is_admin(account):
            abort(403)
        return view(*args, **kwargs)

    return wrapper


def role_required(*roles):
    """限定身份，例如 role_required("teacher")。"""

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            account = current_account()
            if not account:
                return redirect(url_for("public.login", next=request.full_path.rstrip("?")))
            if account.get("role") not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapper

    return decorator
