# -*- coding: utf-8 -*-
"""
config.py —— 全局配置（所有可改参数集中在这里，换电脑不用翻代码）
=====================================================================
课程设计原型，优先保证「开箱即跑」：
- 数据库用 SQLite 文件，放在项目内 data/ 目录，随项目一起拷贝即可；
- 所有路径基于本文件所在目录计算，不写死任何绝对路径；
- 检测目标白名单、超时、SLA 阈值、角色与状态常量统一在此定义，
  避免魔法字符串散落在各模块里（便于本科生阅读与维护）。
"""

import os
from datetime import timedelta

# ---------------------------------------------------------------------------
# 路径：全部相对本文件，保证项目文件夹拷到任意电脑都能直接运行
# ---------------------------------------------------------------------------
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")                    # 数据库 & JSON 规则库
UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads")    # 故障截图
DB_PATH = os.path.join(DATA_DIR, "campus_network.db")


class Config:
    """基础配置类。可用环境变量覆盖少量运行参数（其余保持默认即可）。"""

    # ---------------- 安全与会话 ----------------
    # 课程设计默认密钥；若用于局域网演示，建议设置环境变量 SECRET_KEY
    SECRET_KEY = os.environ.get("SECRET_KEY", "campus-net-helper-course-design-2026")
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    SESSION_COOKIE_HTTPONLY = True       # 禁止 JS 读取会话 Cookie
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_DURATION = timedelta(days=3)
    # 轻量 CSRF 防护：纯 Flask 会话实现，不引入 Flask-WTF 等额外依赖
    CSRF_ENABLED = True

    # ---------------- 数据库（SQLAlchemy / SQLite）----------------
    # Windows 下把反斜杠换成正斜杠，拼成 sqlite:///C:/... 形式
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + DB_PATH.replace("\\", "/")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ECHO = False
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"timeout": 15}}  # 避免 database is locked

    # ---------------- 文件上传 ----------------
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024        # 单次请求最大 5 MB
    UPLOAD_FOLDER = UPLOAD_DIR
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg"}
    MAX_ATTACHMENTS = 3                         # 每条排查记录最多 3 张截图

    # ---------------- 分页与展示 ----------------
    PER_PAGE = 10
    SIMULATION_BADGE = "演示 / 模拟数据"         # 模拟检测模式全程显示的角标文案

    # ---------------- 演示账号隔离（D1）----------------
    # 只有这个白名单里的账号可以使用「模拟检测 S1~S7」；普通学生账号登录后
    # 完全看不到演示功能，服务端也会强制拦截构造出来的模拟请求。
    # 用配置白名单而非数据库字段，避免改表结构与数据迁移。
    DEMO_USERNAMES = frozenset({"demo"})
    DEMO_PASSWORD = "demo123"                   # 仅供 seed_data.py 预置演示账号
    # 接入方式声明（D4）：学生声明当前用的是哪种网络，供检测结论措辞使用
    DECLARED_ACCESS = ("unknown", "wlan", "ethernet", "hotspot")
    DECLARED_ACCESS_LABELS = {
        "unknown": "未声明", "wlan": "WLAN / Wi-Fi",
        "ethernet": "以太网 / 有线", "hotspot": "手机热点",
    }
    # 人工判断步骤（D4）：这些步骤会切换接入方式，自动检测会失真，
    # 因此 self_check 只登记日志、不触发自动复检。
    MANUAL_JUDGE_STEPS = frozenset({"STEP-ALL-02"})

    # ---------------- 角色与工单状态口径（唯一来源）----------------
    ROLE_STUDENT = "student"
    ROLE_ADMIN = "admin"

    # 排查记录状态
    RECORD_DRAFT = "draft"
    RECORD_CHECKING = "checking"
    RECORD_SELF_RESOLVED = "self_resolved"
    RECORD_PENDING_TICKET = "pending_ticket"
    RECORD_TICKET_GENERATED = "ticket_generated"
    RECORD_ARCHIVED = "archived"

    # 模拟工单状态（SRS 附录 A 口径，限制非法跳跃）
    TICKET_PENDING = "pending"            # 待受理
    TICKET_ACCEPTED = "accepted"          # 已受理
    TICKET_PROCESSING = "processing"      # 处理中
    TICKET_NEED_INFO = "need_info"        # 需补充信息
    TICKET_WAIT_ACCEPT = "wait_accept"    # 待验收
    TICKET_FINISHED = "finished"          # 已完成
    TICKET_CLOSED = "closed"              # 已关闭

    # ---------------- 网络检测参数（硬性边界）----------------
    # 目标一律白名单化：绝不允许用户输入陌生 IP / 域名去探测
    PUBLIC_PING_TARGETS = ["223.5.5.5", "114.114.114.114"]
    DNS_WHITELIST = ["www.baidu.com", "www.qq.com"]
    HTTP_WHITELIST = ["https://www.baidu.com", "https://www.qq.com"]

    PING_COUNT = 4                 # 每次 ping 发包数
    PING_TIMEOUT_MS = 1000        # Windows ping -w：单包等待毫秒
    PING_TOTAL_TIMEOUT = 8        # subprocess 整体超时（秒），兜底防卡死
    DNS_TIMEOUT = 3               # DNS 解析超时（秒）
    HTTP_TIMEOUT = 5              # HTTP 检测超时（秒）
    HTTP_CHECK_ENABLED = False    # HTTP 检测默认关闭，仅白名单 URL

    # ---------------- SLA 超时演示阈值（单位：小时）----------------
    SLA_PENDING_HOURS = 2         # 待受理超过 2 小时
    SLA_HIGH_PRIORITY_HOURS = 4   # 高优先级超过 4 小时
    SLA_PROCESSING_HOURS = 24     # 处理中超过 24 小时

    # ---------------- 运行地址 ----------------
    # 默认只监听 127.0.0.1（断网可用、最安全）；
    # 需要同宿舍 / 实验室多终端访问时，把环境变量 HOST 设为 0.0.0.0，
    # 再用 http://<本机局域网IP>:5000 访问（README 有详细说明）。
    HOST = os.environ.get("HOST", "127.0.0.1")
    PORT = int(os.environ.get("PORT", "5000"))
    DEBUG = False


class TestConfig(Config):
    """自动化测试用：内存数据库 + 关闭 CSRF 干扰，供 tests/ 使用。"""
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    CSRF_ENABLED = False
    SQLALCHEMY_ENGINE_OPTIONS = {}


# 便于 create_app("testing") 这类写法
config_by_name = {
    "default": Config,
    "testing": TestConfig,
}
