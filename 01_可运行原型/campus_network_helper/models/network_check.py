# -*- coding: utf-8 -*-
"""
models/network_check.py —— 网络检测结果表 network_checks
=====================================================================
一次排查记录可以有多条检测明细（初测 / 复测 / 终测，每个检测项一条）。
真实检测与模拟检测共用这张表，只靠 mode 字段区分；模拟数据必须打标，
页面据此显示「演示 / 模拟数据」角标，绝不与真实结果混淆。

check_type 取值：local_ip / gateway_ping / public_ping / dns_resolve / http_check
phase 取值：initial（初测） / retest（复测） / final（终测）
"""

from datetime import datetime

from extensions import db


class NetworkCheck(db.Model):
    """单条网络检测明细。所有检测函数都返回结构化结果后写到这里。"""

    __tablename__ = "network_checks"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    fault_record_id = db.Column(db.Integer, db.ForeignKey("fault_records.id"),
                                nullable=False, index=True, comment="所属排查记录")
    mode = db.Column(db.String(16), nullable=False, default="real",
                     comment="real 真实检测 / simulated 模拟检测")
    phase = db.Column(db.String(16), nullable=False, default="initial",
                      comment="initial/retest/final")
    check_type = db.Column(db.String(32), nullable=False, index=True,
                           comment="local_ip/gateway_ping/public_ping/dns_resolve/http_check")
    target = db.Column(db.String(128), default="", comment="检测目标（网关 IP / 公网 IP / 域名）")

    success = db.Column(db.Boolean, default=False, nullable=False, comment="该检测项是否成功/可达")
    sent_count = db.Column(db.Integer, default=0, comment="发送包数")
    received_count = db.Column(db.Integer, default=0, comment="收到回包数")
    loss_rate = db.Column(db.Float, default=0.0, comment="丢包率，0.0~1.0")
    avg_latency_ms = db.Column(db.Float, nullable=True, comment="平均延迟（毫秒）")
    max_latency_ms = db.Column(db.Float, nullable=True, comment="最大延迟（毫秒）")
    min_latency_ms = db.Column(db.Float, nullable=True, comment="最小延迟（毫秒）")
    resolved_ip = db.Column(db.String(64), default="", comment="DNS 解析得到的 IP")

    raw_output = db.Column(db.Text, default="", comment="ping / ipconfig 原始输出，便于查证真实执行")
    abnormal_flag = db.Column(db.Boolean, default=False, nullable=False, comment="是否异常")
    suggestion = db.Column(db.Text, default="", comment="该项的人话提示")
    related_step_id = db.Column(db.Integer, nullable=True, comment="关联的自查步骤 ID，可空")

    compare_result = db.Column(db.String(16), nullable=True,
                               comment="复测对比结论 recover/improve/unchanged/worse，初测为空")
    check_time = db.Column(db.DateTime, default=datetime.now, nullable=False,
                           index=True, comment="检测时间")

    # ---------------- 关系 ----------------
    fault_record = db.relationship("FaultRecord", back_populates="network_checks")

    @property
    def is_simulated(self):
        """模板用它判断是否显示「演示 / 模拟数据」角标。"""
        return self.mode == "simulated"

    @property
    def loss_percent(self):
        """丢包率的百分比展示值。"""
        return round((self.loss_rate or 0.0) * 100, 1)

    def __repr__(self):
        return "<NetworkCheck %s/%s %s>" % (self.check_type, self.phase,
                                            "OK" if self.success else "ABNORMAL")
