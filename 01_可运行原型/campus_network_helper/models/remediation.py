# -*- coding: utf-8 -*-
"""
models/remediation.py —— 诊断知识库的排查步骤 remediation_steps
=====================================================================
每条知识库规则对应若干「按顺序尝试」的自查步骤（折叠面板的每一项）。
关键边界：系统只展示命令与说明，**不自动执行** L2/L3 高风险操作，
也不修改学生计算机的 IP / DNS / 路由 / 网卡状态。

risk_level：L0 无风险（仅查看） / L1 低风险（可自行重试）
            L2 中风险（需手动执行命令） / L3 高风险（建议联系管理员）
"""

from extensions import db


class RemediationStep(db.Model):
    """一条可按序执行的自助排查步骤。"""

    __tablename__ = "remediation_steps"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    step_code = db.Column(db.String(32), unique=True, nullable=False, index=True,
                          comment="步骤编码，如 STEP-RECONNECT-WIFI")
    step_name = db.Column(db.String(128), nullable=False, comment="步骤名称（折叠面板标题）")
    applicable_cause = db.Column(db.String(64), nullable=False, index=True,
                                 comment="适用的诊断规则编码；ALL 表示通用步骤")
    description = db.Column(db.Text, default="", comment="这一步做什么、为什么做")
    risk_level = db.Column(db.String(8), nullable=False, default="L0",
                           comment="L0/L1/L2/L3")
    need_admin = db.Column(db.Boolean, default=False, nullable=False,
                           comment="是否需要管理员权限或联系管理员")
    command_text = db.Column(db.Text, default="",
                             comment="可选命令文本，仅供展示，系统绝不代为执行")
    retest_items = db.Column(db.String(255), default="",
                             comment="完成后应复测的检测项，逗号分隔")
    estimated_time = db.Column(db.String(32), default="约 1 分钟", comment="预计耗时")
    note = db.Column(db.Text, default="", comment="注意事项，含风险提醒")
    enabled = db.Column(db.Boolean, default=True, nullable=False, comment="是否启用")

    # ---------------- 关系 ----------------
    self_check_logs = db.relationship("SelfCheckLog", back_populates="step")

    @property
    def is_high_risk(self):
        """L2/L3 步骤页面要额外高亮提示「系统不会自动执行」。"""
        return self.risk_level in ("L2", "L3")

    @property
    def retest_item_list(self):
        return [x.strip() for x in (self.retest_items or "").split(",") if x.strip()]

    def __repr__(self):
        return "<RemediationStep %s %s>" % (self.step_code, self.risk_level)
