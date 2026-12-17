# -*- coding: utf-8 -*-
"""
models/self_check.py —— 自查执行记录 self_check_logs
=====================================================================
学生按折叠面板逐步自查，每步勾选「已完成」并选择结果后写一条日志。
这张表是报修单第五段「已执行自查与结果」的真实数据来源，
保证报修单不会退化成「姓名 + 学号 + 网坏了」。

status：done 已完成 / skip 跳过 / unable 无法执行
result：resolved 问题解决 / improved 有所改善 / unchanged 无变化
        unable 无法执行 / unknown 不确定
"""

from datetime import datetime

from extensions import db


class SelfCheckLog(db.Model):
    """学生对某一步自查的执行与结果记录。"""

    __tablename__ = "self_check_logs"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    fault_record_id = db.Column(db.Integer, db.ForeignKey("fault_records.id"),
                                nullable=False, index=True, comment="所属排查记录")
    step_id = db.Column(db.Integer, db.ForeignKey("remediation_steps.id"),
                        nullable=False, comment="对应的知识库排查步骤")
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"),
                        nullable=False, comment="执行人（学生本人）")
    status = db.Column(db.String(16), nullable=False, default="done",
                       comment="done/skip/unable")
    result = db.Column(db.String(16), nullable=False, default="unknown",
                       comment="resolved/improved/unchanged/unable/unknown")
    user_note = db.Column(db.Text, default="", comment="学生补充备注")
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False, comment="记录时间")

    # ---------------- 关系 ----------------
    fault_record = db.relationship("FaultRecord", back_populates="self_check_logs")
    step = db.relationship("RemediationStep", back_populates="self_check_logs")
    user = db.relationship("User", back_populates="self_check_logs")

    @property
    def result_text(self):
        """报修单展示用中文结果。"""
        return {
            "resolved": "问题解决", "improved": "有所改善", "unchanged": "无变化",
            "unable": "无法执行", "unknown": "不确定",
        }.get(self.result, "不确定")

    def __repr__(self):
        return "<SelfCheckLog step=%s result=%s>" % (self.step_id, self.result)
