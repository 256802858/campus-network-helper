# -*- coding: utf-8 -*-
"""
models/attachment.py —— 故障截图附件表 attachments（可选表）
=====================================================================
仅记录已上传文件的元信息（文件名、相对路径、类型、大小、上传人、时间）。
上传限制由 routes/student.py 校验：仅 png/jpg/jpeg、大小受
config.MAX_CONTENT_LENGTH 与 MAX_ATTACHMENTS 约束，绝不解析或执行文件内容。
"""

from datetime import datetime

from extensions import db


class Attachment(db.Model):
    """一条故障截图附件记录。"""

    __tablename__ = "attachments"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    fault_record_id = db.Column(db.Integer, db.ForeignKey("fault_records.id"),
                                nullable=False, index=True, comment="所属排查记录")
    file_name = db.Column(db.String(255), nullable=False, comment="原始文件名")
    file_path = db.Column(db.String(512), nullable=False, comment="站内相对路径")
    file_type = db.Column(db.String(64), default="", comment="MIME 类型或扩展名")
    file_size = db.Column(db.Integer, default=0, comment="文件大小（字节）")
    uploaded_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False,
                            comment="上传人")
    uploaded_at = db.Column(db.DateTime, default=datetime.now, nullable=False,
                            comment="上传时间")

    # ---------------- 关系 ----------------
    fault_record = db.relationship("FaultRecord", back_populates="attachments")

    @property
    def size_text(self):
        """展示用大小，自动换算 KB。"""
        return "%.1f KB" % ((self.file_size or 0) / 1024.0)

    def __repr__(self):
        return "<Attachment %s>" % self.file_name
