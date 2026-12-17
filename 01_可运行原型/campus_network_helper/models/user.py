# -*- coding: utf-8 -*-
"""
models/user.py —— 用户表 users
=====================================================================
学生可注册；管理员由 seed_data.py 预置，模拟管理端专用。
密码使用 werkzeug.security 加盐哈希存储，数据库中绝不明文保存。
"""

from datetime import datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from extensions import db


class User(UserMixin, db.Model):
    """用户（学生 / 模拟管理员）。

    UserMixin 已提供 is_authenticated / is_active / is_anonymous / get_id，
    Flask-Login 需要的接口无需自己重复实现。
    """

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    username = db.Column(db.String(64), unique=True, nullable=False, index=True,
                         comment="登录用户名，唯一")
    password_hash = db.Column(db.String(255), nullable=False,
                              comment="werkzeug 加盐哈希后的密码，绝不明文")
    real_name = db.Column(db.String(64), nullable=False, default="", comment="真实姓名")
    student_id = db.Column(db.String(32), unique=True, nullable=True,
                           comment="学号，唯一；管理员可为空")
    phone = db.Column(db.String(20), default="", comment="联系电话")
    role = db.Column(db.String(16), nullable=False, default=Config.ROLE_STUDENT,
                     index=True, comment="角色：student / admin")
    default_building = db.Column(db.String(64), default="", comment="常用楼栋，新建记录时自动带入")
    default_room = db.Column(db.String(32), default="", comment="常用房间号，新建记录时自动带入")
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False, comment="创建时间")
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now,
                           nullable=False, comment="更新时间")

    # ---------------- 关系（1:N，字符串引用避免循环导入）----------------
    # 课程设计用「归档状态」代替物理删除，这里刻意不配置级联删除，避免误删演示数据
    fault_records = db.relationship("FaultRecord", back_populates="user")
    tickets = db.relationship("Ticket", back_populates="user")
    self_check_logs = db.relationship("SelfCheckLog", back_populates="user")

    # ---------------- 密码与角色辅助方法 ----------------
    def set_password(self, raw_password):
        """把明文密码转成加盐哈希后写入（注册 / 改密时调用）。"""
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        """校验明文密码是否正确，返回布尔值。"""
        if not self.password_hash or not raw_password:
            return False
        return check_password_hash(self.password_hash, raw_password)

    @property
    def is_admin(self):
        """是否是模拟管理端管理员。"""
        return self.role == Config.ROLE_ADMIN

    @property
    def is_student(self):
        """是否是学生。"""
        return self.role == Config.ROLE_STUDENT

    @property
    def is_demo(self):
        """是否是演示账号（唯一口径来自 config.DEMO_USERNAMES）。

        用配置白名单判定而非新增数据库列：演示账号在数据模型上与
        普通学生完全同质（role 仍是 student），仅在「是否允许使用
        模拟检测 S1~S7」这一点上被隔离，避免改表结构与迁移。"""
        return self.username in Config.DEMO_USERNAMES

    @property
    def display_name(self):
        """页面展示用：优先真实姓名，没填则用用户名。"""
        return self.real_name or self.username

    def to_dict(self):
        """转成字典（供统计 / 导出使用），刻意不含 password_hash。"""
        return {
            "id": self.id, "username": self.username, "real_name": self.real_name,
            "student_id": self.student_id, "phone": self.phone, "role": self.role,
            "default_building": self.default_building, "default_room": self.default_room,
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M") if self.created_at else "",
        }

    def __repr__(self):
        return "<User %s(%s)>" % (self.username, self.role)
