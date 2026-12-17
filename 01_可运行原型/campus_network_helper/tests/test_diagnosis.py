# -*- coding: utf-8 -*-
"""
tests/test_diagnosis.py —— 诊断引擎与报修单生成测试（用 S1~S7 场景库做 fixture）
=====================================================================
覆盖：7 个场景全部命中预期主因、置信度排序、措辞克制、
排查步骤按风险等级排序、报修单七段齐全且含自查与复测，
以及 D4「公网可达但网关探测失败」不得误判为网关故障。
"""

import unittest

from services import detector, diagnosis_engine, remediation_service, scenario_loader
from services.ticket_generator import build_ticket_text, export_txt_bytes
from tests.conftest import BaseTestCase


EXPECTED = {
    "S1": "ALL_NORMAL", "S2": "NO_VALID_IP", "S3": "GATEWAY_UNREACHABLE",
    "S4": "GATEWAY_OK_PUBLIC_FAIL", "S5": "PUBLIC_OK_DNS_FAIL",
    "S6": "HIGH_LOSS_LATENCY", "S7": "DNS_OK_HTTP_TIMEOUT",
}


class FakeRecord:
    """报修单测试用的轻量假记录（避免依赖数据库）。"""
    record_no = "RC20261201001"
    occur_time = None
    location_text = "3号楼 5层 512"
    campus = "磬苑校区"
    network_type = "校园Wi-Fi"
    fault_description = "网页完全打不开，同宿舍两台电脑都一样，已重启过一次。"
    impact_scope = "同宿舍多台"
    env_proxy = "no"
    env_vpn = "no"
    env_authed = "yes"
    env_manual_dns = "no"
    env_hotspot_ok = "yes"
    env_other_device_ok = "no"
    env_single_site_abnormal = "no"

    @property
    def phenomenon_list(self):
        return ["全部网站无法访问"]

    @property
    def tried_action_list(self):
        return ["重启电脑"]


class FakeUser:
    real_name = "张三"
    username = "student01"
    student_id = "2023001001"
    phone = "13800000001"
    default_building = "3号楼"
    default_room = "512"


class TestDiagnosisEngine(BaseTestCase):

    def test_all_scenarios_hit_expected_cause(self):
        """7 个场景逐个断言主因，这是演示命脉的回归测试。"""
        for code, expected in EXPECTED.items():
            payload, name = scenario_loader.get_scenario_payload(code)
            self.assertIsNotNone(payload, "场景 %s 缺失" % code)
            r = detector.run_detection(mode="simulated", scenario_payload=payload,
                                       scenario_code=code, scenario_name=name)
            hits, _ = diagnosis_engine.diagnose(r, record=None)
            with self.subTest(scenario=code):
                self.assertTrue(hits, "场景 %s 未命中任何规则" % code)
                self.assertEqual(hits[0]["cause_code"], expected)

    def test_steps_recommended_for_each_cause(self):
        """每个主因都能取到排查步骤，且按 L0→L3 排序。"""
        order = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}
        for code in EXPECTED:
            payload, name = scenario_loader.get_scenario_payload(code)
            r = detector.run_detection(mode="simulated", scenario_payload=payload,
                                       scenario_code=code, scenario_name=name)
            hits, _ = diagnosis_engine.diagnose(r, record=None)
            steps = remediation_service.steps_as_dicts(
                remediation_service.recommend_steps([h["cause_code"] for h in hits]))
            with self.subTest(scenario=code):
                self.assertTrue(len(steps) > 0)
                ranks = [order.get(s["risk_level"], 9) for s in steps]
                self.assertEqual(ranks, sorted(ranks))
                # L2/L3 步骤必须标记为高风险（系统不代执行）
                for s in steps:
                    if s["risk_level"] in ("L2", "L3"):
                        self.assertTrue(s.get("is_high_risk", True))

    def test_wording_is_cautious(self):
        """诊断措辞克制，不出现『一定 / 准确定位 / 已解决』等承诺性表述。"""
        rules = diagnosis_engine.load_rules()
        banned = ["一定", "准确定位", "必定", "已解决"]
        for rule in rules.get("rules", []):
            text = rule.get("cause", "") + rule.get("suggestion", "")
            for b in banned:
                self.assertNotIn(b, text, "规则 %s 措辞越界" % rule.get("code"))

    def test_all_normal_is_green(self):
        payload, name = scenario_loader.get_scenario_payload("S1")
        r = detector.run_detection(mode="simulated", scenario_payload=payload,
                                   scenario_code="S1", scenario_name=name)
        self.assertFalse(r["conclusion"]["abnormal"])
        for seg in ("terminal", "gateway", "internet"):
            self.assertEqual(r["links"][seg]["status"], "ok")

    def test_fault_chain_is_red_and_points_to_segment(self):
        """断网时链路变红并指出卡在哪一段。"""
        cases = {"S2": "terminal", "S3": "gateway", "S4": "internet"}
        for code, blocked in cases.items():
            payload, name = scenario_loader.get_scenario_payload(code)
            r = detector.run_detection(mode="simulated", scenario_payload=payload,
                                       scenario_code=code, scenario_name=name)
            with self.subTest(scenario=code):
                self.assertTrue(r["conclusion"]["abnormal"])
                self.assertEqual(r["conclusion"]["blocked_at"], blocked)


class TestTicketGenerator(BaseTestCase):

    def test_seven_sections_present(self):
        payload, name = scenario_loader.get_scenario_payload("S3")
        r = detector.run_detection(mode="simulated", scenario_payload=payload,
                                   scenario_code="S3", scenario_name=name)
        hits, _ = diagnosis_engine.diagnose(r, record=FakeRecord())
        text = build_ticket_text(FakeRecord(), FakeUser(), r, diagnosis_hits=hits,
                                 self_check_rows=[("重新连接Wi-Fi", "无变化", "")],
                                 compare_result="unchanged", ticket_no="RO20261201001")
        for seg in ["一、报修人信息", "二、故障基本信息", "三、网络检测结果",
                    "四、系统初步诊断", "五、已执行自查与结果", "六、复测结果",
                    "七、建议排查方向"]:
            self.assertIn(seg, text)
        self.assertIn("重新连接Wi-Fi", text)       # 自查过程
        self.assertIn("无变化", text)               # 复测结果
        self.assertIn("初步判断，仅供参考", text)     # 措辞克制
        self.assertIn("演示/模拟数据", text)         # 模拟打标
        self.assertIn("RO20261201001", text)
        self.assertGreater(len(text), 1200, "报修单不应退化为姓名+学号+网坏了")

    def test_txt_export_matches_preview(self):
        payload, name = scenario_loader.get_scenario_payload("S3")
        r = detector.run_detection(mode="simulated", scenario_payload=payload,
                                   scenario_code="S3", scenario_name=name)
        hits, _ = diagnosis_engine.diagnose(r, record=FakeRecord())
        text = build_ticket_text(FakeRecord(), FakeUser(), r, diagnosis_hits=hits)
        raw = export_txt_bytes(text)
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(raw.decode("utf-8-sig"), text, "导出内容必须与预览一致")


class TestD4AlternativeNetwork(BaseTestCase):
    """D4：能上公网但默认网关探测失败，多为接入方式已切换（如手机热点）。

    这类情况绝不能判成 GATEWAY_UNREACHABLE，也不能说「校园网已恢复」。
    """

    @staticmethod
    def _public_ok_gateway_fail_payload():
        """基于 S1：只把 gateway_ping.success 置 False。

        public_ping 保持全 True、dns 全 True、local_ip.gateway 保留，
        模拟「网关探测失败但公网链路正常」的跨接入场景。
        """
        import copy
        payload, _ = scenario_loader.get_scenario_payload("S1")
        payload = copy.deepcopy(payload)
        payload["gateway_ping"]["success"] = False
        return payload

    def test_public_ok_gateway_fail_not_gateway_fault(self):
        r = detector.build_result(self._public_ok_gateway_fail_payload(),
                                  mode="simulated", declared_access="hotspot")
        hits, _ = diagnosis_engine.diagnose(r, record=None)
        codes = [h["cause_code"] for h in hits]
        self.assertNotIn("GATEWAY_UNREACHABLE", codes,
                         "public_ok=true 时不得再命中网关不可达规则")
        self.assertNotEqual(r["conclusion"]["blocked_at"], "gateway")
        self.assertIn(r["links"]["gateway"]["status"], ("unknown", "ok"))
        self.assertIn("ACCESS_CHANGED_OR_ALTERNATIVE_NET", codes)

    def test_hotspot_declared_conclusion_caveat(self):
        r = detector.build_result(self._public_ok_gateway_fail_payload(),
                                  mode="simulated", declared_access="hotspot")
        text = r["conclusion"]["text"]
        self.assertTrue("不代表校园网" in text or "结果仅反映热点链路" in text,
                        "结论需声明不代表校园网故障已排除 / 仅反映热点链路，实际：%s" % text)

    def test_gateway_unreachable_still_fires_for_s3(self):
        """S3（网关与公网均不可达）仍须命中 GATEWAY_UNREACHABLE。

        防止给规则追加 public_ok==false 条件时把 S3 也一起漂移掉。
        """
        payload, name = scenario_loader.get_scenario_payload("S3")
        r = detector.run_detection(mode="simulated", scenario_payload=payload,
                                   scenario_code="S3", scenario_name=name)
        hits, _ = diagnosis_engine.diagnose(r, record=None)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["cause_code"], "GATEWAY_UNREACHABLE")


if __name__ == "__main__":
    unittest.main()
