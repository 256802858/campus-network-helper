# -*- coding: utf-8 -*-
"""
services/ —— 业务逻辑层（不含任何 HTTP/模板代码，可独立测试）
=====================================================================
模块清单：
  detector.py            本机真实检测 + 统一结果结构（真实/模拟共用）
  scenario_loader.py     加载 S1~S7 场景库（含 JSON 文件与数据库两种来源）
  diagnosis_engine.py    规则式诊断引擎（规则来自 data/diagnosis_rules.json）
  remediation_service.py 按序排查步骤推荐与读取
  retest_service.py      初测 vs 复测对比（恢复/改善/无变化/恶化）
  ticket_generator.py    七段式标准化报修单生成（预览/导出同一函数）
  statistics_service.py  模拟管理端基础统计与 SLA 演示
"""

from . import detector            # noqa: F401
from . import scenario_loader     # noqa: F401
from . import diagnosis_engine    # noqa: F401
from . import remediation_service  # noqa: F401
from . import retest_service      # noqa: F401
from . import ticket_generator    # noqa: F401
from . import statistics_service  # noqa: F401
