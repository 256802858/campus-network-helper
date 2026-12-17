# -*- coding: utf-8 -*-
"""
seed_data.py —— 演示数据初始化（幂等，可重复执行）
=====================================================================
创建内容：
  1. 管理员 admin / admin123
  2. 学生 student01~03 / student123
  3. 加载模拟场景库 S1~S7、诊断知识库、排查步骤
  4. 示例排查记录：
     - 1 条真实模式正常样例（网好时链路亮绿）
     - 若干模拟模式故障样例（覆盖 S2~S7）
     - 1 条标记「自助解决」
     - 1 条已生成报修单并转入模拟工单（含状态流转与处理意见）
  5. 控制台打印测试账号与演示提示

用法：
  python seed_data.py              # 单独运行
  flask --app app seed             # 通过 CLI
  python app.py                    # 首次运行自动调用 ensure_seed()

重要：真实模式正常样例是「预置的正常检测结果」，用于演示网好时链路亮绿，
并不是现场真实跑出来的（那会在启动时拖慢且依赖网络）。真实检测请到检测页
点「真实检测」按钮，由 services/detector.py 现场调用本机命令。
"""

import json
import os
import sys
from datetime import datetime, timedelta

from config import Config as C
from extensions import db

# 允许 `python seed_data.py` 直接运行（补上项目根到 sys.path）
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))


def _print(msg, verbose=True):
    if verbose:
        print(msg)


def ensure_seed(app=None, verbose=False):
    """首次运行自动调用：只在 users 表为空时灌库，保证「双击即用」且不重复。

    注意：app.py 在模块级执行 `app = create_app()` 时会调用本函数，
    此时 `from app import app` 还拿不到模块级变量（正在构造中），
    因此优先复用调用方已存在的 app_context，绝不反向导入模块级 app。"""
    from flask import has_app_context

    def _run():
        db.create_all()
        from models.user import User
        try:
            if db.session.query(User).count() > 0:
                return False
        except Exception:  # noqa: BLE001  表还没建好时直接灌
            pass
        seed_all(verbose=verbose)
        return True

    if has_app_context():
        return _run()
    if app is None:
        from app import app as default_app
        app = default_app
    with app.app_context():
        return _run()


def seed_all(verbose=True):
    """完整灌库（幂等：已存在的账号/场景/步骤只更新不重复插入）。"""
    from models.user import User
    from models.fault_record import FaultRecord
    from models.ticket import Ticket
    from services import detector, scenario_loader, remediation_service, diagnosis_engine
    from services.statistics_service import refresh_overdue_flags

    now = datetime.now()

    # ---------------- 1. 账号 ----------------
    admin = User.query.filter_by(username="admin").first()
    if admin is None:
        admin = User(username="admin", real_name="模拟管理员", student_id=None,
                     phone="", role=C.ROLE_ADMIN)
        admin.set_password("admin123")
        db.session.add(admin)
    students = []
    stu_specs = [
        ("student01", "李同学", "2023001001", "13800000001", "3号楼", "512"),
        ("student02", "王同学", "2023001002", "13800000002", "3号楼", "513"),
        ("student03", "赵同学", "2023001003", "13800000003", "5号楼", "201"),
    ]
    for uname, rname, sid, phone, bld, room in stu_specs:
        u = User.query.filter_by(username=uname).first()
        if u is None:
            u = User(username=uname, real_name=rname, student_id=sid, phone=phone,
                     role=C.ROLE_STUDENT, default_building=bld, default_room=room)
            u.set_password("student123")
            db.session.add(u)
        students.append(u)

    # 演示账号（D1/D2）：role 仍是 student，靠 config.DEMO_USERNAMES 识别。
    # 所有演示数据（示例记录 / 模拟场景 / 工单）都归到这个账号名下，
    # 保证普通学生 student01~03 登录后是完全空白的正常状态。
    demo = User.query.filter_by(username="demo").first()
    if demo is None:
        demo = User(username="demo", real_name="演示同学", student_id="DEMO0001",
                    phone="", role=C.ROLE_STUDENT, default_building="3号楼",
                    default_room="512")
        demo.set_password(C.DEMO_PASSWORD)
        db.session.add(demo)
    db.session.commit()
    _print("[1/5] 账号：admin + student01~03 + demo（演示数据专属）就绪", verbose)

    # ---------------- 2. 场景库 / 知识库 / 排查步骤 ----------------
    n_sc = scenario_loader.sync_scenarios(db.session)
    n_st = remediation_service.sync_steps(db.session)
    _print("[2/5] 场景库 %d 个、排查步骤 %d 条、诊断规则来自 data/diagnosis_rules.json" %
           (n_sc, n_st), verbose)

    # ---------------- 3. 示例排查记录 ----------------
    # 若已有示例记录则跳过，保证幂等
    existing = FaultRecord.query.filter(FaultRecord.record_no.like("RC%DEMO%")).count()
    if existing > 0:
        _print("[3/5] 示例记录已存在，跳过（幂等）", verbose)
        _print_demo_footer(verbose)
        return

    # D2：所有演示记录统一归到 demo 账号名下（s1/s2/s3 均为 demo）
    s1 = s2 = s3 = demo

    def make_record(user, idx, occur, building, room, ntype, phenomena,
                    description, scope, status, mode, scenario_code, cause_hint,
                    self_resolved=False, env_multi=False, created_days_ago=0):
        rec = FaultRecord(
            user_id=user.id, record_no="RC%sDEMO%02d" % (now.strftime("%Y%m%d"), idx),
            occur_time=occur, campus="磬苑校区", building=building, floor="5" if room.startswith("5") else "2",
            room=room, location_note="靠窗床位", network_type=ntype,
            fault_description=description, impact_scope=scope, status=status,
            created_at=now - timedelta(days=created_days_ago))
        rec.phenomenon_list = phenomena
        rec.tried_action_list = ["重启电脑", "重新连接Wi-Fi"]
        for k in ("env_proxy", "env_vpn", "env_authed", "env_manual_dns",
                  "env_hotspot_ok", "env_other_device_ok", "env_single_site_abnormal"):
            setattr(rec, k, "no")
        rec.env_authed = "yes"
        if env_multi:
            rec.env_other_device_ok = "no"
        rec.self_resolved = self_resolved
        rec.resolved_at = (now - timedelta(days=created_days_ago)) if self_resolved else None
        db.session.add(rec)
        db.session.flush()

        # 检测结果：真实模式样例用 S1 的正常数据构造（预置），模拟模式取对应场景
        payload, name = scenario_loader.get_scenario_payload(scenario_code)
        if payload is None:
            payload, name = scenario_loader.get_scenario_payload("S1")
        result = detector.run_detection(
            mode=mode,
            scenario_payload=payload,
            scenario_code=("" if mode == "real" else scenario_code),
            scenario_name=("" if mode == "real" else name))
        # 真实模式样例：ipconfig/ping 原始输出标注为「预置演示数据」
        if mode == "real":
            result["local_ip"]["raw_output"] = "（预置演示数据：模拟一次网好时的真实检测结果；现场真实检测请在检测页点击「真实检测」）"
        rec.last_result = result

        # 写 network_checks
        from models.network_check import NetworkCheck
        for it in result["items"]:
            db.session.add(NetworkCheck(
                fault_record_id=rec.id, mode=mode, phase="initial",
                check_type=it["check_type"], target=it.get("target", ""),
                success=it["success"], sent_count=it.get("sent_count", 0),
                received_count=it.get("received_count", 0), loss_rate=it.get("loss_rate", 0.0),
                avg_latency_ms=it.get("avg_latency_ms"), max_latency_ms=it.get("max_latency_ms"),
                min_latency_ms=it.get("min_latency_ms"), resolved_ip=it.get("resolved_ip", ""),
                raw_output=it.get("raw_output", ""), abnormal_flag=it.get("abnormal_flag", False),
                suggestion=it.get("suggestion", ""), check_time=now - timedelta(days=created_days_ago)))
        hits, summary = diagnosis_engine.diagnose(result, record=rec)
        diagnosis_engine.persist_diagnosis(db.session, rec.id, hits, summary)
        return rec

    # 3-1 真实模式正常样例（网好时链路亮绿）
    r_real = make_record(s1, 1, now - timedelta(hours=2), "3号楼", "512", "校园Wi-Fi",
                         ["网页打开缓慢"], "网页偶尔打开偏慢，其余功能正常，用于演示网好时的绿色链路。",
                         "仅本机", C.RECORD_CHECKING, "real", "S1", "ALL_NORMAL",
                         created_days_ago=2)

    # 3-2 模拟模式故障样例，覆盖 S2~S7
    sim_specs = [
        (2, "S2", ["本机无法获取IP"], "本机提示无有效 IP 地址，169.254 自动地址，完全无法上网。", "仅本机", s1, 3),
        (3, "S3", ["全部网站无法访问"], "同宿舍两台电脑都 ping 不通网关，疑似房间接入异常。", "同宿舍多台", s2, 4),
        (4, "S4", ["Wi-Fi已连接但无法上网"], "网关可达但外网全部不通，校园网认证页面也打不开。", "同楼层多台", s3, 5),
        (5, "S5", ["DNS解析异常", "全部网站无法访问"], "能 ping 通公网 IP，但所有域名都解析失败。", "仅本机", s1, 6),
        (6, "S6", ["视频卡顿", "游戏延迟高"], "看视频频繁缓冲、游戏延迟很高，丢包明显。", "仅本机", s2, 1),
        (7, "S7", ["部分网站无法访问"], "DNS 正常但网页访问超时，换浏览器也一样。", "仅本机", s3, 1),
    ]
    sim_records = []
    for idx, code, phen, desc, scope, user, days in sim_specs:
        rec = make_record(user, idx, now - timedelta(hours=3 + idx), "3号楼", "512",
                          "校园Wi-Fi", phen, desc, scope, C.RECORD_CHECKING,
                          "simulated", code, code, env_multi=(scope != "仅本机"),
                          created_days_ago=days)
        sim_records.append(rec)

    # 3-3 一条「自助解决」：补一次复测（用 S1 正常数据），对比应得 recover
    r_solved = make_record(s2, 8, now - timedelta(days=3), "3号楼", "513", "校园Wi-Fi",
                           ["网络频繁断开"], "Wi-Fi 频繁掉线，重新连接并关闭代理后已恢复。",
                           "仅本机", C.RECORD_SELF_RESOLVED, "simulated", "S3",
                           "GATEWAY_UNREACHABLE", self_resolved=True, created_days_ago=3)
    # 追加复测项（正常数据）
    payload, name = scenario_loader.get_scenario_payload("S1")
    retest = detector.run_detection(mode="simulated", scenario_payload=payload,
                                    scenario_code="S1", scenario_name=name)
    from models.network_check import NetworkCheck
    for it in retest["items"]:
        db.session.add(NetworkCheck(
            fault_record_id=r_solved.id, mode="simulated", phase="retest",
            check_type=it["check_type"], target=it.get("target", ""),
            success=it["success"], sent_count=it.get("sent_count", 0),
            received_count=it.get("received_count", 0), loss_rate=it.get("loss_rate", 0.0),
            avg_latency_ms=it.get("avg_latency_ms"), abnormal_flag=it.get("abnormal_flag", False),
            compare_result="recover"))
    r_solved.need_ticket = False
    db.session.commit()
    _print("[3/5] 示例记录：1 条真实正常 + 6 条模拟故障(S2~S7) + 1 条自助解决", verbose)

    # ---------------- 4. 报修单 + 模拟工单 + 状态流转 ----------------
    from models.ticket_process import TicketProcess
    from services.ticket_generator import build_ticket_text, generate_ticket_no

    src = sim_records[1]  # S3 网关不可达那条
    tno = generate_ticket_no(db.session)
    hits = []
    from models.diagnosis import DiagnosisResult
    for d in (db.session.query(DiagnosisResult).filter_by(fault_record_id=src.id)
              .order_by(DiagnosisResult.rank_no).all()):
        hits.append({"cause_code": d.cause_code, "cause_name": d.cause_name,
                     "confidence": d.confidence, "evidence": d.evidence,
                     "suggestion": d.suggestion, "rank_no": d.rank_no})
    from services.retest_service import compare_from_db
    cmp_result, _ = compare_from_db(db.session, src.id)
    text = build_ticket_text(src, src.user, src.last_result, diagnosis_hits=hits,
                             self_check_rows=[("重新连接Wi-Fi", "无变化", ""),
                                              ("向同房间同学确认是否同样异常", "不确定", "两台都异常")],
                             compare_result=cmp_result, now=now - timedelta(hours=30),
                             ticket_no=tno)
    ticket = Ticket(ticket_no=tno, fault_record_id=src.id, user_id=src.user.id,
                    title="3号楼 512 校园Wi-Fi 本机到接入网络异常",
                    content=text, status=C.TICKET_PROCESSING, priority="high",
                    submitted_at=now - timedelta(hours=30),
                    accepted_at=now - timedelta(hours=28),
                    processing_at=now - timedelta(hours=27),
                    created_at=now - timedelta(hours=30))
    db.session.add(ticket)
    db.session.flush()
    src.status = C.RECORD_TICKET_GENERATED
    src.need_ticket = True

    flows = [
        ("create", "", C.TICKET_PENDING, "学生生成标准化报修单（模拟管理端接收）", now - timedelta(hours=30)),
        ("change_status", C.TICKET_PENDING, C.TICKET_ACCEPTED,
         "已受理，初步判断为房间接入侧问题，安排核查。", now - timedelta(hours=28)),
        ("change_status", C.TICKET_ACCEPTED, C.TICKET_PROCESSING,
         "已联系楼栋管理人员核查端口，请同学暂时使用手机热点。", now - timedelta(hours=27)),
    ]
    for action, frm, to, comment, ts in flows:
        db.session.add(TicketProcess(ticket_id=ticket.id, operator_id=admin.id,
                                     action=action, from_status=frm, to_status=to,
                                     comment=comment, created_at=ts))
    db.session.commit()
    refresh_overdue_flags(db.session)
    _print("[4/5] 报修单 %s 已转入模拟工单，含 3 条状态流转/处理意见" % tno, verbose)

    # ---------------- 5. 控制台账号与演示提示 ----------------
    _print_demo_footer(verbose)


def _print_demo_footer(verbose=True):
    _print("", verbose)
    _print("=" * 68, verbose)
    _print("  账号说明（演示功能已与普通学生隔离）", verbose)
    _print("    管理员（模拟管理端）: admin    / admin123", verbose)
    _print("    演示账号（可用模拟检测 S1~S7）: demo / demo123", verbose)
    _print("    普通学生（仅真实检测，登录后为空白）: student01~03 / student123", verbose)
    _print("  建议演示顺序（请用 demo 账号登录）", verbose)
    _print("    1) demo 登录 → 新建排查记录 → 检测页选模拟场景 S3 网关不可达", verbose)
    _print("       → 观察三段链路 + 结论横幅 + 初步诊断", verbose)
    _print("    2) 按序自查：每点一步『执行并检测是否恢复』会自动复检并对比初测", verbose)
    _print("       （演示时把复测场景切到 S1，即可看到『已恢复』）", verbose)
    _print("    3) 恢复 → 标记自助解决；或生成七段式报修单 → 预览 / 复制 / 导出 TXT / 保存", verbose)
    _print("    4) 退出后用 admin 登录 → 工单列表筛选 → 详情改状态（必填处理意见）", verbose)
    _print("  接入方式：检测页可声明 WLAN / 以太网 / 手机热点；声明手机热点时", verbose)
    _print("       结论会注明『结果仅反映热点链路，不代表校园网已恢复』。", verbose)
    _print("  边界：不接真实设备、不扫描、不自动改网络配置、不做真实投递；断网可用。", verbose)
    _print("=" * 68, verbose)


if __name__ == "__main__":
    from app import app as flask_app
    with flask_app.app_context():
        db.create_all()
        seed_all(verbose=True)
