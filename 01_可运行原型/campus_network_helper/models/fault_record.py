# -*- coding: utf-8 -*-
"""
models/fault_record.py —— 结构化故障排查记录表 fault_records
=====================================================================
这是全流程的主线对象：一次「学生发现网络故障 → 排查 → 复测 → 生成报修单」
对应一条记录。所有检测结果、诊断结论、自查日志、报修单都挂在它下面。

列表型字段（故障现象 / 已尝试操作 / 附件路径）用 Text 存 JSON 数组字符串，
并提供 property 完成 Python 列表 <-> 数据库文本的转换，避免再建三张子表。
"""

import json
from datetime import datetime

from config import Config
from extensions import db

# ---------------------------------------------------------------------------
# 表单选项常量（阶段 4 的表单、阶段 6 的 seed 都引用这里，保证口径唯一）
# ---------------------------------------------------------------------------
NETWORK_TYPES = ["校园Wi-Fi", "宿舍有线", "实验室", "手机热点", "运营商宽带", "其他"]

FAULT_PHENOMENA = [
    "无法连接Wi-Fi", "Wi-Fi已连接但无法上网", "网页打开缓慢", "视频卡顿",
    "游戏延迟高", "网络频繁断开", "校园网认证失败", "有线网络无法使用",
    "部分网站无法访问", "全部网站无法访问", "本机无法获取IP", "DNS解析异常",
    "局域网设备无法访问", "其他",
]

IMPACT_SCOPES = ["仅本机", "当前房间", "同宿舍多台", "同楼层多台", "整栋楼疑似", "不确定"]

TRIED_ACTION_OPTIONS = [
    "重启电脑", "重新连接Wi-Fi", "插拔网线", "重启路由器/光猫", "忘记网络后重连",
    "关闭代理或VPN", "切换DNS为自动获取", "重新进行校园网认证", "换浏览器测试",
    "用手机热点对比测试", "询问同房间同学", "尚未尝试任何操作",
]

# 对比环境信息的 7 个字段，值统一为 yes / no / unknown 三态，便于如实记录「不确定」
ENV_FIELD_KEYS = [
    "env_proxy", "env_vpn", "env_authed", "env_manual_dns",
    "env_hotspot_ok", "env_other_device_ok", "env_single_site_abnormal",
]
ENV_FIELD_LABELS = {
    "env_proxy": "是否开启代理",
    "env_vpn": "是否开启 VPN",
    "env_authed": "是否已完成校园网认证",
    "env_manual_dns": "是否手动修改过 DNS",
    "env_hotspot_ok": "手机热点是否正常",
    "env_other_device_ok": "其他设备是否正常",
    "env_single_site_abnormal": "是否仅个别网站异常",
}
TRISTATE = ["yes", "no", "unknown"]


class FaultRecord(db.Model):
    """结构化故障排查记录。"""

    __tablename__ = "fault_records"

    id = db.Column(db.Integer, primary_key=True, comment="主键")
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False,
                        index=True, comment="所属学生")
    record_no = db.Column(db.String(32), unique=True, nullable=False, index=True,
                          comment="排查记录编号，如 RC20261201001")
    occur_time = db.Column(db.DateTime, nullable=False, default=datetime.now,
                           comment="故障发生时间，默认当前、可改，禁止明显未来时间")

    # ---- 地点信息 ----
    campus = db.Column(db.String(64), default="", comment="校区")
    building = db.Column(db.String(64), nullable=False, default="", comment="楼栋（必填）")
    floor = db.Column(db.String(32), default="", comment="楼层")
    room = db.Column(db.String(32), nullable=False, default="", comment="房间号（必填）")
    location_note = db.Column(db.String(255), default="", comment="位置备注")

    network_type = db.Column(db.String(32), nullable=False, default="", comment="网络类型")
    fault_phenomenon = db.Column(db.Text, default="[]", comment="故障现象多选，JSON 数组字符串")
    fault_description = db.Column(db.Text, default="", comment="故障详细描述，要求 >=10 字")
    impact_scope = db.Column(db.String(32), default="不确定", comment="影响范围")

    # ---- 对比环境信息（三态 yes/no/unknown）----
    env_proxy = db.Column(db.String(16), default="unknown", comment="是否开启代理")
    env_vpn = db.Column(db.String(16), default="unknown", comment="是否开启 VPN")
    env_authed = db.Column(db.String(16), default="unknown", comment="是否已完成校园网认证")
    env_manual_dns = db.Column(db.String(16), default="unknown", comment="是否手动改过 DNS")
    env_hotspot_ok = db.Column(db.String(16), default="unknown", comment="手机热点是否正常")
    env_other_device_ok = db.Column(db.String(16), default="unknown", comment="其他设备是否正常")
    env_single_site_abnormal = db.Column(db.String(16), default="unknown",
                                         comment="是否仅个别网站异常")

    tried_actions = db.Column(db.Text, default="[]", comment="已尝试操作多选，JSON 数组字符串")
    attachment_paths = db.Column(db.Text, default="[]", comment="附件路径，JSON 数组字符串")

    # ---- 诊断结论（由 services/diagnosis_engine.py 回填）----
    diagnosis_summary = db.Column(db.Text, default="", comment="人话结论横幅文本")
    main_cause_code = db.Column(db.String(64), default="", comment="主因规则编码")
    confidence = db.Column(db.String(16), default="", comment="置信度 high/medium/low")
    last_result_json = db.Column(db.Text, default="",
                                 comment="最近一次检测的完整结果 JSON（供检测页与报修单重建渲染）")

    # ---- 流程状态 ----
    self_resolved = db.Column(db.Boolean, default=False, nullable=False, comment="是否自助解决")
    resolved_at = db.Column(db.DateTime, nullable=True, comment="自助解决时间")
    need_ticket = db.Column(db.Boolean, default=False, nullable=False, comment="是否需要生成报修单")
    status = db.Column(db.String(24), nullable=False, default=Config.RECORD_DRAFT,
                       index=True, comment="draft/checking/self_resolved/pending_ticket/ticket_generated/archived")
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False, comment="创建时间")
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now,
                           nullable=False, comment="更新时间")

    # ---------------- 关系 ----------------
    user = db.relationship("User", back_populates="fault_records")
    network_checks = db.relationship("NetworkCheck", back_populates="fault_record",
                                     order_by="NetworkCheck.check_time")
    diagnosis_results = db.relationship("DiagnosisResult", back_populates="fault_record",
                                        order_by="DiagnosisResult.rank_no")
    self_check_logs = db.relationship("SelfCheckLog", back_populates="fault_record",
                                      order_by="SelfCheckLog.created_at")
    ticket = db.relationship("Ticket", back_populates="fault_record", uselist=False)
    attachments = db.relationship("Attachment", back_populates="fault_record")

    # ---------------- JSON 列表字段的读写辅助 ----------------
    @staticmethod
    def _loads(raw):
        """把数据库里的 JSON 文本安全还原为列表；坏了也不抛异常。"""
        if not raw:
            return []
        try:
            value = json.loads(raw)
            return value if isinstance(value, list) else []
        except (ValueError, TypeError):
            return []

    @staticmethod
    def _dumps(items):
        """把 Python 列表写成 JSON 文本（中文不转义，便于直接查看数据库）。"""
        return json.dumps(list(items or []), ensure_ascii=False)

    @property
    def phenomenon_list(self):
        return self._loads(self.fault_phenomenon)

    @phenomenon_list.setter
    def phenomenon_list(self, items):
        self.fault_phenomenon = self._dumps(items)

    @property
    def tried_action_list(self):
        return self._loads(self.tried_actions)

    @tried_action_list.setter
    def tried_action_list(self, items):
        self.tried_actions = self._dumps(items)

    @property
    def attachment_path_list(self):
        return self._loads(self.attachment_paths)

    @attachment_path_list.setter
    def attachment_path_list(self, items):
        self.attachment_paths = self._dumps(items)

    @property
    def location_text(self):
        """报修单里显示的完整地点，如「3号楼 5层 512」。"""
        parts = [self.campus, self.building, (self.floor + "层") if self.floor else "", self.room]
        text = " ".join(p.strip() for p in parts if p and p.strip())
        return text + ("（" + self.location_note + "）" if self.location_note else "")

    @property
    def last_result(self):
        """解析最近一次检测的完整结果；无数据或损坏返回空字典，不抛异常。"""
        if not self.last_result_json:
            return {}
        try:
            value = json.loads(self.last_result_json)
            return value if isinstance(value, dict) else {}
        except (ValueError, TypeError):
            return {}

    @last_result.setter
    def last_result(self, value):
        self.last_result_json = json.dumps(value or {}, ensure_ascii=False)

    def __repr__(self):
        return "<FaultRecord %s(%s)>" % (self.record_no, self.status)
