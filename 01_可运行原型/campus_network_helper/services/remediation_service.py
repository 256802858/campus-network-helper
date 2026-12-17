# -*- coding: utf-8 -*-
"""
services/remediation_service.py —— 按序排查步骤推荐
=====================================================================
根据诊断命中的 cause_code，从 remediation_steps 表（或 JSON 文件）
取出适用步骤：规则专属步骤 + ALL 通用步骤，按风险等级 L0→L3 排序，
供检测页渲染成折叠式「按顺序尝试」面板。

关键边界：command_text 只展示不执行；L2/L3 步骤页面会额外高亮提示。
"""

import json
import os

from config import DATA_DIR, Config as C

STEPS_FILE = os.path.join(DATA_DIR, "remediation_steps.json")
_RISK_ORDER = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}


def _is_manual(code):
    """是否「人工判断」步骤（会切换接入方式，自动检测会失真）。
    白名单在 config.MANUAL_JUDGE_STEPS，避免新增数据库列。"""
    return code in C.MANUAL_JUDGE_STEPS


def load_step_file(path=None):
    """读 remediation_steps.json，返回步骤字典列表。"""
    path = path or STEPS_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f).get("steps", [])
    except (OSError, ValueError):
        return []


def sync_steps(session):
    """幂等把 JSON 步骤灌入数据库（seed_data 调用）。"""
    from models.remediation import RemediationStep
    count = 0
    for s in load_step_file():
        code = s.get("step_code", "")
        if not code:
            continue
        row = session.query(RemediationStep).filter_by(step_code=code).first()
        fields = dict(
            step_name=s.get("step_name", code),
            applicable_cause=s.get("applicable_cause", "ALL"),
            description=s.get("description", ""),
            risk_level=s.get("risk_level", "L0"),
            need_admin=bool(s.get("need_admin", False)),
            command_text=s.get("command_text", ""),
            retest_items=s.get("retest_items", ""),
            estimated_time=s.get("estimated_time", ""),
            note=s.get("note", ""),
            enabled=s.get("enabled", True),
        )
        if row:
            for k, v in fields.items():
                setattr(row, k, v)
        else:
            session.add(RemediationStep(step_code=code, **fields))
        count += 1
    session.commit()
    return count


def recommend_steps(cause_codes, session=None):
    """按命中的诊断规则取步骤，返回按风险等级排序的步骤对象列表/字典列表。"""
    codes = set(cause_codes or []) | {"ALL"}
    try:
        from models.remediation import RemediationStep
        q = RemediationStep.query.filter(RemediationStep.enabled.is_(True))
        rows = [r for r in q.all() if r.applicable_cause in codes]
        if rows:  # 数据库已灌库则以库为准
            # 风险 L0→L3 仍为主序；人工判断步骤在同风险内置后，
            # 避免「用手机热点做对比测试」这类会切换接入方式的步骤排在最前。
            rows.sort(key=lambda r: (_RISK_ORDER.get(r.risk_level, 9),
                                     _is_manual(r.step_code), r.id or 0))
            return rows
    except Exception:  # noqa: BLE001  无应用上下文时回退 JSON
        pass
    # 数据库为空 / 未灌库：回退 JSON 文件（一库三用：演示、测试、知识库样例）
    data = [s for s in load_step_file()
            if s.get("enabled", True) and s.get("applicable_cause") in codes]
    data.sort(key=lambda s: (_RISK_ORDER.get(s.get("risk_level"), 9),
                             _is_manual(s.get("step_code", "")),
                             s.get("step_code", "")))
    return data


def steps_as_dicts(steps):
    """统一转成模板可用的字典（数据库对象或 JSON 字典都能吃）。"""
    out = []
    for s in steps:
        if isinstance(s, dict):
            d = dict(s)
            d.setdefault("is_high_risk", d.get("risk_level") in ("L2", "L3"))
            d["is_manual_judge"] = _is_manual(d.get("step_code", ""))
            d.setdefault("retest_item_list",
                         [x for x in (d.get("retest_items") or "").split(",") if x])
            out.append(d)
        else:
            out.append({
                "id": s.id, "step_code": s.step_code, "step_name": s.step_name,
                "applicable_cause": s.applicable_cause, "description": s.description,
                "risk_level": s.risk_level, "need_admin": s.need_admin,
                "command_text": s.command_text, "retest_items": s.retest_items,
                "estimated_time": s.estimated_time, "note": s.note,
                "is_high_risk": s.risk_level in ("L2", "L3"),
                "is_manual_judge": _is_manual(s.step_code),
                "retest_item_list": s.retest_item_list,
            })
    return out
