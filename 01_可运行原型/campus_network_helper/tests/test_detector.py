# -*- coding: utf-8 -*-
"""
tests/test_detector.py —— 网络检测模块测试
=====================================================================
覆盖：统一结果结构、真实/模拟两条路径共用 build_result、白名单拦截、
超时与异常兜底、Windows ping 中英文输出解析、DNS/HTTP 白名单校验，
以及 D4 按适配器分段解析真实 ipconfig /all 输出与网关三态判定。
"""

import unittest

from services import detector
from tests.conftest import BaseTestCase


class TestDetectorStructure(BaseTestCase):
    """统一结果结构测试。"""

    def test_build_result_has_required_keys(self):
        payload, name = __import__("services.scenario_loader", fromlist=["x"]).get_scenario_payload("S1")
        r = detector.run_detection(mode="simulated", scenario_payload=payload,
                                   scenario_code="S1", scenario_name=name)
        for key in ("mode", "local_ip", "gateway_ping", "public_ping", "dns_resolve",
                    "http_check", "items", "links", "conclusion", "context"):
            self.assertIn(key, r, "缺少字段 %s" % key)
        self.assertEqual(r["mode"], "simulated")
        self.assertIn("terminal", r["links"])
        self.assertIn("gateway", r["links"])
        self.assertIn("internet", r["links"])
        self.assertTrue(len(r["items"]) > 0)

    def test_real_and_simulated_share_same_downstream(self):
        """真实与模拟只在数据来源不同，产物结构一致（下游逻辑共用）。"""
        payload, name = __import__("services.scenario_loader", fromlist=["x"]).get_scenario_payload("S1")
        sim = detector.run_detection(mode="simulated", scenario_payload=payload,
                                     scenario_code="S1", scenario_name=name)
        real = detector.build_result(payload, mode="real")
        self.assertEqual(set(sim.keys()), set(real.keys()))
        self.assertEqual(sim["links"], real["links"])
        self.assertEqual(len(sim["items"]), len(real["items"]))

    def test_simulation_is_tagged(self):
        payload, name = __import__("services.scenario_loader", fromlist=["x"]).get_scenario_payload("S3")
        r = detector.run_detection(mode="simulated", scenario_payload=payload,
                                   scenario_code="S3", scenario_name=name)
        self.assertEqual(r["mode"], "simulated")
        self.assertIn("模拟", r["conclusion"]["text"])
        self.assertEqual(r["items"][0].get("check_type"), "local_ip")

    def test_bad_payload_never_raises(self):
        """损坏 / 空 payload 也必须返回结构化结果，绝不抛异常。"""
        for bad in (None, {}, {"local_ip": None}, {"gateway_ping": "not-a-dict"}):
            r = detector.run_detection(mode="simulated", scenario_payload=bad)
            self.assertIn("links", r)
            self.assertIn("conclusion", r)

    def test_whitelist_rejects_unknown_targets(self):
        """陌生 IP / 域名 / URL 一律拒绝，绝不发起探测。"""
        self.assertIn("白名单", detector.ping_target_real("8.8.8.8")["raw_output"])
        self.assertIn("白名单", detector.dns_resolve_real("evil.example.com")["reason"])
        self.assertIn("白名单", detector.http_check_real("http://evil.example.com")["reason"])

    def test_ping_parse_chinese_and_english(self):
        """Windows ping 中英文输出用 TTL= 计数，解析结果一致。"""
        self.assertEqual(len(detector._TTL_RE.findall(
            "来自 192.168.1.1 的回复: 字节=32 时间=2ms TTL=64\n"
            "Reply from 192.168.1.1: bytes=32 time=3ms TTL=64")), 2)
        self.assertEqual(len(detector._LATENCY_RE.findall(
            "时间=2ms TTL=64\ntime=12ms TTL=64\n时间<1ms TTL=64")), 3)

    def test_valid_ip_detection(self):
        self.assertTrue(detector._is_valid_ipv4("192.168.1.100"))
        self.assertFalse(detector._is_valid_ipv4("169.254.22.31"))
        self.assertFalse(detector._is_valid_ipv4("127.0.0.1"))
        self.assertFalse(detector._is_valid_ipv4("not-an-ip"))


class TestD4AdapterParsing(BaseTestCase):
    """D4 真实检测解析：ipconfig /all 按适配器分段，IP 与网关必须同块。"""

    # 中文 ipconfig /all 摘要：
    #   第一块「以太网适配器 以太网」媒体已断开、只有 169.254 自动地址、网关 10.0.0.1；
    #   第二块「无线局域网适配器 WLAN」有有效 IPv4，且「默认网关」标签行无 IP、
    #   值写在下一缩进行。正确实现应整块选 WLAN，绝不把两块的值拼在一起。
    IPCONFIG_ZH = """Windows IP 配置

   主机名  . . . . . . . . . . . . . : DESKTOP-DEMO
   主 DNS 后缀 . . . . . . . . . . . :
   节点类型  . . . . . . . . . . . . : 混合

以太网适配器 以太网:

   媒体状态  . . . . . . . . . . . . : 媒体已断开
   连接特定的 DNS 后缀 . . . . . . . :
   描述. . . . . . . . . . . . . . . : Realtek PCIe GbE Family Controller
   物理地址. . . . . . . . . . . . . : 00-11-22-33-44-55
   DHCP 已启用 . . . . . . . . . . . : 是
   自动配置已启用. . . . . . . . . . : 是
   自动配置 IPv4 地址  . . . . . . . : 169.254.22.31(首选)
   子网掩码  . . . . . . . . . . . . : 255.255.0.0
   默认网关. . . . . . . . . . . . . : 10.0.0.1

无线局域网适配器 WLAN:

   媒体状态  . . . . . . . . . . . . : 媒体已连接
   连接特定的 DNS 后缀 . . . . . . . :
   描述. . . . . . . . . . . . . . . : Intel(R) Wi-Fi 6 AX201
   IPv4 地址 . . . . . . . . . . . . : 192.168.1.100(首选)
   子网掩码  . . . . . . . . . . . . : 255.255.255.0
   默认网关. . . . . . . . . . . . . :
                                       192.168.1.1
   DNS 服务器  . . . . . . . . . . . : 223.5.5.5
                                       114.114.114.114
"""

    def test_gateway_parsed_from_same_adapter(self):
        """mock 掉 subprocess / socket，断言 ip 与 gateway 来自同一 WLAN 适配器块。"""
        from unittest import mock

        fake = mock.Mock()
        fake.stdout = self.IPCONFIG_ZH.encode("gbk")  # 中文版 ipconfig 输出为 GBK
        fake.stderr = b""
        with mock.patch("services.detector.subprocess.run", return_value=fake) as run, \
                mock.patch("services.detector.socket.gethostbyname",
                           return_value="192.168.1.100"):
            info = detector.get_local_info_real()

        self.assertTrue(run.called)
        self.assertEqual(run.call_args[0][0], ["ipconfig", "/all"])
        self.assertEqual(info["ip"], "192.168.1.100")
        self.assertEqual(info["gateway"], "192.168.1.1")
        self.assertIn("WLAN", info["adapter"], "应选中 WLAN 适配器块")
        self.assertNotEqual(info["gateway"], "10.0.0.1",
                            "不得取已断开以太网块的网关")
        self.assertTrue(info["gateway_found"])
        self.assertEqual(info["access_type_hint"], "wlan")

    def test_gateway_unknown_state(self):
        """public_ok=True 且 gateway_ok=False 时，网关段判为 unknown 而非 bad。"""
        import copy
        from services import scenario_loader

        payload, _ = scenario_loader.get_scenario_payload("S1")
        payload = copy.deepcopy(payload)
        payload["gateway_ping"]["success"] = False
        r = detector.build_result(payload, mode="simulated")
        self.assertEqual(r["links"]["gateway"]["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
