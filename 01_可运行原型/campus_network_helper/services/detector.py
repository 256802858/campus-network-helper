# -*- coding: utf-8 -*-
"""
services/detector.py —— 本机网络检测（真实 / 模拟两条路径，共用下游）
=====================================================================
【最重要的一句话】
所有检测都在 **Flask 后端、服务所在主机** 上执行（subprocess 调用系统 ping、
socket 做 DNS 解析），浏览器前端只负责展示结果。断网时本模块照样能跑，
任一目标不可达 / 命令失败 / 超时都会被当作「正常的诊断输入」返回，
绝不让页面卡死、抛未处理异常或导致 Flask 崩溃。

【统一结果结构】run_detection() 返回：
{
  "mode": "real" | "simulated",
  "scenario_code": "",            # 模拟时为 S1~S7
  "scenario_name": "",
  "local_ip": {...},              # ip/mask/gateway/dns/adapter/connected/valid/raw_output
  "gateway_ping": {...},
  "public_ping": [ {...}, ... ],
  "dns_resolve": [ {...}, ... ],
  "http_check":  [ {...}, ... ],
  "items":       [ 扁平检测项，直接写 network_checks 表 ],
  "links":       { terminal/gateway/internet 各含 status 与 label },
  "conclusion":  { abnormal, text, blocked_at },
  "context":     { 供诊断引擎求值的布尔/数值特征 }
}
真实与模拟只在「数据来源」不同：真实由 _real_* 函数采集，模拟从场景 payload 读取，
之后都经过 build_result() 统一补齐 items / links / conclusion / context，
因此下游「诊断 → 自查 → 复测 → 报修单」逻辑完全一致。
"""

import concurrent.futures
import ipaddress
import json
import re
import socket
import subprocess
import time

from config import Config as C

# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# Windows ping 成功回显行里一定有 "TTL="（中英文输出一致），用它数收到几个回包，
# 从而绕开「已接收/Received」「丢失/Lost」等中英文差异。
_TTL_RE = re.compile(r"TTL\s*=\s*\d+", re.IGNORECASE)
# 延迟：兼容「时间=12ms」「时间<1ms」「time=12ms」「time<1ms」
_LATENCY_RE = re.compile(r"(?:时间|time)\s*[=<]\s*(\d+(?:\.\d+)?)\s*ms", re.IGNORECASE)


def _decode(raw_bytes):
    """Windows 中文版 ipconfig/ping 输出是 GBK，英文版是 ASCII。
    优先 utf-8，失败再 gbk，全部 errors=ignore，绝不因编码抛异常。"""
    if isinstance(raw_bytes, str):
        return raw_bytes
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="ignore")


def _is_valid_ipv4(ip):
    """有效地址判据：非空、非 127.*、非 169.254.*（链路本地）、非 0.0.0.0。"""
    if not ip:
        return False
    try:
        addr = ipaddress.IPv4Address(ip)
    except (ValueError, ipaddress.AddressValueError):
        return False
    if addr.is_loopback or addr.is_link_local or addr.is_unspecified:
        return False
    return True


def _empty_ping(target=""):
    return {"target": target, "success": False, "sent": 0, "received": 0,
            "loss_rate": 1.0, "avg_ms": None, "max_ms": None, "min_ms": None,
            "raw_output": ""}


def _safe_float(v, default=None):
    try:
        return float(v) if v is not None else default
    except (ValueError, TypeError):
        return default


# ---------------------------------------------------------------------------
# 真实检测：各子函数都返回 dict，绝不抛异常
# ---------------------------------------------------------------------------
def _is_pure_ip_line(stripped):
    """判断某行是否「只含 IPv4 与标点」——用于识别 ipconfig 里跨行续值。
    例如「默认网关 . . . :」的下一行只有「192.168.1.1」，或 DNS 列表的续行。"""
    residue = _IPV4_RE.sub("", stripped).strip(" .:·\t")
    return bool(_IPV4_RE.search(stripped)) and residue == ""


def _parse_adapter_blocks(lines):
    """把 ipconfig /all 输出按「适配器标题行」切成块，逐块独立解析。

    关键（D4 修复）：IPv4 / 掩码 / 默认网关 / DNS 必须来自**同一个适配器**。
    旧实现取全局第一个 IP 与全局第一个网关，断开以太网改连手机热点时
    会把已断开网卡的网关当成当前网关，导致误报「网关不可达」。
    同时支持「默认网关 / DNS 标签行无 IP、值在后续缩进行」的跨行排版。"""
    blocks = []
    cur = None
    last_label = ""  # 最近一次出现的、可能跨行续值的标签：gateway / dns
    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        is_title = (not raw[:1].isspace()) and (
            "适配器" in stripped or "adapter" in stripped.lower() or stripped.endswith(":"))
        if is_title:
            cur = {"adapter": stripped.split(":")[0].strip(), "ip": "", "mask": "",
                   "gateway": "", "dns": [], "media_disconnected": False}
            blocks.append(cur)
            last_label = ""
            continue
        if cur is None:
            continue
        low = stripped.lower()
        if "媒体已断开" in stripped or "media disconnected" in low:
            cur["media_disconnected"] = True
        ipv4s = _IPV4_RE.findall(stripped)

        # 识别本行标签（中英文兼容）
        label = ""
        if ("ipv4" in low and ("地址" in stripped or "address" in low)) or \
           ("ip address" in low and "ipv6" not in low):
            label = "ip"
        elif "子网掩码" in stripped or "subnet mask" in low:
            label = "mask"
        elif "默认网关" in stripped or "default gateway" in low:
            label = "gateway"
        elif "dns 服务器" in low or "dns servers" in low:
            label = "dns"

        if label:
            last_label = label
            if label == "ip" and ipv4s and not cur["ip"]:
                cur["ip"] = ipv4s[0]
            elif label == "mask" and ipv4s and not cur["mask"]:
                cur["mask"] = ipv4s[0]
            elif label == "gateway":
                for ip in ipv4s:
                    if _is_valid_ipv4(ip) and not cur["gateway"]:
                        cur["gateway"] = ip
                        break
            elif label == "dns":
                for ip in ipv4s:
                    if ip not in cur["dns"]:
                        cur["dns"].append(ip)
        elif _is_pure_ip_line(stripped):
            # 续值行：只有 IP 与标点，按上一标签补值（网关 / DNS 常见多行）
            if last_label == "gateway" and not cur["gateway"]:
                for ip in ipv4s:
                    if _is_valid_ipv4(ip):
                        cur["gateway"] = ip
                        break
            elif last_label == "dns":
                for ip in ipv4s:
                    if ip not in cur["dns"]:
                        cur["dns"].append(ip)
    return blocks


def _pick_adapter(blocks):
    """从所有适配器块里挑「当前真正在用」的那块。

    优先级：有效 IPv4 + 有默认网关 > 有效 IPv4 > 有任意 IP；
    明确标注「媒体已断开」的适配器降权，避免选到已拔掉的以太网。"""
    best, best_score = None, -1
    for b in blocks:
        score = 0
        if _is_valid_ipv4(b["ip"]):
            score += 4
        elif b["ip"]:
            score += 1
        if b["gateway"]:
            score += 2
        if b["media_disconnected"]:
            score -= 3
        if score > best_score:
            best_score, best = score, b
    return best


def _hint_access_type(adapter_name):
    """由适配器名粗判接入方式（仅作为展示/诊断参考，不覆盖学生显式声明）。"""
    name = (adapter_name or "").lower()
    if any(k in name for k in ("wlan", "无线", "wi-fi", "wifi")):
        return "wlan"
    if any(k in name for k in ("以太", "ethernet")):
        return "ethernet"
    return "unknown"


def get_local_info_real():
    """用 ipconfig /all 解析本机 IPv4 / 掩码 / 默认网关 / DNS / 适配器名。

    D4：按适配器分段解析并从同一块取值，新增两个字段：
      gateway_found    —— 是否解析到默认网关（区分「没拿到网关」与「网关 ping 不通」）
      access_type_hint —— 由适配器名粗判的接入方式
    中英文标签、跨行续值都兼容；解析不到时字段留空并置 valid=False，不抛异常。"""
    info = {"ip": "", "mask": "", "gateway": "", "dns": [], "adapter": "",
            "connected": False, "valid": False, "gateway_found": False,
            "access_type_hint": "unknown", "raw_output": ""}
    try:
        proc = subprocess.run(["ipconfig", "/all"], capture_output=True,
                              timeout=C.PING_TOTAL_TIMEOUT, check=False)
        text = _decode(proc.stdout)
        info["raw_output"] = text[:8000]  # 原样留档，便于查证确实调用了本机命令
    except Exception as e:  # noqa: BLE001  ipconfig 执行失败也只当诊断输入
        info["raw_output"] = "ipconfig 执行失败：%s" % e
        return info

    blocks = _parse_adapter_blocks(text.splitlines())
    picked = _pick_adapter(blocks)
    if picked:
        info["ip"] = picked["ip"]
        info["mask"] = picked["mask"]
        info["gateway"] = picked["gateway"]
        info["dns"] = picked["dns"]
        info["adapter"] = picked["adapter"]
        info["access_type_hint"] = _hint_access_type(picked["adapter"])

    # 兜底：socket 拿本机出口 IP（不发数据包）
    if not info["ip"]:
        try:
            info["ip"] = socket.gethostbyname(socket.gethostname())
        except Exception:
            pass
    info["gateway_found"] = bool(info["gateway"])
    info["connected"] = bool(info["ip"] and picked)
    info["valid"] = _is_valid_ipv4(info["ip"])
    return info


def _run_ping(target, count, timeout_ms, r):
    """真正执行 ping 命令并解析输出填入 r。
    调用前必须已完成白名单 / 网关合法性校验，本函数不再重复判断。"""
    try:
        cmd = ["ping", "-n", str(count), "-w", str(timeout_ms), target]
        proc = subprocess.run(cmd, capture_output=True,
                              timeout=max(C.PING_TOTAL_TIMEOUT, count * (timeout_ms / 1000.0) + 3),
                              check=False)
        out = _decode(proc.stdout) + _decode(proc.stderr)
        r["raw_output"] = out[:4000]
        hits = _TTL_RE.findall(out)
        r["received"] = min(len(hits), count)
        lat = [float(x) for x in _LATENCY_RE.findall(out)]
        if lat:
            r["avg_ms"] = round(sum(lat) / len(lat), 1)
            r["max_ms"] = max(lat)
            r["min_ms"] = min(lat)
        r["loss_rate"] = round(1.0 - r["received"] / float(count), 3)
        r["success"] = r["received"] > 0
    except subprocess.TimeoutExpired:
        r["raw_output"] = "ping 整体超时（已按诊断输入处理）"
    except Exception as e:  # noqa: BLE001
        r["raw_output"] = "ping 执行异常：%s（已按诊断输入处理）" % e
    return r


def ping_target_real(target, count=None, timeout_ms=None):
    """ping 公网目标（对外唯一入口）。目标必须严格命中 config 白名单，
    任何陌生 IP 一律拒绝，绝不进入 subprocess —— 这是系统的硬性安全边界。"""
    count = count or C.PING_COUNT
    timeout_ms = timeout_ms or C.PING_TIMEOUT_MS
    r = _empty_ping(target)
    r["sent"] = count
    if not target:
        r["raw_output"] = "未获取到目标地址，跳过检测"
        return r
    if target not in set(C.PUBLIC_PING_TARGETS):
        r["raw_output"] = "目标不在白名单内，已拒绝检测"
        return r
    return _run_ping(target, count, timeout_ms, r)


def _is_plausible_gateway(target):
    """判断是否为合法单播 IPv4（可用于网关）。
    仅服务于内部网关检测：网关来自本机 ipconfig /all 的解析结果，
    不是用户输入，与公开白名单入口相互隔离。"""
    try:
        a = ipaddress.IPv4Address(target)
    except (ValueError, ipaddress.AddressValueError):
        return False
    return not (a.is_loopback or a.is_link_local or a.is_unspecified
                or a.is_multicast or a.is_reserved)


def ping_gateway_real(gateway, count=None, timeout_ms=None):
    """ping 本机默认网关（仅限 collect_real 内部调用）。
    网关地址由 get_local_info_real() 从系统命令 ipconfig /all 解析得到，
    并再次做合法性校验，不开放给任何用户可控输入。"""
    count = count or C.PING_COUNT
    timeout_ms = timeout_ms or C.PING_TIMEOUT_MS
    r = _empty_ping(gateway)
    r["sent"] = count
    if not gateway or not _is_plausible_gateway(gateway):
        r["raw_output"] = "网关地址缺失或不合法，已跳过检测"
        return r
    return _run_ping(gateway, count, timeout_ms, r)


def dns_resolve_real(domain):
    """用 socket.getaddrinfo 解析白名单域名，线程 + 超时防止长时间阻塞。"""
    res = {"domain": domain, "success": False, "resolved_ip": "",
           "elapsed_ms": 0.0, "reason": ""}
    if domain not in C.DNS_WHITELIST:
        res["reason"] = "域名不在白名单内，已拒绝解析"
        return res
    t0 = time.time()

    def _do():
        return socket.getaddrinfo(domain, None, socket.AF_INET)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            fut = ex.submit(_do)
            infos = fut.result(timeout=C.DNS_TIMEOUT)
        res["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
        if infos:
            res["resolved_ip"] = infos[0][4][0]
            res["success"] = True
        else:
            res["reason"] = "未返回解析结果"
    except concurrent.futures.TimeoutError:
        res["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
        res["reason"] = "解析超时"
    except Exception as e:  # noqa: BLE001
        res["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
        res["reason"] = "解析失败：%s" % e
    return res


def http_check_real(url):
    """可选 HTTP 检测，仅访问白名单 URL，标准库 urllib 实现，设超时不下载大文件。"""
    res = {"url": url, "success": False, "status_code": None,
           "elapsed_ms": 0.0, "reason": ""}
    if url not in C.HTTP_WHITELIST:
        res["reason"] = "URL 不在白名单内，已拒绝访问"
        return res
    t0 = time.time()
    try:
        from urllib.request import Request, urlopen
        req = Request(url, method="GET", headers={"User-Agent": "campus-net-helper/1.0"})
        with urlopen(req, timeout=C.HTTP_TIMEOUT) as resp:
            resp.read(2048)  # 只读前 2KB，不下载大文件
            res["status_code"] = resp.status
            res["success"] = 200 <= resp.status < 400
        res["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
    except Exception as e:  # noqa: BLE001
        res["elapsed_ms"] = round((time.time() - t0) * 1000, 1)
        res["reason"] = "访问失败：%s" % type(e).__name__
    return res


def collect_real(include_http=None):
    """真实检测总入口：并发执行各检测项，返回原始 payload（不写数据库）。"""
    if include_http is None:
        include_http = C.HTTP_CHECK_ENABLED
    local = get_local_info_real()
    gateway = local.get("gateway", "")

    tasks = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        if gateway:
            # 网关地址来自 ipconfig 解析结果，走内部专用入口 ping_gateway_real
            tasks["gateway"] = ex.submit(ping_gateway_real, gateway)
        for t in C.PUBLIC_PING_TARGETS:
            tasks["pub:" + t] = ex.submit(ping_target_real, t)
        for d in C.DNS_WHITELIST:
            tasks["dns:" + d] = ex.submit(dns_resolve_real, d)
        if include_http:
            for u in C.HTTP_WHITELIST:
                tasks["http:" + u] = ex.submit(http_check_real, u)

        gateway_ping = tasks["gateway"].result() if "gateway" in tasks else _empty_ping("")
        public_ping = [tasks["pub:" + t].result() for t in C.PUBLIC_PING_TARGETS]
        dns_resolve = [tasks["dns:" + d].result() for d in C.DNS_WHITELIST]
        http_check = [tasks["http:" + u].result() for u in C.HTTP_WHITELIST] if include_http else []

    return {"local_ip": local, "gateway_ping": gateway_ping,
            "public_ping": public_ping, "dns_resolve": dns_resolve,
            "http_check": http_check}


# ---------------------------------------------------------------------------
# 统一结果构造：真实 / 模拟共用
# ---------------------------------------------------------------------------
def build_result(payload, mode="real", scenario_code="", scenario_name="",
                 declared_access=None):
    """把原始 payload 规整成统一结果结构，补齐 items / links / conclusion / context。
    这是「真实与模拟共用同一套下游逻辑」的关键函数。

    D4 新增 declared_access：学生声明的当前接入方式（wlan/ethernet/hotspot）。
    当声明为「手机热点」时，结论会明确「结果不代表校园网已恢复」。"""
    payload = payload or {}
    local = dict(payload.get("local_ip") or {})
    local.setdefault("ip", "")
    local.setdefault("mask", "")
    local.setdefault("gateway", "")
    local.setdefault("dns", [])
    local.setdefault("adapter", "")
    local.setdefault("connected", False)
    local.setdefault("valid", _is_valid_ipv4(local.get("ip", "")))
    local.setdefault("raw_output", "")
    local.setdefault("gateway_found", bool(local.get("gateway")))
    local.setdefault("access_type_hint", "unknown")
    # 显式声明优先于适配器名粗判；都不给则 unknown
    access = declared_access or local.get("declared_access") or "unknown"
    if access not in C.DECLARED_ACCESS:
        access = "unknown"
    local["declared_access"] = access

    gw = dict(payload.get("gateway_ping") or _empty_ping(local.get("gateway", "")))
    pubs = [dict(x) for x in (payload.get("public_ping") or [])]
    dnss = [dict(x) for x in (payload.get("dns_resolve") or [])]
    https = [dict(x) for x in (payload.get("http_check") or [])]

    for p in pubs:
        p.setdefault("target", "")
        p.setdefault("success", False)
    for d in dnss:
        d.setdefault("success", False)
        d.setdefault("resolved_ip", "")
    for h in https:
        h.setdefault("success", False)
        h.setdefault("status_code", None)

    # ---- 上下文特征（供诊断引擎求值）----
    ip_valid = bool(local.get("valid"))
    gateway_ok = bool(gw.get("success"))
    gateway_found = bool(local.get("gateway_found")) or bool(gw.get("target"))
    public_ok = any(bool(p.get("success")) for p in pubs)
    dns_all_ok = bool(dnss) and all(bool(d.get("success")) for d in dnss)
    dns_any_ok = any(bool(d.get("success")) for d in dnss)
    http_checked = bool(https)
    http_any_ok = any(bool(h.get("success")) for h in https)
    loss_vals = [_safe_float(p.get("loss_rate"), 1.0) for p in pubs] or [1.0]
    lat_vals = [_safe_float(p.get("avg_ms"), 0.0) or 0.0 for p in pubs] or [0.0]
    quality_bad = (max(loss_vals) >= 0.2 or max(lat_vals) >= 200.0)
    context = {
        "ip_valid": ip_valid,
        "gateway_ok": gateway_ok,
        "gateway_found": gateway_found,
        "gateway_loss": _safe_float(gw.get("loss_rate"), 1.0),
        "public_ok": public_ok,
        "public_loss_max": max(loss_vals),
        "public_latency_max": max(lat_vals),
        "dns_all_ok": dns_all_ok,
        "dns_any_ok": dns_any_ok,
        "http_checked": http_checked,
        "http_any_ok": http_any_ok,
        "declared_access": access,
        "env_hotspot_ok": False,     # 由 diagnose() 用记录信息覆盖
        "impact_multi": False,       # 由 diagnose() 用记录信息覆盖
        "single_site_only": False,   # 由 diagnose() 用记录信息覆盖
        "env_proxy": False,          # 由 diagnose() 用记录信息覆盖
        "env_vpn": False,            # 由 diagnose() 用记录信息覆盖
    }

    # ---- 三段链路状态 ok / bad / unknown ----
    # D4：网关段三态。公网可达但网关 ping 不通时判「未确定」而非「异常」，
    # 因为此时本机其实能上网（如已切换手机热点），多半是网关地址变了或
    # 网关不响应 ICMP，绝不能据此断言「链路卡在网关」。
    if gateway_ok:
        gw_status = "ok"
        gw_detail = "网关 %s 可达，丢包 %s%%" % (
            gw.get("target", ""), round(_safe_float(gw.get("loss_rate"), 1.0) * 100))
    elif public_ok:
        gw_status = "unknown"
        gw_detail = "本机已可访问公网，但默认网关探测失败；可能已切换接入方式或网关不响应探测，网关信息仅供参考"
    elif not gateway_found:
        gw_status = "unknown"
        gw_detail = "未获取到默认网关信息"
    else:
        gw_status = "bad"
        gw_detail = "网关 %s 不可达（%s%% 丢包）" % (
            gw.get("target", ""), round(_safe_float(gw.get("loss_rate"), 1.0) * 100))

    links = {
        "terminal": {"status": "ok" if ip_valid else ("unknown" if not local.get("ip") else "bad"),
                     "label": "终端（本机）",
                     "detail": (local.get("ip") or "未获取到 IP") +
                               ("，适配器：" + local["adapter"] if local.get("adapter") else "")},
        "gateway": {"status": gw_status, "label": "网关 / 接入", "detail": gw_detail},
        "internet": {"status": "ok" if (public_ok and (dns_all_ok or not dnss)) else "bad",
                     "label": "Internet",
                     "detail": ("公网可达但 HTTP 访问超时（应用层异常）"
                                if (public_ok and dns_all_ok and http_checked and not http_any_ok)
                                else ("公网可达，DNS 正常" if (public_ok and dns_all_ok)
                                      else ("公网可达但 DNS 异常" if public_ok else "公网不可达")))},
    }

    # ---- 人话结论横幅 ----
    # D4 核心：public_ok 优先。只要公网可达，链路整体就是通的，
    # 绝不因为「网关 ping 不通」就短路判定「卡在网关 / 接入」。
    # 旧实现把 not gateway_ok 排在 not public_ok 前面，断开以太网改连
    # 手机热点时会误报「网关不可达」，即使公网与 DNS 全部正常。
    tag = ""
    if mode == "simulated":
        tag = "【当前为%s场景 %s，结论基于模拟数据】" % (scenario_name, scenario_code)
    if public_ok and not gateway_ok:
        # 「能上公网但默认网关探测失败」：多半是已切换接入方式（如手机热点）。
        # 这时绝不说「未检测到明显异常」——那会让人误以为校园网已恢复。
        blocked = "none"
        text = ("初步判断：本机当前可以经由另一条链路访问公网，但默认网关探测失败，"
                "可能是接入方式已切换或网关不响应探测。本次结果不代表校园网故障已排除，"
                "请确认当前接入方式并切回原校园网后重新检测。")
        if access == "hotspot":
            text += "（当前已声明使用手机热点，结果仅反映热点链路。）"
    elif public_ok:
        if http_checked and not http_any_ok:
            blocked, text = "internet", "域名解析成功但网页访问超时，可能为目标站点 / 链路 / 浏览器侧问题。"
        elif not dns_all_ok and dnss:
            blocked, text = "internet", "公网可达但域名解析失败，可能为 DNS 配置或代理 / VPN 干扰。"
        elif quality_bad:
            blocked, text = "internet", "链路可通但存在明显丢包或高延迟，可能为无线质量差或网络拥塞。"
        else:
            blocked, text = "none", "未检测到明显异常，本机当前可访问公网，终端—网关—Internet 三段链路均可达。"
    else:
        if not ip_valid:
            blocked, text = "terminal", "本机未获得有效 IP 地址，可能连线上存在问题，链路卡在「终端」这一段。"
        elif not gateway_ok and gateway_found:
            blocked, text = "gateway", "网关不可达，初步判断本机到接入网络异常，链路卡在「网关 / 接入」这一段。"
        elif not gateway_found:
            blocked, text = "gateway", "未获取到默认网关信息，初步判断本机到接入网络异常。"
        else:
            blocked, text = "internet", "网关可达但公网不可达，可能为认证 / 出口 / 策略问题，链路卡在「Internet」这一段。"
    if mode == "simulated":
        text = tag + text
    conclusion = {"abnormal": blocked != "none", "text": text, "blocked_at": blocked}

    # ---- 扁平检测项（直接写 network_checks 表）----
    items = []

    def add(check_type, target, src, success, suggestion=""):
        loss = _safe_float(src.get("loss_rate"), 0.0) or 0.0
        items.append({
            "check_type": check_type, "target": target or "",
            "success": bool(success),
            "sent_count": int(src.get("sent", 0) or 0),
            "received_count": int(src.get("received", 0) or 0),
            "loss_rate": loss,
            "avg_latency_ms": _safe_float(src.get("avg_ms")),
            "max_latency_ms": _safe_float(src.get("max_ms")),
            "min_latency_ms": _safe_float(src.get("min_ms")),
            "resolved_ip": src.get("resolved_ip", "") or "",
            "raw_output": src.get("raw_output", "") or "",
            "abnormal_flag": not bool(success),
            "suggestion": suggestion,
        })

    add("local_ip", local.get("ip", ""),
        {"raw_output": local.get("raw_output", ""), "sent": 0, "received": 0, "loss_rate": 0.0},
        ip_valid, "本机地址信息（只读）")
    add("gateway_ping", gw.get("target", ""), gw, gateway_ok,
        "网关连通性" if gateway_ok else
        ("公网可达但网关探测失败，请确认当前接入方式" if public_ok else
         "网关不可达，建议检查接入链路"))
    for p in pubs:
        add("public_ping", p.get("target", ""), p, p.get("success"),
            "公网连通性（白名单目标）")
    for d in dnss:
        add("dns_resolve", d.get("domain", ""),
            {"raw_output": d.get("reason", ""), "resolved_ip": d.get("resolved_ip", ""),
             "avg_ms": d.get("elapsed_ms"), "sent": 0, "received": 0,
             "loss_rate": 0.0 if d.get("success") else 1.0},
            d.get("success"), "DNS 解析（白名单域名）")
    for h in https:
        add("http_check", h.get("url", ""),
            {"raw_output": h.get("reason", ""), "avg_ms": h.get("elapsed_ms"),
             "sent": 0, "received": 0, "loss_rate": 0.0 if h.get("success") else 1.0},
            h.get("success"), "HTTP 访问（可选，白名单 URL）")

    return {
        "mode": mode, "scenario_code": scenario_code, "scenario_name": scenario_name,
        "local_ip": local, "gateway_ping": gw, "public_ping": pubs,
        "dns_resolve": dnss, "http_check": https,
        "items": items, "links": links, "conclusion": conclusion, "context": context,
    }


def run_detection(mode="real", scenario_payload=None, scenario_code="",
                  scenario_name="", include_http=None, declared_access=None):
    """对外统一入口。
    mode="real"      → 调 collect_real() 真跑本机命令
    mode="simulated" → 直接使用场景 payload
    两者随后都走 build_result()，保证下游完全一致。
    declared_access 为学生声明的当前接入方式（D4），透传给结论措辞。"""
    try:
        if mode == "simulated":
            payload = json.loads(json.dumps(scenario_payload or {}))  # 深拷贝，避免污染场景库
        else:
            payload = collect_real(include_http=include_http)
        return build_result(payload, mode=mode, scenario_code=scenario_code,
                            scenario_name=scenario_name,
                            declared_access=declared_access)
    except Exception as e:  # noqa: BLE001  最后一道兜底：绝不让 Flask 崩
        return build_result({
            "local_ip": {"raw_output": "检测发生异常：%s（已按诊断输入处理）" % e},
            "gateway_ping": _empty_ping(""), "public_ping": [],
            "dns_resolve": [], "http_check": [],
        }, mode=mode, scenario_code=scenario_code, scenario_name=scenario_name,
            declared_access=declared_access)
