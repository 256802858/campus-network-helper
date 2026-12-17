# -*- coding: utf-8 -*-
"""
models/diagnosis.py —— 诊断结果表 diagnosis_results
=====================================================================
规则式诊断引擎的输出：一条排查记录可能匹配出多条「可能原因」，
按置信度（高/中/低）与 rank_no 排序后展示。措辞统一为
「可能原因 / 初步判断 / 建议排查方向」，绝不承诺准确定位故障。
"""

from datetime import datetime

from extensions import db


class DiagnosisResult(db.Model):
    """一条可能原因的诊断结论。"""

    __tablename__ = "diagnosis_results"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    fault_record_id = db.Column(db.Integer, db.ForeignKey("fault_records.id"),
                                nullable=False, index=True, comment="所属排查记录")
    cause_code = db.Column(db.String(64), nullable=False, index=True,
                           comment="诊断规则编码，对应知识库")
    cause_name = db.Column(db.String(128), nullable=False, comment="可能原因名称")
    confidence = db.Column(db.String(16), nullable=False, default="low",
                           comment="置信度 high/medium/low")
    evidence = db.Column(db.Text, default="", comment="判定依据（引用哪些检测异常项）")
    suggestion = db.Column(db.Text, default="", comment="建议排查方向，措辞克制")
    rank_no = db.Column(db.Integer, nullable=False, default=1,
                        comment="展示顺序，1 为最可能")
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False, comment="生成时间")

    # ---------------- 关系 ----------------
    fault_record = db.relationship("FaultRecord", back_populates="diagnosis_results")

    @property
    def confidence_text(self):
        """模板展示用中文置信度。"""
        return {"high": "高", "medium": "中", "low": "低"}.get(self.confidence, "低")

    def __repr__(self):
        return "<DiagnosisResult %s(%s)>" % (self.cause_code, self.confidence)
