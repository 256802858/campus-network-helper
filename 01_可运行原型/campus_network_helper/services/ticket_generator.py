# -*- coding: utf-8 -*-
"""
services/ticket_generator.py —— 七段式标准化报修单生成
=====================================================================
报修单全文由 build_ticket_text() 一个函数生成，预览、TXT 导出、Word 导出、
保存到 tickets.content 全部调用它，保证四处内容完全一致。

模板固定七段：
  一、报修人信息
  二、故障基本信息
  三、网络检测结果（终端—网关—Internet 三段标正常/异常）
  四、系统初步诊断（含置信度，注明"初步判断，仅供参考"）
  五、已执行自查与结果
  六、复测结果
  七、建议排查方向 + 附件信息

强调：报修单必须含"自查过程与复测结果"，不得退化为"姓名+学号+网坏了"。
"""

from datetime import datetime

from config import Config as C

SECTION_LINE = "=" * 62
SUB_LINE = "-" * 62


def generate_ticket_no(session=None, now=None):
    """生成唯一编号 RO+YYYYMMDD+3 位当日序号，如 RO20261201001。
    有数据库会话时按当日已有工单数递增；无会话时返回带时间戳的兜底编号。"""
    now = now or datetime.now()
    prefix = "RO" + now.strftime("%Y%m%d")
    if session is None:
        return prefix + "001"
    try:
        from models.ticket import Ticket
        count = session.query(Ticket).filter(Ticket.ticket_no.like(prefix + "%")).count()
        return "%s%03d" % (prefix, count + 1)
    except Exception:  # noqa: BLE001
        return prefix + "001"


def _fmt_dt(dt, fmt="%Y-%m-%d %H:%M"):
    return dt.strftime(fmt) if dt else "未填写"


def _yes_no(v):
    return {"yes": "是", "no": "否", "unknown": "未填写/不确定"}.get(v, "未填写/不确定")


def _link_status(result, section):
    """取三段链路的中文状态标记。"""
    links = (result or {}).get("links", {}) or {}
    st = links.get(section, {}).get("status", "unknown")
    return {"ok": "正常", "bad": "异常", "unknown": "未检测"}.get(st, "未检测")


def build_ticket_text(record, user, result, diagnosis_hits=None,
                      self_check_rows=None, compare_result=None,
                      checks=None, attachments=None, now=None, ticket_no="",
                      access_changed=False):
    """生成七段式报修单全文（纯文本）。所有调用方共用此函数。

    参数：
      record            FaultRecord 对象（或具备同名属性的对象）
      user              User 对象
      result            detector.build_result() 的统一结果字典
      diagnosis_hits    diagnose() 返回的命中规则列表
      self_check_rows   [(步骤名, 结果中文, 备注), ...]
      compare_result    recover/improve/unchanged/worse/None
      checks            可选：network_checks 行列表（用于补检测明细）
      attachments       可选：附件文件名列表
      now               生成时间
      ticket_no         报修单编号（预览时为空）
      access_changed    可选：初测与复检之间是否检测到接入方式可能已变化
                        （D4，如切换到手机热点），为真时第六段追加提示
    """
    now = now or datetime.now()
    result = result or {}
    diagnosis_hits = diagnosis_hits or []
    self_check_rows = self_check_rows or []
    attachments = attachments or []

    local = result.get("local_ip", {}) or {}
    gw = result.get("gateway_ping", {}) or {}
    pubs = result.get("public_ping", []) or []
    dnss = result.get("dns_resolve", []) or []
    links = result.get("links", {}) or {}

    is_sim = result.get("mode") == "simulated"
    sim_tag = ""
    if is_sim:
        sim_tag = "【演示/模拟数据：本单检测结果来自模拟场景 %s %s，非真实检测】\n" % (
            result.get("scenario_code", ""), result.get("scenario_name", ""))

    lines = []
    lines.append(SECTION_LINE)
    lines.append("                    校园网络故障报修单")
    lines.append(SECTION_LINE)
    lines.append("报修单编号：%s" % (ticket_no or "（保存后生成）"))
    lines.append("生成时间　：%s" % _fmt_dt(now))
    lines.append("排查记录号：%s" % getattr(record, "record_no", ""))
    if sim_tag:
        lines.append(sim_tag.rstrip())
    lines.append("")

    # ---------------- 一、报修人信息 ----------------
    lines.append("一、报修人信息")
    lines.append(SUB_LINE)
    lines.append("姓名　　：%s" % (user.real_name or user.username))
    lines.append("学号　　：%s" % (user.student_id or "未填写"))
    lines.append("联系电话：%s" % (user.phone or "未填写"))
    lines.append("常用地点：%s %s" % (user.default_building or "未填写", user.default_room or ""))
    lines.append("")

    # ---------------- 二、故障基本信息 ----------------
    lines.append("二、故障基本信息")
    lines.append(SUB_LINE)
    lines.append("故障时间：%s" % _fmt_dt(getattr(record, "occur_time", None)))
    lines.append("故障地点：%s" % getattr(record, "location_text", ""))
    lines.append("校区　　：%s" % (getattr(record, "campus", "") or "未填写"))
    lines.append("网络类型：%s" % (getattr(record, "network_type", "") or "未填写"))
    lines.append("故障现象：%s" % ("、".join(record.phenomenon_list) if record.phenomenon_list else "未填写"))
    lines.append("详细描述：%s" % (getattr(record, "fault_description", "") or "未填写"))
    lines.append("影响范围：%s" % (getattr(record, "impact_scope", "") or "未填写"))
    lines.append("对比环境：")
    label_map = {
        "env_proxy": "是否开启代理", "env_vpn": "是否开启 VPN",
        "env_authed": "是否已完成校园网认证", "env_manual_dns": "是否手动改过 DNS",
        "env_hotspot_ok": "手机热点是否正常", "env_other_device_ok": "其他设备是否正常",
        "env_single_site_abnormal": "是否仅个别网站异常",
    }
    for key, label in label_map.items():
        lines.append("    - %s：%s" % (label, _yes_no(getattr(record, key, "unknown"))))
    lines.append("已尝试操作：%s" % ("、".join(record.tried_action_list) if record.tried_action_list else "无"))
    lines.append("")

    # ---------------- 三、网络检测结果 ----------------
    lines.append("三、网络检测结果（检测模式：%s）" % ("模拟检测" if is_sim else "真实检测"))
    lines.append(SUB_LINE)
    lines.append("本机 IPv4　：%s" % (local.get("ip") or "未获取到"))
    lines.append("子网掩码　：%s" % (local.get("mask") or "未获取到"))
    lines.append("默认网关　：%s" % (local.get("gateway") or "未获取到"))
    lines.append("DNS 服务器：%s" % ("、".join(local.get("dns") or []) or "未获取到"))
    lines.append("适配器　　：%s（连接状态：%s）" %
                 (local.get("adapter") or "未获取到", "已连接" if local.get("connected") else "未连接/未知"))
    lines.append("")
    lines.append("【链路三段判定】")
    for key, name in (("terminal", "终端（本机）"), ("gateway", "网关 / 接入"), ("internet", "Internet")):
        seg = links.get(key, {}) or {}
        st = {"ok": "正常", "bad": "异常", "unknown": "未检测"}.get(seg.get("status"), "未检测")
        lines.append("    %-14s ：%s  |  %s" % (name, st, seg.get("detail", "")))
    lines.append("")
    lines.append("网关连通性：%s（发送 %s 包 / 收到 %s 包 / 丢包 %s%% / 平均延迟 %s ms）" % (
        "可达" if gw.get("success") else "不可达", gw.get("sent", 0), gw.get("received", 0),
        round((gw.get("loss_rate") or 0) * 100),
        gw.get("avg_ms") if gw.get("avg_ms") is not None else "-"))
    lines.append("公网连通性：")
    if pubs:
        for p in pubs:
            lines.append("    - %s：%s（丢包 %s%%，平均延迟 %s ms）" % (
                p.get("target", ""), "可达" if p.get("success") else "不可达",
                round((p.get("loss_rate") or 0) * 100),
                p.get("avg_ms") if p.get("avg_ms") is not None else "-"))
    else:
        lines.append("    （未执行）")
    lines.append("DNS 解析　：")
    if dnss:
        for d in dnss:
            lines.append("    - %s：%s（%s，耗时 %s ms）" % (
                d.get("domain", ""), "成功" if d.get("success") else "失败",
                d.get("resolved_ip") or d.get("reason") or "-", d.get("elapsed_ms", "-")))
    else:
        lines.append("    （未执行）")
    lines.append("")

    # ---------------- 四、系统初步诊断 ----------------
    lines.append("四、系统初步诊断（初步判断，仅供参考，不替代专业人员最终诊断）")
    lines.append(SUB_LINE)
    conclusion = (result.get("conclusion") or {}).get("text", "")
    lines.append("结论横幅：%s" % (conclusion or "未生成"))
    if diagnosis_hits:
        for h in diagnosis_hits:
            lines.append("  [%s置信度·%s] %s" % (
                {"high": "高", "medium": "中", "low": "低"}.get(h.get("confidence"), "低"),
                h.get("rank_no", "-"), h.get("cause_name", "")))
            lines.append("      可能原因：%s" % h.get("cause", h.get("cause_name", "")))
            lines.append("      判定依据：%s" % h.get("evidence", ""))
            lines.append("      建议方向：%s" % h.get("suggestion", ""))
    else:
        lines.append("  （本次未匹配到诊断规则，请结合检测结果人工判断）")
    lines.append("")

    # ---------------- 五、已执行自查与结果 ----------------
    lines.append("五、已执行自查与结果")
    lines.append(SUB_LINE)
    if self_check_rows:
        for i, row in enumerate(self_check_rows, start=1):
            name, res_text, note = row[0], row[1], (row[2] if len(row) > 2 else "")
            lines.append("  %d. %s → %s%s" % (i, name, res_text, ("；备注：" + note) if note else ""))
    else:
        lines.append("  （尚未记录自查步骤）")
    lines.append("")

    # ---------------- 六、复测结果 ----------------
    lines.append("六、复测结果")
    lines.append(SUB_LINE)
    from services.retest_service import compare_result_text
    if compare_result:
        lines.append("  对比初测：%s" % compare_result_text(compare_result))
        if access_changed:
            lines.append("  注意：初测与复检之间检测到接入方式可能已变化（如切换到手机热点），"
                         "本次对比不能作为校园网恢复依据。")
    else:
        lines.append("  未执行复测（如已自助解决或无需复测，此处记「未复测」）")
    lines.append("")

    # ---------------- 七、建议排查方向 + 附件 ----------------
    lines.append("七、建议排查方向 + 附件信息")
    lines.append(SUB_LINE)
    suggestions = [h.get("suggestion", "") for h in diagnosis_hits if h.get("suggestion")]
    if suggestions:
        for i, s in enumerate(suggestions, start=1):
            lines.append("  %d. %s" % (i, s))
    else:
        lines.append("  建议保留本次检测结果，交由管理员结合现场情况判断。")
    lines.append("附件信息：%s" % ("、".join(attachments) if attachments else "无"))
    lines.append("")
    lines.append(SECTION_LINE)
    lines.append("说明：本单由「校园网络故障自助排查与报修辅助系统」自动生成，")
    lines.append("      系统不接入学校真实维修平台，报修单由学生自行通过其他渠道提交。")
    lines.append(SECTION_LINE)
    return "\n".join(lines)


def export_txt_bytes(text):
    """TXT 导出：UTF-8 BOM，保证 Windows 记事本打开中文不乱码。"""
    return ("\ufeff" + text).encode("utf-8")


def export_docx_bytes(text, title="校园网络故障报修单"):
    """可选 Word 导出。未安装 python-docx 时返回 None，由路由降级为仅 TXT。"""
    try:
        from docx import Document
        from docx.shared import Pt
        import io
        doc = Document()
        doc.add_heading(title, level=1)
        for line in text.splitlines():
            p = doc.add_paragraph(line)
            for run in p.runs:
                run.font.name = "宋体"
                run.font.size = Pt(9)
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()
    except Exception:  # noqa: BLE001
        return None
