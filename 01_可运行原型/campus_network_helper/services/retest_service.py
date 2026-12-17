# -*- coding: utf-8 -*-
"""
services/retest_service.py —— 初测 / 复测对比
=====================================================================
把一次排查记录的 initial 与 retest 检测项按 check_type+target 配对，
用统一的「健康分」比较，得出 recover / improve / unchanged / worse。

健康分设计（分数越高表示链路越健康）：
  success False→True : +2；True→False : -2
  丢包率每下降 25% : +1；每上升 25% : -1
  平均延迟每下降 100ms : +1；每上升 100ms : -1
判定：关键项全部由异常恢复且总分 > 0 → recover；
      总分 > 0 → improve；= 0 → unchanged；< 0 → worse。
"""

from collections import defaultdict


def _key(item):
    """配对键。网关 / 本机地址这类「单实例」检测项按 check_type 配对，
    忽略 target —— 否则切换接入方式后网关 IP 变化，该项会退出 common
    导致对比失真（D4）。公网 / DNS 等按目标配对。"""
    if item.check_type in ("gateway_ping", "local_ip"):
        return (item.check_type, "")
    return (item.check_type, item.target or "")


def _score(old, new):
    s = 0
    if not old.success and new.success:
        s += 2
    elif old.success and not new.success:
        s -= 2
    ol = (old.loss_rate or 0.0)
    nl = (new.loss_rate or 0.0)
    s += int((ol - nl) / 0.25)
    oa = old.avg_latency_ms or 0.0
    na = new.avg_latency_ms or 0.0
    s += int((oa - na) / 100.0)
    return s


def compare_checks(initial_items, retest_items):
    """对比两批检测项，返回 (compare_result, detail列表)。
    两条路径都无数据时返回 ("unchanged", [])，不抛异常。"""
    init_map = {_key(x): x for x in initial_items}
    retest_map = {_key(x): x for x in retest_items}
    common = set(init_map) & set(retest_map)
    if not common:
        return "unchanged", []

    total = 0
    recovered_keys = 0
    abnormal_keys = 0
    detail = []
    for k in sorted(common):
        old, new = init_map[k], retest_map[k]
        sc = _score(old, new)
        total += sc
        if old.abnormal_flag:
            abnormal_keys += 1
            if new.success:
                recovered_keys += 1
        detail.append({
            "check_type": k[0], "target": k[1],
            "old_success": bool(old.success), "new_success": bool(new.success),
            "old_loss": old.loss_rate or 0.0, "new_loss": new.loss_rate or 0.0,
            "old_latency": old.avg_latency_ms, "new_latency": new.avg_latency_ms,
            "delta": sc,
        })

    if total > 0 and abnormal_keys > 0 and recovered_keys == abnormal_keys:
        result = "recover"
    elif total > 0:
        result = "improve"
    elif total < 0:
        result = "worse"
    else:
        result = "unchanged"
    return result, detail


def compare_from_db(session, fault_record_id):
    """从数据库直接取该记录 initial / retest 两批检测项做对比。"""
    from models.network_check import NetworkCheck
    rows = (session.query(NetworkCheck)
            .filter_by(fault_record_id=fault_record_id)
            .order_by(NetworkCheck.check_time).all())
    by_phase = defaultdict(list)
    for r in rows:
        by_phase[r.phase].append(r)
    initial = by_phase.get("initial", [])
    retest = by_phase.get("retest", []) or by_phase.get("final", [])
    return compare_checks(initial, retest)


def compare_result_text(result):
    return {"recover": "已恢复", "improve": "有所改善",
            "unchanged": "无变化", "worse": "恶化"}.get(result, "无变化")


def detect_access_change(initial_rows, retest_rows):
    """判断初测与复检之间「接入方式是否可能已变化」。

    D4：断开以太网改连手机热点时，本机 IP 或默认网关会变。
    此时即便复检显示链路恢复，也不能据此断言校园网已修好 ——
    路由层会据此给出醒目提示，并拒绝标记「自助解决」。

    判定依据（任一成立即视为变化）：
      1) 两次 local_ip 项的 target（解析出的本机 IP）不同；
      2) 两次 gateway_ping 项的 target（默认网关）不同；
      3) 任一侧显式声明为手机热点（declared_access=hotspot，写在 raw_output 前缀里）。
    """
    def pick(rows, check_type):
        for r in rows:
            if r.check_type == check_type:
                return (r.target or "").strip()
        return ""

    init_ip, re_ip = pick(initial_rows, "local_ip"), pick(retest_rows, "local_ip")
    init_gw, re_gw = pick(initial_rows, "gateway_ping"), pick(retest_rows, "gateway_ping")
    changed = bool((init_ip and re_ip and init_ip != re_ip) or
                   (init_gw and re_gw and init_gw != re_gw))
    hotspot_declared = any(
        "declared_access=hotspot" in (r.raw_output or "")
        for r in list(initial_rows) + list(retest_rows))
    return changed or hotspot_declared


def access_changed_from_db(session, fault_record_id):
    """从数据库读取该记录 initial / retest 两批检测项，判断接入方式是否变化。"""
    from models.network_check import NetworkCheck
    rows = (session.query(NetworkCheck)
            .filter_by(fault_record_id=fault_record_id)
            .order_by(NetworkCheck.check_time).all())
    initial = [r for r in rows if r.phase == "initial"]
    retest = [r for r in rows if r.phase in ("retest", "final")]
    return detect_access_change(initial, retest)
