# -*- coding: utf-8 -*-
"""
routes/admin.py —— 模拟管理端
=====================================================================
仅为课程设计用的「模拟管理端」，用于展示报修单档案、状态流转、
处理记录与基础统计，不等同于真实维修平台，不做任何真实投递/通知。

安全：全部路由要求 admin 角色；学生访问一律 403。
状态流转：改状态必填处理意见，且必须符合 models/ticket.py 的
VALID_TRANSITIONS，非法跳跃（如待受理→已完成）一律拒绝。
"""

from datetime import datetime

from flask import (Blueprint, current_app, flash, jsonify, redirect,
                   render_template, request, url_for)
from flask_login import current_user, login_required
from sqlalchemy import or_

from config import Config as C
from extensions import db
from models.fault_record import FaultRecord
from models.ticket import STATUS_TIME_FIELD, Ticket
from models.ticket_process import TicketProcess
from routes import role_required
from services import statistics_service

admin_bp = Blueprint("admin", __name__)


@admin_bp.route("/")
@login_required
@role_required(C.ROLE_ADMIN)
def dashboard():
    """管理端首页：数字卡片 + 分布与趋势（ECharts 可用，无 JS 时数字卡片仍可读）。"""
    data = statistics_service.overview(db.session)
    return render_template("admin/dashboard.html", data=data)


@admin_bp.route("/tickets")
@login_required
@role_required(C.ROLE_ADMIN)
def tickets():
    """工单列表：组合筛选（状态/故障类型/诊断标签/楼栋/网络类型/优先级/报修人/是否超时）+ 分页。"""
    q = db.session.query(Ticket).join(FaultRecord, Ticket.fault_record_id == FaultRecord.id)

    filters = {
        "status": request.args.get("status", "").strip(),
        "building": request.args.get("building", "").strip(),
        "network_type": request.args.get("network_type", "").strip(),
        "priority": request.args.get("priority", "").strip(),
        "diagnosis": request.args.get("diagnosis", "").strip(),
        "reporter": request.args.get("reporter", "").strip(),
        "overdue": request.args.get("overdue", "").strip(),
    }
    if filters["status"]:
        q = q.filter(Ticket.status == filters["status"])
    if filters["priority"]:
        q = q.filter(Ticket.priority == filters["priority"])
    if filters["building"]:
        q = q.filter(FaultRecord.building.like("%" + filters["building"] + "%"))
    if filters["network_type"]:
        q = q.filter(FaultRecord.network_type == filters["network_type"])
    if filters["diagnosis"]:
        q = q.filter(FaultRecord.main_cause_code == filters["diagnosis"])
    if filters["reporter"]:
        from models.user import User
        q = q.join(User, Ticket.user_id == User.id).filter(
            or_(User.username.like("%" + filters["reporter"] + "%"),
                User.real_name.like("%" + filters["reporter"] + "%")))
    if filters["overdue"] == "1":
        q = q.filter(Ticket.is_overdue.is_(True))

    page = request.args.get("page", 1, type=int)
    pagination = q.order_by(Ticket.created_at.desc()).paginate(
        page=page, per_page=C.PER_PAGE, error_out=False)
    rows = pagination.items

    # 刷新一次超时标记（SLA 演示）
    statistics_service.refresh_overdue_flags(db.session)

    return render_template("admin/tickets.html", pagination=pagination, tickets=rows,
                           filters=filters)


@admin_bp.route("/ticket/<int:ticket_id>")
@login_required
@role_required(C.ROLE_ADMIN)
def ticket_detail(ticket_id):
    """工单详情：检测、诊断、自查、复测、报修单、附件、状态历史、处理记录。"""
    ticket = db.session.get(Ticket, ticket_id)
    if ticket is None:
        from flask import abort
        abort(404)
    rec = ticket.fault_record
    from models.attachment import Attachment
    from models.diagnosis import DiagnosisResult
    from models.self_check import SelfCheckLog
    attachments = db.session.query(Attachment).filter_by(fault_record_id=rec.id).all()
    hits = (db.session.query(DiagnosisResult).filter_by(fault_record_id=rec.id)
            .order_by(DiagnosisResult.rank_no).all())
    logs = (db.session.query(SelfCheckLog).filter_by(fault_record_id=rec.id)
            .order_by(SelfCheckLog.created_at).all())
    from services import retest_service
    cmp_result, cmp_detail = retest_service.compare_from_db(db.session, rec.id)
    allowed_next = Ticket.allowed_next(ticket.status)
    similar = []
    if rec.main_cause_code:
        similar = (db.session.query(Ticket).join(FaultRecord, Ticket.fault_record_id == FaultRecord.id)
                   .filter(Ticket.id != ticket.id,
                           FaultRecord.main_cause_code == rec.main_cause_code)
                   .order_by(Ticket.created_at.desc()).limit(3).all())
    return render_template("admin/ticket_detail.html", ticket=ticket, record=rec,
                           attachments=attachments, hits=hits, logs=logs,
                           compare_result=cmp_result, compare_detail=cmp_detail,
                           allowed_next=allowed_next, similar=similar)


@admin_bp.route("/ticket/<int:ticket_id>/status", methods=["POST"])
@login_required
@role_required(C.ROLE_ADMIN)
def ticket_status(ticket_id):
    """状态流转：必填处理意见 + 合法流转校验 + 自动时间戳 + 留痕。"""
    ticket = db.session.get(Ticket, ticket_id)
    if ticket is None:
        from flask import abort
        abort(404)
    new_status = (request.form.get("new_status") or "").strip()
    comment = (request.form.get("comment") or "").strip()
    priority = (request.form.get("priority") or "").strip()

    if not new_status:
        flash("请选择新状态。", "danger")
        return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))
    if not comment:
        flash("修改状态必须填写处理意见（学生端可见）。", "danger")
        return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))
    if not ticket.can_transition_to(new_status):
        flash("非法状态跳跃：%s → %s 不在允许的流转表内。" % (ticket.status, new_status), "danger")
        return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))
    if priority in ("low", "medium", "high"):
        ticket.priority = priority  # 优先级可手动调整（仅模拟建议）

    old = ticket.status
    ticket.status = new_status
    time_field = STATUS_TIME_FIELD.get(new_status)
    if time_field:
        setattr(ticket, time_field, datetime.now())
    db.session.add(TicketProcess(ticket_id=ticket.id, operator_id=current_user.id,
                                 action="change_status", from_status=old,
                                 to_status=new_status, comment=comment[:1000]))
    db.session.commit()
    flash("工单已从「%s」流转到「%s」。" % (old, new_status), "success")
    return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))


@admin_bp.route("/ticket/<int:ticket_id>/comment", methods=["POST"])
@login_required
@role_required(C.ROLE_ADMIN)
def ticket_comment(ticket_id):
    """仅添加处理意见，不改状态（学生端模拟反馈可见）。"""
    ticket = db.session.get(Ticket, ticket_id)
    if ticket is None:
        from flask import abort
        abort(404)
    comment = (request.form.get("comment") or "").strip()
    if not comment:
        flash("处理意见不能为空。", "danger")
        return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))
    db.session.add(TicketProcess(ticket_id=ticket.id, operator_id=current_user.id,
                                 action="comment", from_status=ticket.status,
                                 to_status=ticket.status, comment=comment[:1000]))
    db.session.commit()
    flash("处理意见已记录（学生端可见）。", "success")
    return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))


@admin_bp.route("/statistics")
@login_required
@role_required(C.ROLE_ADMIN)
def statistics():
    """统计页：分布、近 7 天趋势、处理时长（演示级）。"""
    data = statistics_service.overview(db.session)
    return render_template("admin/statistics.html", data=data)


@admin_bp.route("/api/stats")
@login_required
@role_required(C.ROLE_ADMIN)
def api_stats():
    """ECharts 数据接口（仅管理端）。"""
    return jsonify(statistics_service.overview(db.session))
