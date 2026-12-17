# -*- coding: utf-8 -*-
"""
extensions.py —— Flask 扩展实例（单独成文件，避免循环导入）
=====================================================================
把 db / login_manager 都建在这里，models 与 routes 各自 from extensions import，
就不会出现 A 导入 B、B 又导入 A 的循环依赖问题（本科生常踩的坑）。
"""

from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy

# ORM 实例：所有模型都继承 db.Model
db = SQLAlchemy()

# 登录管理实例：负责会话、@login_required、current_user
login_manager = LoginManager()
login_manager.login_view = "auth.login"                 # 未登录时跳转的端点
login_manager.login_message = "请先登录后再访问该页面。"
login_manager.login_message_category = "warning"        # 对应 Bootstrap 黄色提示条
login_manager.session_protection = "basic"              # 基础会话指纹校验
