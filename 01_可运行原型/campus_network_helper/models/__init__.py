# -*- coding: utf-8 -*-
"""
models/__init__.py —— 模型包汇总
=====================================================================
作用：app.py 里 `import models` 会执行本文件，把所有模型类登记到
SQLAlchemy 的元数据（db.Model.metadata）中，db.create_all() 才能建出全部表。

【本包共 10 张表（含 1 张可选）】
    users              用户（学生 / 模拟管理员）
    fault_records      结构化故障排查记录
    network_checks     网络检测结果（真实 / 模拟、初测 / 复测）
    scenarios          模拟故障场景库 S1~S7
    diagnosis_results  诊断引擎输出的可能原因
    remediation_steps  诊断知识库的按序排查步骤
    self_check_logs    学生对每一步自查的执行与结果记录
    tickets            标准化报修单转成的模拟工单
    ticket_processes   工单状态流转与处理意见记录
    attachments        故障截图附件（可选表）

设计约定（面向本科生，刻意保持简单）：
- 不使用 Mixin / 抽象基类 / 复杂继承，每个模型独立可读；
- 状态、角色等常量统一引用 config.Config，避免多处硬编码不一致；
- 列表型字段（故障现象、已尝试操作、附件路径）用 Text 存 JSON 字符串，
  由模型上的 property 负责序列化 / 反序列化；
- 不设置级联删除：课程设计用「归档状态」代替物理删除，避免误删演示数据。
"""

# 导入顺序无严格要求：关系均用字符串类名引用，SQLAlchemy 会延后解析
from .user import User                       # noqa: F401
from .fault_record import FaultRecord        # noqa: F401
from .network_check import NetworkCheck      # noqa: F401
from .scenario import Scenario               # noqa: F401
from .diagnosis import DiagnosisResult       # noqa: F401
from .remediation import RemediationStep     # noqa: F401
from .self_check import SelfCheckLog         # noqa: F401
from .ticket import Ticket, VALID_TRANSITIONS  # noqa: F401
from .ticket_process import TicketProcess    # noqa: F401
from .attachment import Attachment           # noqa: F401

__all__ = [
    "User", "FaultRecord", "NetworkCheck", "Scenario", "DiagnosisResult",
    "RemediationStep", "SelfCheckLog", "Ticket", "VALID_TRANSITIONS",
    "TicketProcess", "Attachment",
]
