# -*- coding: utf-8 -*-
"""
services/statistics_service.py —— 模拟管理端基础统计与 SLA 演示
=====================================================================
全部基于预置/演示数据计算，数字卡片与 ECharts 都可用。
SLA 超时是简单演示规则：待受理超 2h、高优先级超 4h、处理中超 24h。
处理时长由 submitted/accepted/processing/finished 时间戳计算。
"""

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from config import Config as C


def _hours_since(dt, now):
    if not dt:
        return None
    try:
        return (now - dt).total_seconds() / 3600.0
    except Exception:  # noqa: BLE001
        return None


def compute_overdue(ticket, now=None):
    """判断单张工单是否超时（SLA 演示规则）。"""
    now = now or datetime.now()
    if ticket.status == C.TICKET_CLOSED:
        return False
    h = _hours_since(ticket.submitted_at or ticket.created_at, now)
    if h is None:
        return False
    if ticket.status == C.TICKET_PENDING and h > C.SLA_PENDING_HOURS:
        return True
    if ticket.priority == "high" and h > C.SLA_HIGH_PRIORITY_HOURS:
        return True
    if ticket.status == C.TICKET_PROCESSING and h > C.SLA_PROCESSING_HOURS:
        return True
    return False


def refresh_overdue_flags(session, now=None):
    """批量刷新 is_overdue 标记，返回超时工单数。seed 与统计页都会调用。"""
    from models.ticket import Ticket
    now = now or datetime.now()
    rows = session.query(Ticket).all()
    n = 0
    for t in rows:
        t.is_overdue = compute_overdue(t, now)
        if t.is_overdue:
            n += 1
    session.commit()
    return n


def overview(session, now=None):
    """管理端首页数字卡片 + 各维度分布 + 近 7 天趋势 + 处理时长。"""
    from models.fault_record import FaultRecord
    from models.ticket import Ticket
    now = now or datetime.now()

    tickets = session.query(Ticket).all()
    records = session.query(FaultRecord).all()

    status_count = Counter(t.status for t in tickets)
    cards = {
        "pending": status_count.get(C.TICKET_PENDING, 0),
        "accepted": status_count.get(C.TICKET_ACCEPTED, 0),
        "processing": status_count.get(C.TICKET_PROCESSING, 0),
        "finished": status_count.get(C.TICKET_FINISHED, 0),
        "overdue": sum(1 for t in tickets if t.is_overdue),
        "self_resolved": sum(1 for r in records if r.self_resolved),
        "ticket_generated": len(tickets),
        "total_records": len(records),
    }

    # 维度分布
    by_fault_type = Counter(r.network_type or "未填写" for r in records)
    by_building = Counter(r.building or "未填写" for r in records)
    by_network = Counter(r.network_type or "未填写" for r in records)
    by_diagnosis = Counter(r.main_cause_code or "未诊断" for r in records)
    by_status = Counter(t.status for t in tickets)

    # 近 7 天趋势（按报修单提交日 / 记录创建日）
    trend = []
    for i in range(6, -1, -1):
        day = (now - timedelta(days=i)).date()
        cnt_t = sum(1 for t in tickets if (t.submitted_at or t.created_at) and
                    (t.submitted_at or t.created_at).date() == day)
        cnt_r = sum(1 for r in records if r.created_at and r.created_at.date() == day)
        trend.append({"date": day.strftime("%m-%d"), "tickets": cnt_t, "records": cnt_r})

    # 处理时长统计
    accept_costs, process_costs = [], []
    for t in tickets:
        if t.submitted_at and t.accepted_at:
            accept_costs.append((t.accepted_at - t.submitted_at).total_seconds() / 60.0)
        if t.accepted_at and t.finished_at:
            process_costs.append((t.finished_at - t.accepted_at).total_seconds() / 60.0)

    def avg(xs):
        return round(sum(xs) / len(xs), 1) if xs else 0.0

    duration = {
        "avg_accept_min": avg(accept_costs),
        "avg_process_min": avg(process_costs),
        "overdue_count": cards["overdue"],
        "sample_accept": len(accept_costs),
        "sample_process": len(process_costs),
    }

    def to_series(counter):
        return [{"name": k, "value": v} for k, v in counter.most_common()]

    return {
        "cards": cards,
        "status_distribution": to_series(by_status),
        "fault_type_distribution": to_series(by_fault_type),
        "building_distribution": to_series(by_building),
        "network_distribution": to_series(by_network),
        "diagnosis_distribution": to_series(by_diagnosis),
        "trend": trend,
        "duration": duration,
    }
