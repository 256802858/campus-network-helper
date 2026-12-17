# -*- coding: utf-8 -*-
"""
models/ticket_process.py —— 工单处理记录 ticket_processes
=====================================================================
每次状态变更 / 添加处理意见都留一条不可篡改的流水：
操作人、时间、原状态、新状态、处理意见。管理端必填处理意见，
学生端在「模拟反馈」里可以看到这些记录（只读）。

注意：这是模拟管理端的演示数据，不产生任何真实通知或投递。
"""

from datetime import datetime

from extensions import db


class TicketProcess(db.Model):
    """一条工单状态流转 / 处理意见记录。"""

    __tablename__ = "ticket_processes"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=False,
                          index=True, comment="所属工单")
    operator_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False,
                            comment="操作人（管理员 ID）")
    action = db.Column(db.String(32), nullable=False, default="change_status",
                       comment="动作：create/change_status/comment")
    from_status = db.Column(db.String(16), default="", comment="原状态，新建时为空")
    to_status = db.Column(db.String(16), default="", comment="新状态")
    comment = db.Column(db.Text, nullable=False, default="",
                        comment="处理意见，改状态时必填")
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False,
                           index=True, comment="操作时间")

    # ---------------- 关系 ----------------
    ticket = db.relationship("Ticket", back_populates="processes")
    operator = db.relationship("User")

    def __repr__(self):
        return "<TicketProcess %s -> %s>" % (self.from_status, self.to_status)
