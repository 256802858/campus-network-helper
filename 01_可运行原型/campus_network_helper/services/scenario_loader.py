# -*- coding: utf-8 -*-
"""
services/scenario_loader.py —— 模拟故障场景库加载
=====================================================================
优先从 data/scenarios.json 加载（随项目分发、便于课堂演示）；
数据库 scenarios 表已有数据时直接用库里的（支持管理端将来增删场景）。
幂等同步：seed_data.py 调 sync_scenarios() 把 JSON 灌入数据库。
"""

import json
import os

from config import DATA_DIR

SCENARIO_FILE = os.path.join(DATA_DIR, "scenarios.json")


def load_scenario_file(path=None):
    """读取 scenarios.json，返回场景字典列表；文件缺失/损坏返回 []。"""
    path = path or SCENARIO_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("scenarios", [])
    except (OSError, ValueError):
        return []


def list_scenarios():
    """列出可用场景（数据库优先，回退 JSON 文件）。返回 [(code, name, description)]。"""
    try:
        from extensions import db
        from models.scenario import Scenario
        rows = Scenario.query.filter_by(enabled=True).order_by(Scenario.code).all()
        if rows:
            return [(r.code, r.name, r.description) for r in rows]
    except Exception:  # noqa: BLE001  无应用上下文时回退 JSON
        pass
    return [(s.get("code", ""), s.get("name", ""), s.get("description", ""))
            for s in load_scenario_file() if s.get("enabled", True)]


def get_scenario_payload(code):
    """按场景编码取 payload 原始数据。找不到返回 (None, None)。"""
    # 先查数据库
    try:
        from models.scenario import Scenario
        row = Scenario.query.filter_by(code=code, enabled=True).first()
        if row:
            return row.payload_dict, row.name
    except Exception:  # noqa: BLE001
        pass
    # 回退 JSON 文件
    for s in load_scenario_file():
        if s.get("code") == code and s.get("enabled", True):
            return s.get("payload", {}), s.get("name", "")
    return None, None


def sync_scenarios(session):
    """把 JSON 场景库幂等灌入数据库（seed_data 调用）。"""
    from models.scenario import Scenario
    count = 0
    for s in load_scenario_file():
        code = s.get("code", "")
        if not code:
            continue
        row = session.query(Scenario).filter_by(code=code).first()
        payload = json.dumps(s.get("payload", {}), ensure_ascii=False)
        if row:
            row.name = s.get("name", row.name)
            row.description = s.get("description", row.description)
            row.payload = payload
            row.expected_cause = s.get("expected_cause", row.expected_cause)
            row.enabled = s.get("enabled", True)
        else:
            session.add(Scenario(code=code, name=s.get("name", code),
                                 description=s.get("description", ""),
                                 payload=payload,
                                 expected_cause=s.get("expected_cause", ""),
                                 enabled=s.get("enabled", True)))
        count += 1
    session.commit()
    return count
