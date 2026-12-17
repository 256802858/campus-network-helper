# -*- coding: utf-8 -*-
"""
routes/auth.py —— 注册 / 登录 / 退出 / 个人信息 / 改密码
=====================================================================
安全要点：
- 密码用 werkzeug.security 加盐哈希，绝不明文；
- 登录失败统一提示「用户名或密码错误」，不暴露账号是否存在；
- 所有 POST 由 app.py 的 CSRF 中间件统一校验；
- 后端逐字段校验，不依赖前端 JS。
"""

import re

from flask import (Blueprint, flash, redirect, render_template, request,
                   url_for)
from flask_login import current_user, login_required, login_user, logout_user

from config import Config as C
from extensions import db
from models.user import User

auth_bp = Blueprint("auth", __name__)

PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
STUDENT_NO_RE = re.compile(r"^[A-Za-z0-9]{4,20}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")


def _safe_next(target):
    """只允许站内相对跳转，防开放重定向。"""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """登录。按角色跳不同首页；已登录直接分流。"""
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if not username or not password:
            flash("请输入用户名和密码。", "danger")
            return render_template("auth/login.html", username=username)

        user = User.query.filter_by(username=username).first()
        if user is None or not user.check_password(password):
            # 统一提示，不区分「用户不存在」与「密码错误」
            flash("用户名或密码错误，请重试。", "danger")
            return render_template("auth/login.html", username=username)

        login_user(user, remember=bool(request.form.get("remember")))
        flash("登录成功，欢迎回来，%s。" % user.display_name, "success")
        return redirect(_safe_next(request.args.get("next")) or url_for("main.index"))

    return render_template("auth/login.html", username="")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """学生注册。校验唯一性与格式，密码加盐哈希。"""
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    if request.method == "POST":
        form = {k: (request.form.get(k) or "").strip() for k in
                ("username", "real_name", "student_id", "phone",
                 "default_building", "default_room")}
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm") or ""
        errors = []

        if not USERNAME_RE.match(form["username"]):
            errors.append("用户名需为 3~20 位字母、数字或下划线。")
        if not form["real_name"]:
            errors.append("请填写姓名。")
        if not STUDENT_NO_RE.match(form["student_id"]):
            errors.append("学号需为 4~20 位字母或数字。")
        if form["phone"] and not PHONE_RE.match(form["phone"]):
            errors.append("手机号格式不正确（应为 11 位）。")
        if len(password) < 6:
            errors.append("密码至少 6 位。")
        if password != confirm:
            errors.append("两次输入的密码不一致。")
        if User.query.filter_by(username=form["username"]).first():
            errors.append("该用户名已被注册。")
        if User.query.filter_by(student_id=form["student_id"]).first():
            errors.append("该学号已被注册。")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("auth/register.html", form=form)

        user = User(username=form["username"], real_name=form["real_name"],
                    student_id=form["student_id"], phone=form["phone"],
                    default_building=form["default_building"],
                    default_room=form["default_room"], role=C.ROLE_STUDENT)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash("注册成功，请使用新账号登录。", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html", form={})


@auth_bp.route("/logout")
@login_required
def logout():
    """退出登录。"""
    logout_user()
    flash("已安全退出。", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    """个人信息维护（学生可改姓名/手机/常用地点；管理员仅查看）。"""
    if request.method == "POST":
        if current_user.is_admin:
            flash("模拟管理端账号不支持在此修改资料。", "warning")
            return redirect(url_for("auth.profile"))
        real_name = (request.form.get("real_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        building = (request.form.get("default_building") or "").strip()
        room = (request.form.get("default_room") or "").strip()
        if not real_name:
            flash("姓名不能为空。", "danger")
            return redirect(url_for("auth.profile"))
        if phone and not PHONE_RE.match(phone):
            flash("手机号格式不正确。", "danger")
            return redirect(url_for("auth.profile"))
        current_user.real_name = real_name
        current_user.phone = phone
        current_user.default_building = building
        current_user.default_room = room
        db.session.commit()
        flash("个人信息已更新。", "success")
        return redirect(url_for("auth.profile"))

    return render_template("auth/profile.html")


@auth_bp.route("/password", methods=["GET", "POST"])
@login_required
def password():
    """修改密码：校验原密码、新密码强度与一致性。"""
    if request.method == "POST":
        old = request.form.get("old_password") or ""
        new = request.form.get("new_password") or ""
        confirm = request.form.get("confirm_password") or ""
        if not current_user.check_password(old):
            flash("原密码不正确。", "danger")
            return redirect(url_for("auth.password"))
        if len(new) < 6:
            flash("新密码至少 6 位。", "danger")
            return redirect(url_for("auth.password"))
        if new != confirm:
            flash("两次输入的新密码不一致。", "danger")
            return redirect(url_for("auth.password"))
        if new == old:
            flash("新密码不能与原密码相同。", "danger")
            return redirect(url_for("auth.password"))
        current_user.set_password(new)
        db.session.commit()
        flash("密码已修改，请牢记新密码。", "success")
        return redirect(url_for("auth.profile"))

    return render_template("auth/password.html")
