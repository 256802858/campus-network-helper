# -*- coding: utf-8 -*-
"""
models/scenario.py —— 模拟故障场景库 scenarios
=====================================================================
演示命脉：真实网络故障不可随时复现，课堂演示靠模拟场景。
每个场景存一组「伪造的检测结果」，喂给诊断引擎走完整流程，
同时也作为 tests/ 的 fixture 与知识库样例（一库三用）。

payload 用 Text 存 JSON，结构统一为：
{
  "local_ip":     {"ip": "...", "mask": "...", "gateway": "...", "dns": [...],
                   "adapter": "...", "connected": true, "valid": true},
  "gateway_ping": {"success": true, "sent": 4, "received": 4, "loss_rate": 0.0,
                   "avg_ms": 3.0, "max_ms": 5.0, "min_ms": 1.0},
  "public_ping":  [{...}, {...}],           # 两个白名单公网地址各一条
  "dns_resolve":  [{"domain": "...", "success": true, "resolved_ip": "...",
                    "elapsed_ms": 12.0, "reason": ""}, ...],
  "http_check":   [{"url": "...", "success": true, "status_code": 200,
                    "elapsed_ms": 120.0, "reason": ""}, ...]
}
"""

import json

from extensions import db


class Scenario(db.Model):
    """模拟故障场景（S1~S7）。"""

    __tablename__ = "scenarios"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    code = db.Column(db.String(16), unique=True, nullable=False, index=True,
                     comment="场景编码 S1~S7")
    name = db.Column(db.String(128), nullable=False, comment="场景名称")
    description = db.Column(db.Text, default="", comment="场景说明（演示时展示给学生）")
    payload = db.Column(db.Text, nullable=False, default="{}",
                        comment="一组伪造检测结果，JSON 文本")
    expected_cause = db.Column(db.String(64), default="",
                               comment="预期命中的诊断规则编码，用于自动化测试断言")
    enabled = db.Column(db.Boolean, default=True, nullable=False, comment="是否启用")

    @property
    def payload_dict(self):
        """解析 payload 为字典；数据损坏时返回空字典而不是抛异常。"""
        try:
            value = json.loads(self.payload or "{}")
            return value if isinstance(value, dict) else {}
        except (ValueError, TypeError):
            return {}

    @payload_dict.setter
    def payload_dict(self, value):
        self.payload = json.dumps(value or {}, ensure_ascii=False)

    def __repr__(self):
        return "<Scenario %s %s>" % (self.code, self.name)
