# -*- coding: utf-8 -*-
"""
routes/__init__.py —— 蓝图汇总 + 角色权限装饰器
=====================================================================
四个蓝图：
  main_bp     首页 / 健康检查
  auth_bp     注册 / 登录 / 退出 / 个人信息 / 改密码
  student_bp  学生端：记录、检测、自查、复测、报修单、历史
  admin_bp    模拟管理端：看板、工单列表、详情、状态流转、统计
"""

from functools import wraps

from flask import abort, flash, redirect, url_for
from flask_login import current_user

from config import Config as C


def role_required(*roles):
    """角色权限装饰器：未登录交给 Flask-Login 跳登录页，角色不符返回 403。
    用法：@login_required 之后再叠加 @role_required(C.ROLE_STUDENT)。"""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for("auth.login", next=None))
            if current_user.role not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def register_blueprints(app):
    """供 app.py 调用的集中注册函数（也可用 app.py 里的容错式注册）。"""
    from .main import main_bp
    from .auth import auth_bp
    from .student import student_bp
    from .admin import admin_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp, url_prefix="/student")
    app.register_blueprint(admin_bp, url_prefix="/admin")
