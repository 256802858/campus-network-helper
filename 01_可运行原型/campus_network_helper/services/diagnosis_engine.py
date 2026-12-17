# -*- coding: utf-8 -*-
"""
services/diagnosis_engine.py —— 规则式诊断引擎
=====================================================================
规则集中存放在 data/diagnosis_rules.json，本模块只做：
  1) 从 detector 的统一结果 + 排查记录构造上下文 context；
  2) 用通用解释器求 conditions（all/any/not + eq/ne/gt/gte/lt/lte/in）；
  3) 命中的规则按置信度 high>medium>low 与规则顺序排序，输出 rank_no。

措辞严格克制：cause / suggestion 全部使用「可能原因 / 初步判断 / 建议排查方向」，
绝不承诺准确定位故障，也不替代专业人员最终诊断。
"""

import json
import os

from config import DATA_DIR

RULES_FILE = os.path.join(DATA_DIR, "diagnosis_rules.json")
_CONF_RANK = {"high": 0, "medium": 1, "low": 2}


def load_rules(path=None):
    """加载诊断规则；文件缺失/损坏时返回空规则集（不会让服务崩）。"""
    path = path or RULES_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"rules": [], "thresholds": {}}


def _get(field, ctx):
    return ctx.get(field)


def _eval_leaf(leaf, ctx):
    """求值单个条件叶子节点。"""
    field = leaf.get("field", "")
    op = leaf.get("op", "eq")
    value = leaf.get("value")
    actual = _get(field, ctx)
    try:
        if op == "eq":
            return actual == value
        if op == "ne":
            return actual != value
        if op == "gt":
            return actual is not None and float(actual) > float(value)
        if op == "gte":
            return actual is not None and float(actual) >= float(value)
        if op == "lt":
            return actual is not None and float(actual) < float(value)
        if op == "lte":
            return actual is not None and float(actual) <= float(value)
        if op == "in":
            return actual in (value or [])
    except (TypeError, ValueError):
        return False
    return False


def evaluate(cond, ctx):
    """递归求值条件表达式。支持 {"all":[...]}, {"any":[...]}, {"not":...} 及叶子节点。"""
    if not isinstance(cond, dict):
        return False
    if "all" in cond:
        return all(evaluate(x, ctx) for x in cond["all"])
    if "any" in cond:
        return any(evaluate(x, ctx) for x in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], ctx)
    return _eval_leaf(cond, ctx)


def build_context(result, record=None):
    """从统一检测结果构造诊断上下文，并用排查记录补充环境类特征。"""
    ctx = dict(result.get("context") or {})
    if record is not None:
        scope = (record.impact_scope or "")
        ctx["impact_multi"] = scope in ("同宿舍多台", "同楼层多台", "整栋楼疑似")
        ctx["single_site_only"] = getattr(record, "env_single_site_abnormal", "unknown") == "yes"
        ctx["env_proxy"] = getattr(record, "env_proxy", "unknown") == "yes"
        ctx["env_vpn"] = getattr(record, "env_vpn", "unknown") == "yes"
        # D4：把采集到的「手机热点是否正常」纳入上下文，供规则/结论参考
        ctx["env_hotspot_ok"] = getattr(record, "env_hotspot_ok", "unknown") == "yes"
        # 现象里出现「部分网站无法访问」也视为仅个别站点异常线索
        if "部分网站无法访问" in (record.phenomenon_list or []):
            ctx["single_site_only"] = True
    return ctx


def diagnose(result, record=None, top_n=3):
    """执行诊断，返回 (results, summary)。

    results: [{cause_code, cause_name, confidence, evidence, suggestion, rank_no, recommend_ticket, priority_hint}]
    summary: 人话结论横幅文本（与 result.conclusion.text 一致，附加初步判断前缀）
    """
    rules = load_rules().get("rules", [])
    ctx = build_context(result, record)
    hits = []
    for idx, rule in enumerate(rules):
        try:
            matched = evaluate(rule.get("conditions", {}), ctx)
        except Exception:  # noqa: BLE001  单条规则坏了不影响整体
            matched = False
        if matched:
            hits.append({
                "cause_code": rule.get("code", ""),
                "cause_name": rule.get("name", ""),
                "confidence": rule.get("confidence", "low"),
                "evidence": rule.get("evidence", ""),
                "suggestion": rule.get("suggestion", ""),
                "recommend_ticket": bool(rule.get("recommend_ticket", True)),
                "priority_hint": rule.get("priority_hint", "medium"),
                "_order": idx,
            })

    hits.sort(key=lambda h: (_CONF_RANK.get(h["confidence"], 9), h["_order"]))
    hits = hits[:top_n]
    for i, h in enumerate(hits, start=1):
        h.pop("_order", None)
        h["rank_no"] = i

    base = (result.get("conclusion") or {}).get("text", "")
    if not hits:
        summary = base or "本次检测无法给出初步判断，建议保留检测结果并生成报修单交由管理员参考。"
    else:
        summary = base
    return hits, summary


def persist_diagnosis(session, fault_record_id, hits, summary):
    """把诊断结论写入 diagnosis_results 表，并回填排查记录的主因字段。"""
    from models.diagnosis import DiagnosisResult
    from models.fault_record import FaultRecord

    # 同一记录重复检测时先清掉旧的诊断结果，避免累积
    session.query(DiagnosisResult).filter_by(fault_record_id=fault_record_id).delete()
    for h in hits:
        session.add(DiagnosisResult(
            fault_record_id=fault_record_id, cause_code=h["cause_code"],
            cause_name=h["cause_name"], confidence=h["confidence"],
            evidence=h["evidence"], suggestion=h["suggestion"], rank_no=h["rank_no"]))
    rec = session.get(FaultRecord, fault_record_id)
    if rec:
        rec.diagnosis_summary = summary
        rec.main_cause_code = hits[0]["cause_code"] if hits else ""
        rec.confidence = hits[0]["confidence"] if hits else ""
    session.commit()
    return len(hits)
