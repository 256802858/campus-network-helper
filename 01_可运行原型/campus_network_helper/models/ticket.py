# -*- coding: utf-8 -*-
"""
models/ticket.py —— 模拟工单表 tickets + 合法状态流转定义
=====================================================================
报修单确认保存后转成一条「模拟工单」，供管理端演示档案、状态流转、
处理意见与统计。**这是课程设计用的模拟管理端，不等同于真实维修平台**，
不实现任何真实投递、通知或对接。

合法状态流转集中定义在 VALID_TRANSITIONS，routes/admin.py 改状态时
必须查表，禁止非法跳跃（例如「待受理」直接跳「已完成」）。
"""

from datetime import datetime

from config import Config as C
from extensions import db

# ---------------------------------------------------------------------------
# 合法状态流转（唯一口径）。key 为当前状态，value 为允许到达的状态集合。
# 说明：closed 为终态；需补充信息可以回到处理中；待验收可以回退到处理中（验收不通过）。
# ---------------------------------------------------------------------------
VALID_TRANSITIONS = {
    C.TICKET_PENDING:    {C.TICKET_ACCEPTED, C.TICKET_CLOSED},
    C.TICKET_ACCEPTED:   {C.TICKET_PROCESSING, C.TICKET_NEED_INFO, C.TICKET_CLOSED},
    C.TICKET_PROCESSING: {C.TICKET_NEED_INFO, C.TICKET_WAIT_ACCEPT, C.TICKET_CLOSED},
    C.TICKET_NEED_INFO:  {C.TICKET_PROCESSING, C.TICKET_CLOSED},
    C.TICKET_WAIT_ACCEPT:{C.TICKET_FINISHED, C.TICKET_PROCESSING, C.TICKET_CLOSED},
    C.TICKET_FINISHED:   {C.TICKET_CLOSED},
    C.TICKET_CLOSED:     set(),
}

# 状态变化时自动记录的时间戳字段映射（便于 routes 统一处理）
STATUS_TIME_FIELD = {
    C.TICKET_PENDING: "submitted_at",
    C.TICKET_ACCEPTED: "accepted_at",
    C.TICKET_PROCESSING: "processing_at",
    C.TICKET_FINISHED: "finished_at",
    C.TICKET_CLOSED: "closed_at",
}


class Ticket(db.Model):
    """标准化报修单转成的模拟工单。"""

    __tablename__ = "tickets"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    ticket_no = db.Column(db.String(32), unique=True, nullable=False, index=True,
                          comment="报修单编号 RO+日期+序号，如 RO20261201001")
    fault_record_id = db.Column(db.Integer, db.ForeignKey("fault_records.id"),
                                unique=True, nullable=False,
                                comment="来源排查记录，一条记录最多一张报修单")
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False,
                        index=True, comment="报修学生")
    title = db.Column(db.String(255), default="", comment="工单标题（自动生成）")
    content = db.Column(db.Text, nullable=False, default="",
                        comment="七段式报修单全文，预览与导出内容一致")
    status = db.Column(db.String(16), nullable=False, default=C.TICKET_PENDING,
                       index=True, comment="工单状态")
    priority = db.Column(db.String(16), nullable=False, default="medium",
                         index=True, comment="优先级 low/medium/high，可手动调整")
    is_overdue = db.Column(db.Boolean, default=False, nullable=False,
                           comment="SLA 超时标记（演示）")
    assigned_worker_id = db.Column(db.Integer, nullable=True,
                                   comment="模拟分派的处理人 ID，可空")
    submitted_at = db.Column(db.DateTime, nullable=True, comment="提交时间")
    accepted_at = db.Column(db.DateTime, nullable=True, comment="受理时间")
    processing_at = db.Column(db.DateTime, nullable=True, comment="开始处理时间")
    finished_at = db.Column(db.DateTime, nullable=True, comment="完成时间")
    closed_at = db.Column(db.DateTime, nullable=True, comment="关闭时间")
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False, comment="创建时间")
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now,
                           nullable=False, comment="更新时间")

    # ---------------- 关系 ----------------
    fault_record = db.relationship("FaultRecord", back_populates="ticket")
    user = db.relationship("User", back_populates="tickets")
    processes = db.relationship("TicketProcess", back_populates="ticket",
                                order_by="TicketProcess.created_at")

    def can_transition_to(self, new_status):
        """判断从当前状态跳到 new_status 是否合法。"""
        return new_status in VALID_TRANSITIONS.get(self.status, set())

    @classmethod
    def allowed_next(cls, status):
        """返回某状态允许的下一状态集合（供管理端渲染下拉框）。"""
        return sorted(VALID_TRANSITIONS.get(status, set()))

    def __repr__(self):
        return "<Ticket %s(%s)>" % (self.ticket_no, self.status)
