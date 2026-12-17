# -*- coding: utf-8 -*-
"""
routes/student.py —— 学生端全部路由
=====================================================================
主线：新建记录 → 检测（真实/模拟）→ 诊断 → 按序自查（每步自动复检
      并与初测对比）→ 自助解决 或 生成七段式报修单 → 历史查询。

权限：所有路由都要求登录且角色为学生；每条记录都校验归属，
学生只能看/改自己的记录（越权一律 404，不泄露存在性）。
"""

import os
import uuid
from datetime import datetime, timedelta

from flask import (Blueprint, current_app, flash, redirect, render_template,
                   request, send_file, url_for)
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename

from config import Config as C
from extensions import db
from models.attachment import Attachment
from models.diagnosis import DiagnosisResult
from models.fault_record import (FAULT_PHENOMENA, IMPACT_SCOPES, NETWORK_TYPES,
                                 TRIED_ACTION_OPTIONS, FaultRecord)
from models.network_check import NetworkCheck
from models.self_check import SelfCheckLog
from models.ticket import Ticket
from models.ticket_process import TicketProcess
from routes import role_required
from services import detector, diagnosis_engine, remediation_service, retest_service
from services.scenario_loader import get_scenario_payload, list_scenarios
from services.ticket_generator import (build_ticket_text, export_docx_bytes,
                                       export_txt_bytes, generate_ticket_no)

student_bp = Blueprint("student", __name__)


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------
def _my_record_or_404(record_id):
    """取当前学生的记录；不属于自己或不存在都返回 404（不泄露存在性）。"""
    rec = db.session.get(FaultRecord, record_id)
    if rec is None or rec.user_id != current_user.id:
        from flask import abort
        abort(404)
    return rec


def _parse_occur_time(raw):
    """解析 datetime-local（2026-12-01T10:30）或 2026-12-01 10:30。"""
    raw = (raw or "").strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def _generate_record_no():
    """排查记录编号 RC+YYYYMMDD+3 位当日序号。"""
    prefix = "RC" + datetime.now().strftime("%Y%m%d")
    count = db.session.query(FaultRecord).filter(
        FaultRecord.record_no.like(prefix + "%")).count()
    return "%s%03d" % (prefix, count + 1)


def _is_demo_account():
    """当前账号是否允许使用模拟检测 S1~S7（D1 唯一口径：配置白名单）。"""
    return bool(getattr(current_user, "is_demo", False))


def _clean_access(raw):
    """接入方式声明白名单校验，非法值一律回落 unknown。"""
    raw = (raw or "unknown").strip()
    return raw if raw in C.DECLARED_ACCESS else "unknown"


def _access_of(result):
    """从统一检测结果里取回学生声明的接入方式。"""
    return _clean_access((result or {}).get("local_ip", {}).get("declared_access"))


def _persist_checks(record, result, phase):
    """把统一结果的 items 写入 network_checks 表（先清同 phase 旧数据，避免重复检测累积）。

    local_ip 项写入前会在 raw_output 前缀补上 declared_access 标记：
    retest_service.detect_access_change() 靠检索 "declared_access=hotspot"
    识别「声明使用手机热点」（D4），只改入库的 raw_output，不影响
    result["context"] 与诊断（诊断从 context 取接入方式）。"""
    access = _access_of(result)
    db.session.query(NetworkCheck).filter_by(
        fault_record_id=record.id, phase=phase).delete()
    for it in result.get("items", []):
        raw = it.get("raw_output", "")
        if it["check_type"] == "local_ip":
            tag = "declared_access=%s | " % access
            if "declared_access=" not in raw:
                raw = tag + raw
        db.session.add(NetworkCheck(
            fault_record_id=record.id, mode=result.get("mode", "real"), phase=phase,
            check_type=it["check_type"], target=it.get("target", ""),
            success=it["success"], sent_count=it.get("sent_count", 0),
            received_count=it.get("received_count", 0), loss_rate=it.get("loss_rate", 0.0),
            avg_latency_ms=it.get("avg_latency_ms"), max_latency_ms=it.get("max_latency_ms"),
            min_latency_ms=it.get("min_latency_ms"), resolved_ip=it.get("resolved_ip", ""),
            raw_output=raw, abnormal_flag=it.get("abnormal_flag", False),
            suggestion=it.get("suggestion", "")))
    # 检测完成即进入「排查中」状态（草稿 → 排查中）
    record.status = C.RECORD_CHECKING
    db.session.commit()


def _self_check_rows(record):
    """取该记录的自查日志，转成 [(步骤名, 结果中文, 备注)] 供报修单使用。"""
    rows = (db.session.query(SelfCheckLog)
            .filter_by(fault_record_id=record.id)
            .order_by(SelfCheckLog.created_at).all())
    out = []
    for r in rows:
        step_name = r.step.step_name if r.step else ("步骤 #%s" % r.step_id)
        out.append((step_name, r.result_text, r.user_note or ""))
    return out


def _ticket_text_for(record, ticket_no=""):
    """统一构造报修单全文（预览与导出共用）。"""
    result = record.last_result
    hits = []
    for d in (db.session.query(DiagnosisResult)
              .filter_by(fault_record_id=record.id)
              .order_by(DiagnosisResult.rank_no).all()):
        hits.append({"cause_code": d.cause_code, "cause_name": d.cause_name,
                     "confidence": d.confidence, "evidence": d.evidence,
                     "suggestion": d.suggestion, "rank_no": d.rank_no})
    cmp_result, _ = retest_service.compare_from_db(db.session, record.id)
    access_changed = retest_service.access_changed_from_db(db.session, record.id)
    attachments = [a.file_name for a in
                   (db.session.query(Attachment).filter_by(fault_record_id=record.id).all())]
    return build_ticket_text(record, current_user, result, diagnosis_hits=hits,
                             self_check_rows=_self_check_rows(record),
                             compare_result=cmp_result, attachments=attachments,
                             now=datetime.now(), ticket_no=ticket_no,
                             access_changed=access_changed)


# ---------------------------------------------------------------------------
# 首页 / 记录 CRUD
# ---------------------------------------------------------------------------
@student_bp.route("/")
@login_required
@role_required(C.ROLE_STUDENT)
def home():
    """学生首页：我的记录数、待办、自助解决数、快捷入口。"""
    q = FaultRecord.query.filter_by(user_id=current_user.id)
    stats = {
        "total": q.count(),
        "draft": q.filter_by(status=C.RECORD_DRAFT).count(),
        "checking": q.filter_by(status=C.RECORD_CHECKING).count(),
        "self_resolved": q.filter_by(status=C.RECORD_SELF_RESOLVED).count(),
        "ticket_generated": q.filter_by(status=C.RECORD_TICKET_GENERATED).count(),
    }
    recent = q.order_by(FaultRecord.created_at.desc()).limit(5).all()
    return render_template("student/home.html", stats=stats, recent=recent)


@student_bp.route("/records")
@login_required
@role_required(C.ROLE_STUDENT)
def records():
    """我的记录列表，支持按状态 / 故障类型筛选。"""
    q = FaultRecord.query.filter_by(user_id=current_user.id)
    status = request.args.get("status", "").strip()
    ntype = request.args.get("network_type", "").strip()
    if status:
        q = q.filter(FaultRecord.status == status)
    if ntype:
        q = q.filter(FaultRecord.network_type == ntype)
    page = request.args.get("page", 1, type=int)
    pagination = q.order_by(FaultRecord.created_at.desc()).paginate(
        page=page, per_page=C.PER_PAGE, error_out=False)
    return render_template("student/records.html", pagination=pagination,
                           records=pagination.items, status=status, ntype=ntype,
                           network_types=NETWORK_TYPES)


@student_bp.route("/record/new", methods=["GET", "POST"])
@login_required
@role_required(C.ROLE_STUDENT)
def record_new():
    """新建排查记录（结构化采集）。默认带出常用地点。"""
    default_time = datetime.now().strftime("%Y-%m-%dT%H:%M")
    if request.method == "POST":
        errors, data = _validate_record_form()
        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("student/record_form.html", mode="new",
                                   form=request.form, phenomena=FAULT_PHENOMENA,
                                   network_types=NETWORK_TYPES, impacts=IMPACT_SCOPES,
                                   tried_options=TRIED_ACTION_OPTIONS,
                                   user=current_user, now=default_time)
        rec = FaultRecord(user_id=current_user.id, record_no=_generate_record_no(),
                          occur_time=data["occur_time"], campus=data["campus"],
                          building=data["building"], floor=data["floor"], room=data["room"],
                          location_note=data["location_note"], network_type=data["network_type"],
                          fault_description=data["fault_description"],
                          impact_scope=data["impact_scope"], status=C.RECORD_DRAFT)
        for k in ("env_proxy", "env_vpn", "env_authed", "env_manual_dns",
                  "env_hotspot_ok", "env_other_device_ok", "env_single_site_abnormal"):
            setattr(rec, k, data[k])
        rec.phenomenon_list = data["phenomena"]
        rec.tried_action_list = data["tried_actions"]
        db.session.add(rec)
        db.session.commit()
        flash("记录已创建，编号 %s，接下来可以执行网络检测。" % rec.record_no, "success")
        return redirect(url_for("student.detect", record_id=rec.id))
    return render_template("student/record_form.html", mode="new", form={},
                           phenomena=FAULT_PHENOMENA, network_types=NETWORK_TYPES,
                           impacts=IMPACT_SCOPES, tried_options=TRIED_ACTION_OPTIONS,
                           user=current_user, now=default_time)


@student_bp.route("/record/<int:record_id>/edit", methods=["GET", "POST"])
@login_required
@role_required(C.ROLE_STUDENT)
def record_edit(record_id):
    """编辑排查记录（不改变已生成的工单）。"""
    rec = _my_record_or_404(record_id)
    default_time = (rec.occur_time.strftime("%Y-%m-%dT%H:%M")
                    if rec.occur_time else datetime.now().strftime("%Y-%m-%dT%H:%M"))
    if request.method == "POST":
        errors, data = _validate_record_form()
        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("student/record_form.html", mode="edit", form=request.form,
                                   record=rec, phenomena=FAULT_PHENOMENA,
                                   network_types=NETWORK_TYPES, impacts=IMPACT_SCOPES,
                                   tried_options=TRIED_ACTION_OPTIONS, user=current_user,
                                   now=default_time)
        rec.occur_time = data["occur_time"]
        rec.campus, rec.building = data["campus"], data["building"]
        rec.floor, rec.room = data["floor"], data["room"]
        rec.location_note = data["location_note"]
        rec.network_type = data["network_type"]
        rec.fault_description = data["fault_description"]
        rec.impact_scope = data["impact_scope"]
        for k in ("env_proxy", "env_vpn", "env_authed", "env_manual_dns",
                  "env_hotspot_ok", "env_other_device_ok", "env_single_site_abnormal"):
            setattr(rec, k, data[k])
        rec.phenomenon_list = data["phenomena"]
        rec.tried_action_list = data["tried_actions"]
        db.session.commit()
        flash("记录已更新。", "success")
        return redirect(url_for("student.record_detail", record_id=rec.id))
    return render_template("student/record_form.html", mode="edit", form={}, record=rec,
                           phenomena=FAULT_PHENOMENA, network_types=NETWORK_TYPES,
                           impacts=IMPACT_SCOPES, tried_options=TRIED_ACTION_OPTIONS,
                           user=current_user, now=default_time)


def _validate_record_form():
    """后端逐字段校验结构化采集表单，返回 (errors, data)。"""
    f = request.form
    errors = []
    data = {}
    occur = _parse_occur_time(f.get("occur_time"))
    if occur is None:
        errors.append("故障时间格式不正确，请重新选择。")
        occur = datetime.now()
    if occur > datetime.now() + timedelta(minutes=5):
        errors.append("故障时间不能是明显的未来时间。")
    data["occur_time"] = occur
    data["campus"] = (f.get("campus") or "").strip()
    data["building"] = (f.get("building") or "").strip()
    data["floor"] = (f.get("floor") or "").strip()
    data["room"] = (f.get("room") or "").strip()
    data["location_note"] = (f.get("location_note") or "").strip()
    if not data["building"]:
        errors.append("楼栋为必填项。")
    if not data["room"]:
        errors.append("房间号为必填项。")
    data["network_type"] = (f.get("network_type") or "").strip()
    if data["network_type"] not in NETWORK_TYPES:
        errors.append("请选择有效的网络类型。")
    phenomena = [x for x in f.getlist("phenomenon") if x in FAULT_PHENOMENA]
    if not phenomena:
        errors.append("请至少选择一项故障现象。")
    if "其他" in phenomena and not (f.get("phenomenon_other") or "").strip():
        errors.append("选择「其他」时请补充具体现象。")
    data["phenomena"] = phenomena
    data["fault_description"] = (f.get("fault_description") or "").strip()
    if len(data["fault_description"]) < 10:
        errors.append("故障详细描述至少 10 个字，便于管理员判断。")
    data["impact_scope"] = (f.get("impact_scope") or "不确定").strip()
    if data["impact_scope"] not in IMPACT_SCOPES:
        data["impact_scope"] = "不确定"
    for k in ("env_proxy", "env_vpn", "env_authed", "env_manual_dns",
              "env_hotspot_ok", "env_other_device_ok", "env_single_site_abnormal"):
        v = (f.get(k) or "unknown").strip()
        data[k] = v if v in ("yes", "no", "unknown") else "unknown"
    data["tried_actions"] = [x for x in f.getlist("tried_action") if x in TRIED_ACTION_OPTIONS]
    return errors, data


# ---------------------------------------------------------------------------
# 检测 / 按序自查（每步自动复检）/ 自助解决
# ---------------------------------------------------------------------------
@student_bp.route("/record/<int:record_id>/detect", methods=["GET", "POST"])
@login_required
@role_required(C.ROLE_STUDENT)
def detect(record_id):
    """检测页：GET 展示当前结果与自查面板；POST 执行检测（真实/模拟）。"""
    rec = _my_record_or_404(record_id)
    if request.method == "POST":
        mode = request.form.get("mode", "real")
        include_http = request.form.get("include_http") == "on"
        access = _clean_access(request.form.get("access_type"))
        # D1：只有演示账号能用模拟检测。前端只是隐藏入口，这里才是硬边界，
        # 直接构造 POST 也会被拦下，绝不允许普通学生账号接触演示数据。
        if mode == "simulated" and not _is_demo_account():
            from flask import abort
            abort(403)
        if mode == "simulated":
            code = request.form.get("scenario_code", "S1")
            payload, name = get_scenario_payload(code)
            if payload is None:
                flash("所选模拟场景不存在或已停用。", "danger")
                return redirect(url_for("student.detect", record_id=rec.id))
            result = detector.run_detection(mode="simulated", scenario_payload=payload,
                                            scenario_code=code, scenario_name=name,
                                            declared_access=access)
            scenario_meta = {"code": code, "name": name}
        else:
            result = detector.run_detection(mode="real", include_http=include_http,
                                            declared_access=access)
            result["include_http"] = include_http
            result["http_enabled"] = include_http
            scenario_meta = {"code": "", "name": ""}

        _persist_checks(rec, result, phase="initial")
        hits, summary = diagnosis_engine.diagnose(result, record=rec)
        diagnosis_engine.persist_diagnosis(db.session, rec.id, hits, summary)
        rec.last_result = result
        db.session.commit()
        if mode == "simulated":
            flash("已按模拟场景 %s（%s）完成检测。注意：这是演示/模拟数据。" %
                  (scenario_meta["code"], scenario_meta["name"]), "warning")
        else:
            flash("已完成本机真实检测。结果来自服务所在主机执行的系统命令。", "info")
        return redirect(url_for("student.detect", record_id=rec.id))

    # GET：渲染当前结果
    result = rec.last_result
    if not result:
        result = {"links": {}, "conclusion": {}, "items": [], "local_ip": {},
                  "gateway_ping": {}, "public_ping": [], "dns_resolve": [],
                  "http_check": [], "mode": "real"}
    hits = (db.session.query(DiagnosisResult).filter_by(fault_record_id=rec.id)
            .order_by(DiagnosisResult.rank_no).all())
    steps = remediation_service.steps_as_dicts(
        remediation_service.recommend_steps([h.cause_code for h in hits] or ["ALL"]))
    logs = {r.step_id: r for r in
            db.session.query(SelfCheckLog).filter_by(fault_record_id=rec.id).all()}
    cmp_result, cmp_detail = retest_service.compare_from_db(db.session, rec.id)
    return render_template(
        "student/detect.html", record=rec, result=result, hits=hits,
        steps=steps, logs=logs, scenarios=list_scenarios(),
        compare_result=cmp_result, compare_detail=cmp_detail,
        has_initial=bool(rec.last_result), has_retest=bool(cmp_detail),
        is_demo=_is_demo_account(), declared_access=_access_of(result),
        access_changed=retest_service.access_changed_from_db(db.session, rec.id),
        network_types=NETWORK_TYPES, phenomena=FAULT_PHENOMENA,
        impacts=IMPACT_SCOPES, tried_options=TRIED_ACTION_OPTIONS)


@student_bp.route("/record/<int:record_id>/self-check", methods=["POST"])
@login_required
@role_required(C.ROLE_STUDENT)
def self_check(record_id):
    """按序自查单线流程：点「执行并检测是否恢复」后端自动复检并与初测对比。

    三条分支：
      A 人工判断步骤（MANUAL_JUDGE_STEPS）——只写日志，不跑自动检测；
      B 跳过（status=skip）——只写日志，不跑自动检测；
      C 执行（其余情况）——写日志后立即跑一次检测（demo 账号用模拟场景，
        普通账号强制真实检测，忽略表单里的 mode/retest_scenario），
        结果作为 phase="retest" 入库（每次覆盖上一次），再与初测
        （phase="initial"）对比回填本步 result；若期间接入方式变化，
        结果保持 unknown 并提示学生切回校园网。

    同一记录 + 同一步骤 + 同一用户重复提交时覆盖旧日志。"""
    rec = _my_record_or_404(record_id)
    step_id = request.form.get("step_id", type=int)
    status = request.form.get("status", "done")
    note = (request.form.get("user_note") or "").strip()
    if not step_id:
        flash("缺少步骤信息。", "danger")
        return redirect(url_for("student.detect", record_id=rec.id))
    from models.remediation import RemediationStep
    step = db.session.get(RemediationStep, step_id)
    if step is None:
        flash("步骤不存在。", "danger")
        return redirect(url_for("student.detect", record_id=rec.id))
    if status not in ("done", "skip", "unable"):
        status = "done"

    # 写/更新自查日志（result 先置 unknown，分支 C 复检后再回填）
    log = db.session.query(SelfCheckLog).filter_by(
        fault_record_id=rec.id, step_id=step_id, user_id=current_user.id).first()
    if log is None:
        log = SelfCheckLog(fault_record_id=rec.id, step_id=step_id, user_id=current_user.id)
        db.session.add(log)
    log.status, log.result, log.user_note = status, "unknown", note[:500]
    db.session.commit()

    # 分支 A：人工判断步骤（会切换接入方式，自动检测会失真）
    if step.step_code in C.MANUAL_JUDGE_STEPS:
        flash("本步为人工判断，未执行自动检测；请切回校园网后继续。", "info")
        return redirect(url_for("student.detect", record_id=rec.id))
    # 分支 B：跳过本步
    if status == "skip":
        flash("已跳过本步（未执行自动检测）。", "info")
        return redirect(url_for("student.detect", record_id=rec.id))

    # 分支 C：执行 —— 立即复检一次（沿用初测声明的接入方式）
    access = _access_of(rec.last_result)
    if _is_demo_account():
        code = (request.form.get("retest_scenario")
                or (rec.last_result or {}).get("scenario_code") or "S1")
        payload, name = get_scenario_payload(code)
        if payload is None:
            # 场景码无效：回退沿用当前场景
            code = (rec.last_result or {}).get("scenario_code") or "S1"
            payload, name = get_scenario_payload(code)
        if payload is None:
            code, (payload, name) = "S1", get_scenario_payload("S1")
        result = detector.run_detection(mode="simulated", scenario_payload=payload,
                                        scenario_code=code, scenario_name=name,
                                        declared_access=access)
    else:
        # 普通账号一律真实检测，忽略任何 mode / retest_scenario 表单值，
        # 防止构造 POST 绕过演示隔离（D1 服务端口径）。
        result = detector.run_detection(mode="real", declared_access=access)
    _persist_checks(rec, result, phase="retest")
    hits, summary = diagnosis_engine.diagnose(result, record=rec)
    diagnosis_engine.persist_diagnosis(db.session, rec.id, hits, summary)
    # last_result 语义 = 最新一次检测；初测基准由 phase="initial" 的 network_checks 保留
    rec.last_result = result
    db.session.commit()

    cmp_result, _ = retest_service.compare_from_db(db.session, rec.id)
    changed = retest_service.access_changed_from_db(db.session, rec.id)
    if changed:
        log.result = "unknown"
    else:
        log.result = {"recover": "resolved", "improve": "improved"}.get(
            cmp_result, "unchanged")
    db.session.commit()

    # 面板序号（与检测页展示一致），取不到时退回 step_id
    diag_hits = (db.session.query(DiagnosisResult).filter_by(fault_record_id=rec.id)
                 .order_by(DiagnosisResult.rank_no).all())
    steps = remediation_service.steps_as_dicts(
        remediation_service.recommend_steps([h.cause_code for h in diag_hits] or ["ALL"]))
    step_no = next((i for i, s in enumerate(steps, 1) if s.get("id") == step_id), step_id)
    flash("第 %d 步已完成，复检对比：%s。" % (step_no,
          retest_service.compare_result_text(cmp_result)), "info")
    if changed:
        flash("检测到接入方式可能已变化，本次复检不作为校园网恢复依据，"
              "请切回原校园网（WLAN / 有线）后重新检测。", "warning")
    return redirect(url_for("student.detect", record_id=rec.id))


@student_bp.route("/record/<int:record_id>/resolve", methods=["POST"])
@login_required
@role_required(C.ROLE_STUDENT)
def resolve(record_id):
    """学生确认已自助解决。

    允许标记的条件（满足其一）：
      1) 复检对比为「已恢复 / 有所改善」；
      2) 最近一次检测本身无异常（blocked_at == "none"，初测全绿的
         普通学生也能直接结束排查，不必走复检）。
    若初测与复检之间接入方式可能已变化，先拒绝并要求切回原接入方式。"""
    rec = _my_record_or_404(record_id)
    if retest_service.access_changed_from_db(db.session, rec.id):
        flash("检测到接入方式可能已变化，请先切回原接入方式再复检，暂不能标记自助解决。",
              "warning")
        return redirect(url_for("student.detect", record_id=rec.id))
    cmp_result, _ = retest_service.compare_from_db(db.session, rec.id)
    result = rec.last_result or {}
    if not (cmp_result in ("recover", "improve")
            or result.get("conclusion", {}).get("blocked_at") == "none"):
        flash("最近一次检测仍显示异常，建议继续按序排查或生成报修单。", "warning")
        return redirect(url_for("student.detect", record_id=rec.id))
    rec.self_resolved = True
    rec.resolved_at = datetime.now()
    rec.status = C.RECORD_SELF_RESOLVED
    rec.need_ticket = False
    db.session.commit()
    flash("已标记为「自助解决」，祝使用顺利。", "success")
    return redirect(url_for("student.record_detail", record_id=rec.id))


# ---------------------------------------------------------------------------
# 报修单：预览 / 保存 / 导出
# ---------------------------------------------------------------------------
@student_bp.route("/record/<int:record_id>/ticket", methods=["GET"])
@login_required
@role_required(C.ROLE_STUDENT)
def ticket_preview(record_id):
    """报修单预览。已有工单则显示正式编号，否则显示「保存后生成」。"""
    rec = _my_record_or_404(record_id)
    ticket = Ticket.query.filter_by(fault_record_id=rec.id).first()
    if ticket:
        text = ticket.content
    else:
        text = _ticket_text_for(rec, ticket_no="")
    missing = []
    if not (rec.fault_description and len(rec.fault_description) >= 10):
        missing.append("故障详细描述（至少 10 字）")
    if not rec.phenomenon_list:
        missing.append("故障现象（至少一项）")
    if not rec.last_result:
        missing.append("网络检测（尚未执行）")
    return render_template("student/ticket_preview.html", record=rec, ticket=ticket,
                           ticket_text=text, missing=missing)


@student_bp.route("/record/<int:record_id>/ticket/save", methods=["POST"])
@login_required
@role_required(C.ROLE_STUDENT)
def ticket_save(record_id):
    """确认保存报修单：生成 RO 编号、写入 tickets、记录创建流水、更新记录状态。"""
    rec = _my_record_or_404(record_id)
    if Ticket.query.filter_by(fault_record_id=rec.id).first():
        flash("该记录已生成过报修单，请勿重复生成。", "warning")
        return redirect(url_for("student.ticket_preview", record_id=rec.id))
    if not rec.last_result:
        flash("请先执行一次网络检测，再生成报修单。", "danger")
        return redirect(url_for("student.detect", record_id=rec.id))

    ticket_no = generate_ticket_no(db.session)
    text = _ticket_text_for(rec, ticket_no=ticket_no)
    first = (db.session.query(DiagnosisResult).filter_by(fault_record_id=rec.id)
             .order_by(DiagnosisResult.rank_no).first())
    title = "%s %s %s" % (rec.location_text or "未填地点",
                          rec.network_type or "",
                          first.cause_name if first else "网络故障")
    ticket = Ticket(ticket_no=ticket_no, fault_record_id=rec.id, user_id=current_user.id,
                    title=title.strip(), content=text, status=C.TICKET_PENDING,
                    priority=(first.confidence if first else "medium"), submitted_at=datetime.now())
    db.session.add(ticket)
    db.session.flush()
    db.session.add(TicketProcess(ticket_id=ticket.id, operator_id=current_user.id,
                                 action="create", from_status="", to_status=C.TICKET_PENDING,
                                 comment="学生生成标准化报修单（模拟管理端接收）"))
    rec.need_ticket = True
    rec.status = C.RECORD_TICKET_GENERATED
    db.session.commit()
    flash("报修单已生成，编号 %s。可在预览页复制或导出。" % ticket_no, "success")
    return redirect(url_for("student.ticket_preview", record_id=rec.id))


@student_bp.route("/record/<int:record_id>/ticket/export/txt")
@login_required
@role_required(C.ROLE_STUDENT)
def ticket_export_txt(record_id):
    """导出 TXT（UTF-8 BOM，Windows 记事本不乱码）。"""
    rec = _my_record_or_404(record_id)
    ticket = Ticket.query.filter_by(fault_record_id=rec.id).first()
    text = ticket.content if ticket else _ticket_text_for(rec)
    no = ticket.ticket_no if ticket else ("RC" + rec.record_no)
    import io
    return send_file(io.BytesIO(export_txt_bytes(text)),
                     mimetype="text/plain; charset=utf-8",
                     as_attachment=True, download_name="报修单_%s.txt" % no)


@student_bp.route("/record/<int:record_id>/ticket/export/docx")
@login_required
@role_required(C.ROLE_STUDENT)
def ticket_export_docx(record_id):
    """导出 Word（python-docx 未安装时给出提示并降级）。"""
    rec = _my_record_or_404(record_id)
    ticket = Ticket.query.filter_by(fault_record_id=rec.id).first()
    text = ticket.content if ticket else _ticket_text_for(rec)
    no = ticket.ticket_no if ticket else ("RC" + rec.record_no)
    data = export_docx_bytes(text)
    if data is None:
        flash("未安装 python-docx，已降级为 TXT 导出。可执行 pip install python-docx 后重试。", "warning")
        return redirect(url_for("student.ticket_export_txt", record_id=rec.id))
    import io
    return send_file(io.BytesIO(data),
                     mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                     as_attachment=True, download_name="报修单_%s.docx" % no)


# ---------------------------------------------------------------------------
# 记录详情 / 附件上传
# ---------------------------------------------------------------------------
@student_bp.route("/record/<int:record_id>")
@login_required
@role_required(C.ROLE_STUDENT)
def record_detail(record_id):
    """记录详情：基本信息、检测、诊断、自查、复测、报修单、模拟反馈、状态历史。"""
    rec = _my_record_or_404(record_id)
    checks = (db.session.query(NetworkCheck).filter_by(fault_record_id=rec.id)
              .order_by(NetworkCheck.check_time).all())
    hits = (db.session.query(DiagnosisResult).filter_by(fault_record_id=rec.id)
            .order_by(DiagnosisResult.rank_no).all())
    logs = (db.session.query(SelfCheckLog).filter_by(fault_record_id=rec.id)
            .order_by(SelfCheckLog.created_at).all())
    ticket = Ticket.query.filter_by(fault_record_id=rec.id).first()
    processes = ticket.processes if ticket else []
    cmp_result, cmp_detail = retest_service.compare_from_db(db.session, rec.id)
    attachments = db.session.query(Attachment).filter_by(fault_record_id=rec.id).all()
    return render_template("student/record_detail.html", record=rec, checks=checks, hits=hits,
                           logs=logs, ticket=ticket, processes=processes,
                           compare_result=cmp_result, compare_detail=cmp_detail,
                           access_changed=retest_service.access_changed_from_db(db.session, rec.id),
                           attachments=attachments)


@student_bp.route("/record/<int:record_id>/upload", methods=["POST"])
@login_required
@role_required(C.ROLE_STUDENT)
def upload(record_id):
    """上传故障截图：仅 png/jpg/jpeg，限数量与大小，文件名安全化并随机化。"""
    rec = _my_record_or_404(record_id)
    files = request.files.getlist("screenshot")
    existing = db.session.query(Attachment).filter_by(fault_record_id=rec.id).count()
    saved = 0
    for f in files:
        if not f or not f.filename:
            continue
        if existing + saved >= C.MAX_ATTACHMENTS:
            flash("每条记录最多上传 %d 张截图。" % C.MAX_ATTACHMENTS, "warning")
            break
        ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
        if ext not in C.ALLOWED_EXTENSIONS:
            flash("仅支持 png / jpg / jpeg 图片：%s 已跳过。" % f.filename, "warning")
            continue
        safe = secure_filename(f.filename) or ("shot.%s" % ext)
        stored = "%s_%s_%s" % (rec.record_no, uuid.uuid4().hex[:8], safe)
        path = os.path.join(current_app.config["UPLOAD_FOLDER"], stored)
        try:
            f.save(path)
            size = os.path.getsize(path)
        except OSError:
            flash("文件保存失败：%s" % f.filename, "danger")
            continue
        db.session.add(Attachment(fault_record_id=rec.id, file_name=safe,
                                  file_path="static/uploads/" + stored,
                                  file_type=ext, file_size=size, uploaded_by=current_user.id))
        saved += 1
    if saved:
        db.session.commit()
        rec.attachment_path_list = [a.file_path for a in
                                    db.session.query(Attachment).filter_by(
                                        fault_record_id=rec.id).all()]
        db.session.commit()
        flash("已上传 %d 张截图。" % saved, "success")
    return redirect(url_for("student.record_detail", record_id=rec.id))
