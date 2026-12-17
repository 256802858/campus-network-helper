# -*- coding: utf-8 -*-
"""
tests/test_flow.py —— 端到端主流程测试
=====================================================================
覆盖：注册/登录/角色分流、未登录拦截、越权 403、学生只能看本人记录、
结构化采集校验、检测→诊断→自查（自动复检）→报修单→模拟管理端状态流转闭环，
以及演示账号隔离、人工判断步骤不触发复检、内部页面包屑。
"""

import unittest
from datetime import datetime, timedelta

from config import Config as C
from extensions import db
from models.diagnosis import DiagnosisResult
from models.fault_record import FaultRecord
from models.network_check import NetworkCheck
from models.self_check import SelfCheckLog
from models.ticket import Ticket
from models.ticket_process import TicketProcess
from models.user import User
from services import remediation_service
from services.retest_service import compare_from_db
from tests.conftest import BaseTestCase


class TestAuthAndPermission(BaseTestCase):

    def test_unauthenticated_pages_redirect(self):
        """未登录访问内部页一律跳登录页。"""
        for path in ("/", "/student/", "/student/records", "/admin/", "/admin/tickets",
                     "/profile", "/password"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertIn(resp.status_code, (302, 401))
                if resp.status_code == 302:
                    self.assertIn("/login", resp.location)

    def test_register_and_login(self):
        self.make_user("stu1")
        resp = self.login("stu1")
        self.assertEqual(resp.status_code, 302)
        home = self.client.get("/student/")
        self.assertEqual(home.status_code, 200)

    def test_login_failure_is_uniform(self):
        self.make_user("stu1")
        r1 = self.client.post("/login", data={"username": "stu1", "password": "wrong"})
        r2 = self.client.post("/login", data={"username": "nobody", "password": "wrong"})
        self.assertIn("用户名或密码错误", r1.get_data(as_text=True))
        self.assertIn("用户名或密码错误", r2.get_data(as_text=True))

    def test_student_cannot_access_admin(self):
        self.make_user("stu1")
        self.login("stu1")
        self.assertEqual(self.client.get("/admin/").status_code, 403)
        self.assertEqual(self.client.get("/admin/tickets").status_code, 403)

    def test_admin_cannot_access_student(self):
        self.make_user("adm1", role=C.ROLE_ADMIN)
        self.login("adm1")
        self.assertEqual(self.client.get("/student/").status_code, 403)

    def test_password_is_hashed(self):
        u = self.make_user("stu1")
        self.assertNotEqual(u.password_hash, "test123")
        self.assertTrue(u.check_password("test123"))
        self.assertFalse(u.check_password("wrong"))


class TestMainFlow(BaseTestCase):
    """走完整主线（模拟检测，避免依赖现场网络）。"""

    def _csrf(self, path):
        """GET 页面拿到 CSRF 令牌，供后续 POST 使用。"""
        self.client.get(path)
        with self.client.session_transaction() as sess:
            return sess.get("_csrf_token", "")

    def _new_record(self, username="stu1", demo=False):
        if demo:
            user = self.make_demo_user()
            username = user.username
            password = C.DEMO_PASSWORD
        else:
            self.make_user(username)
            password = "test123"
        self.login(username, password)
        token = self._csrf("/student/record/new")
        occur = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
        resp = self.client.post("/student/record/new", data={
            "csrf_token": token, "occur_time": occur, "campus": "磬苑校区",
            "building": "3号楼", "floor": "5", "room": "512", "location_note": "",
            "network_type": "校园Wi-Fi", "phenomenon": ["全部网站无法访问"],
            "fault_description": "网页完全打不开，同宿舍两台电脑都一样，已重启过一次电脑。",
            "impact_scope": "同宿舍多台", "tried_action": ["重启电脑"],
            "env_proxy": "no", "env_vpn": "no", "env_authed": "yes",
            "env_manual_dns": "no", "env_hotspot_ok": "yes",
            "env_other_device_ok": "no", "env_single_site_abnormal": "no",
        })
        self.assertEqual(resp.status_code, 302)
        # 按当前登录用户名查记录，不再硬编码 user_id=1（避免主键漂移导致误判）
        owner = User.query.filter_by(username=username).one()
        rec = FaultRecord.query.filter_by(user_id=owner.id).first()
        self.assertIsNotNone(rec)
        return rec

    def test_form_validation_rejects_short_description(self):
        self.make_user("stu1")
        self.login("stu1")
        token = self._csrf("/student/record/new")
        resp = self.client.post("/student/record/new", data={
            "csrf_token": token, "occur_time": datetime.now().strftime("%Y-%m-%dT%H:%M"),
            "building": "3号楼", "room": "512", "network_type": "校园Wi-Fi",
            "phenomenon": ["全部网站无法访问"], "fault_description": "网坏了",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertIn("至少 10 个字", resp.get_data(as_text=True))
        self.assertEqual(FaultRecord.query.count(), 0)

    def test_full_flow_to_ticket_and_admin_transition(self):
        rec = self._new_record(demo=True)
        rid = rec.id
        detect_url = "/student/record/%d/detect" % rid

        # 1) 演示账号模拟检测 S3（声明以太网接入方式）
        token = self._csrf(detect_url)
        resp = self.client.post(detect_url, data={
            "csrf_token": token, "mode": "simulated", "scenario_code": "S3",
            "access_type": "ethernet"})
        self.assertEqual(resp.status_code, 302)
        db.session.refresh(rec)
        self.assertEqual(rec.status, C.RECORD_CHECKING)
        self.assertEqual(rec.main_cause_code, "GATEWAY_UNREACHABLE")
        self.assertGreater(len(rec.network_checks), 0)

        # 2) 检测页显示三段链路、结论横幅、模拟角标、按序排查、报修单入口
        page = self.client.get(detect_url).get_data(as_text=True)
        for kw in ("终端（本机）", "网关 / 接入", "Internet", "演示 / 模拟数据",
                   "按序排查", "生成标准化报修单"):
            self.assertIn(kw, page)

        # 3) 执行一步自查 + 自动复检（demo 按 retest_scenario 跑模拟场景 S1）
        #    路由 /student/record/<id>/retest 已删除，复检由 self_check 内部完成。
        hits = DiagnosisResult.query.filter_by(fault_record_id=rid).all()
        steps = remediation_service.steps_as_dicts(
            remediation_service.recommend_steps([h.cause_code for h in hits]))
        self.assertTrue(steps)
        step = next(s for s in steps if s["step_code"] not in C.MANUAL_JUDGE_STEPS)
        token = self._csrf(detect_url)
        resp = self.client.post("/student/record/%d/self-check" % rid, data={
            "csrf_token": token, "step_id": step["id"], "status": "done",
            "retest_scenario": "S1", "result": "unchanged", "user_note": "重新连过一次"})
        self.assertEqual(resp.status_code, 302)
        self.assertGreater(
            NetworkCheck.query.filter_by(fault_record_id=rid, phase="retest").count(), 0,
            "执行一步自查后应自动产生 phase=retest 的复检记录")
        cmp_result, _ = compare_from_db(db.session, rid)
        self.assertIn(cmp_result, ("recover", "improve"))
        page = self.client.get(detect_url).get_data(as_text=True)
        self.assertIn("复检对比", page, "GET 检测页应展示复检对比 / 对比徽章")

        # 4) 报修单预览七段齐全
        preview = self.client.get("/student/record/%d/ticket" % rid).get_data(as_text=True)
        for seg in ("一、报修人信息", "二、故障基本信息", "三、网络检测结果",
                    "四、系统初步诊断", "五、已执行自查与结果", "六、复测结果",
                    "七、建议排查方向"):
            self.assertIn(seg, preview)
        self.assertIn("五、已执行自查与结果", preview)
        self.assertIn("六、复测结果", preview)

        # 5) 保存报修单
        token = self._csrf("/student/record/%d/ticket" % rid)
        resp = self.client.post("/student/record/%d/ticket/save" % rid,
                                data={"csrf_token": token})
        self.assertEqual(resp.status_code, 302)
        ticket = Ticket.query.filter_by(fault_record_id=rid).first()
        self.assertIsNotNone(ticket)
        self.assertEqual(ticket.status, C.TICKET_PENDING)
        self.assertIn("五、已执行自查与结果", ticket.content)
        db.session.refresh(rec)
        self.assertEqual(rec.status, C.RECORD_TICKET_GENERATED)

        # 6) TXT 导出
        txt = self.client.get("/student/record/%d/ticket/export/txt" % rid)
        self.assertEqual(txt.status_code, 200)

        # 7) 切管理员，做非法跳跃拦截 + 合法状态流转
        self.client.get("/logout")
        self.make_user("adm1", role=C.ROLE_ADMIN)
        self.login("adm1")
        detail = "/admin/ticket/%d" % ticket.id
        token = self._csrf(detail)
        resp = self.client.post(detail + "/status", data={
            "csrf_token": token, "new_status": C.TICKET_FINISHED,
            "comment": "测试非法跳跃"})
        self.assertEqual(resp.status_code, 302)
        db.session.refresh(ticket)
        self.assertEqual(ticket.status, C.TICKET_PENDING, "非法跳跃必须被拒绝")

        token = self._csrf(detail)
        resp = self.client.post(detail + "/status", data={
            "csrf_token": token, "new_status": C.TICKET_ACCEPTED,
            "comment": "已受理，安排核查房间接入端口。"})
        self.assertEqual(resp.status_code, 302)
        db.session.refresh(ticket)
        self.assertEqual(ticket.status, C.TICKET_ACCEPTED)
        self.assertEqual(TicketProcess.query.filter_by(ticket_id=ticket.id).count(), 2)

    def test_resolve_marks_self_resolved_for_demo(self):
        """resolve 演示独占用例：最近一次结论 blocked_at=none 时允许标记自助解决。

        与主流程分开，避免主流程已生成报修单后状态互相干扰。
        """
        rec = self._new_record(demo=True)
        rid = rec.id
        detect_url = "/student/record/%d/detect" % rid

        # 模拟 S1（全正常）：无复测记录、无接入方式变化，但结论 blocked_at == "none"
        token = self._csrf(detect_url)
        resp = self.client.post(detect_url, data={
            "csrf_token": token, "mode": "simulated", "scenario_code": "S1"})
        self.assertEqual(resp.status_code, 302)
        db.session.refresh(rec)
        self.assertEqual(rec.last_result.get("conclusion", {}).get("blocked_at"), "none")

        token = self._csrf(detect_url)
        resp = self.client.post("/student/record/%d/resolve" % rid,
                                data={"csrf_token": token})
        self.assertEqual(resp.status_code, 302)
        db.session.refresh(rec)
        self.assertEqual(rec.status, C.RECORD_SELF_RESOLVED)

    def test_normal_student_cannot_use_simulation(self):
        """普通学生看不到模拟入口，构造的模拟 POST 也一律 403。"""
        rec = self._new_record("stu1")
        rid = rec.id
        detect_url = "/student/record/%d/detect" % rid

        page = self.client.get(detect_url).get_data(as_text=True)
        self.assertNotIn("模拟检测", page)
        self.assertNotIn("模拟场景", page)

        token = self._csrf(detect_url)
        resp = self.client.post(detect_url, data={
            "csrf_token": token, "mode": "simulated", "scenario_code": "S3"})
        self.assertEqual(resp.status_code, 403)

    def test_demo_account_can_use_simulation(self):
        """演示账号可用模拟检测，S3 命中 GATEWAY_UNREACHABLE。"""
        rec = self._new_record(demo=True)
        rid = rec.id
        detect_url = "/student/record/%d/detect" % rid
        token = self._csrf(detect_url)
        resp = self.client.post(detect_url, data={
            "csrf_token": token, "mode": "simulated", "scenario_code": "S3"})
        self.assertEqual(resp.status_code, 302)
        db.session.refresh(rec)
        self.assertEqual(rec.main_cause_code, "GATEWAY_UNREACHABLE")

    def test_breadcrumb_present_on_student_pages(self):
        """所有学生内部页都带 <nav class="cn-crumb"> 面包屑。"""
        rec = self._new_record(demo=True)
        rid = rec.id
        detect_url = "/student/record/%d/detect" % rid
        token = self._csrf(detect_url)
        self.client.post(detect_url, data={
            "csrf_token": token, "mode": "simulated", "scenario_code": "S3"})
        paths = ("/student/", "/student/records", "/student/record/new",
                 detect_url, "/student/record/%d" % rid,
                 "/student/record/%d/ticket" % rid)
        for path in paths:
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200)
                self.assertIn("cn-crumb", resp.get_data(as_text=True))

    def test_manual_judge_step_no_auto_retest(self):
        """人工判断步骤（STEP-ALL-02）只写日志，不产生 phase=retest 的检测。"""
        rec = self._new_record(demo=True)
        rid = rec.id
        detect_url = "/student/record/%d/detect" % rid

        # S4 主因 GATEWAY_OK_PUBLIC_FAIL 才会推荐 STEP-ALL-02
        token = self._csrf(detect_url)
        resp = self.client.post(detect_url, data={
            "csrf_token": token, "mode": "simulated", "scenario_code": "S4"})
        self.assertEqual(resp.status_code, 302)
        db.session.refresh(rec)
        self.assertEqual(rec.main_cause_code, "GATEWAY_OK_PUBLIC_FAIL")

        hits = DiagnosisResult.query.filter_by(fault_record_id=rid).all()
        steps = remediation_service.steps_as_dicts(
            remediation_service.recommend_steps([h.cause_code for h in hits]))
        manual = [s for s in steps if s["step_code"] == "STEP-ALL-02"]
        self.assertTrue(manual, "S4 应推荐人工判断步骤 STEP-ALL-02")
        self.assertTrue(manual[0]["is_manual_judge"])
        step_id = manual[0]["id"]

        token = self._csrf(detect_url)
        resp = self.client.post("/student/record/%d/self-check" % rid, data={
            "csrf_token": token, "step_id": step_id, "status": "done",
            "retest_scenario": "S1"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            NetworkCheck.query.filter_by(fault_record_id=rid, phase="retest").count(), 0,
            "人工判断步骤不得触发自动复检")
        log = SelfCheckLog.query.filter_by(fault_record_id=rid, step_id=step_id).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.result, "unknown")

    def test_student_cannot_see_others_record(self):
        rec = self._new_record("stu1")
        # 换另一个学生登录，访问第一条记录详情应 404
        self.client.get("/logout")
        self.make_user("stu2")
        self.login("stu2")
        self.assertEqual(self.client.get("/student/record/%d" % rec.id).status_code, 404)

    def test_csrf_required_on_post(self):
        self.make_user("stu1")
        self.login("stu1")
        # 专门开启 CSRF 验证防护逻辑（TestConfig 默认关闭以简化表单测试）
        self.app.config["CSRF_ENABLED"] = True
        try:
            resp = self.client.post("/student/record/new", data={"building": "3号楼"})
            self.assertEqual(resp.status_code, 400, "缺 CSRF 令牌必须被拒绝")
        finally:
            self.app.config["CSRF_ENABLED"] = False


if __name__ == "__main__":
    unittest.main()
