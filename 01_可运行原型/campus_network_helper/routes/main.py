# -*- coding: utf-8 -*-
"""
routes/main.py —— 首页与健康检查
=====================================================================
首页按角色分流：管理员 → 管理端看板，学生 → 学生首页，未登录 → 登录页。
「断网可用」在这里也有体现：首页不依赖任何外网资源。
"""

from flask import Blueprint, jsonify, redirect, url_for
from flask_login import current_user

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """根路径按角色分流。"""
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login"))
    if current_user.is_admin:
        return redirect(url_for("admin.dashboard"))
    return redirect(url_for("student.home"))


@main_bp.route("/health")
def health():
    """健康检查：供演示前确认服务在跑（也证明断网时本服务仍可用）。"""
    return jsonify({"status": "ok", "service": "campus-network-helper"})
