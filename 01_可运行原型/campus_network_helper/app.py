# -*- coding: utf-8 -*-
"""
app.py —— 应用工厂与程序入口
=====================================================================
【运行位置说明 · 请务必理解】
本系统是「本地 / 局域网」运行的课程设计原型，不是互联网在线报修平台：

  1. 默认本机访问 http://127.0.0.1:5000 ，断网时依然可以打开页面、
     执行本机网络检测、生成报修单 —— 核心功能完全不依赖互联网。
  2. 可选局域网访问：把环境变量 HOST 设为 0.0.0.0 后重启，
     同宿舍 / 实验室的其他终端用 http://<本机局域网IP>:5000 访问。
  3. **网络检测全部在 Flask 后端、于「服务所在主机」上执行**
     （subprocess 调用系统 ping、socket 做 DNS 解析），浏览器前端只负责
     把结果画成链路图。这一点在 services/detector.py 与 README 中再次强调。
     因此「断网」正是本系统的使用场景，而不是故障。

【分阶段生成说明】
本项目按 6 个阶段依次落盘。为保证每个阶段结束时程序都能启动自检，
下面用「容错式蓝图注册」：某个 routes 模块尚未生成时自动跳过并打印提示，
等阶段 4 把 routes 补齐后，无需改动本文件即可全部自动生效。
这不是占位代码，最终交付时四个蓝图全部加载。

启动方式（任选其一）：
    python app.py
    flask --app app run
    flask --app app init-db      # 手动建表（首次运行也会自动建表）
    flask --app app seed         # 手动灌入演示数据
"""

import importlib
import os
import secrets
import socket

import click
from flask import Flask, abort, render_template, request, session
from flask_login import current_user
from jinja2 import TemplateError, TemplateNotFound

from config import DATA_DIR, UPLOAD_DIR, Config, config_by_name
from extensions import db, login_manager

# ---------------------------------------------------------------------------
# 中文标签字典：集中定义，注入 Jinja 后所有模板共用，避免各处硬编码中文
# ---------------------------------------------------------------------------
LABELS = {
    "record_status": {
        "draft": "草稿",
        "checking": "排查中",
        "self_resolved": "自助解决",
        "pending_ticket": "待生成报修单",
        "ticket_generated": "已生成报修单",
        "archived": "已归档",
    },
    "ticket_status": {
        "pending": "待受理",
        "accepted": "已受理",
        "processing": "处理中",
        "need_info": "需补充信息",
        "wait_accept": "待验收",
        "finished": "已完成",
        "closed": "已关闭",
    },
    "priority": {"low": "低", "medium": "中", "high": "高"},
    "role": {"student": "学生", "admin": "管理员（模拟管理端）"},
    "confidence": {"high": "高", "medium": "中", "low": "低"},
    "risk_level": {
        "L0": "L0 无风险（仅查看）",
        "L1": "L1 低风险（可自行重试）",
        "L2": "L2 中风险（需手动执行命令，系统不代执行）",
        "L3": "L3 高风险（建议联系管理员，不要自行操作）",
    },
    "check_result": {
        "recover": "已恢复",
        "improve": "有所改善",
        "unchanged": "无变化",
        "worse": "恶化",
    },
    "self_check_result": {
        "resolved": "问题解决",
        "improved": "有所改善",
        "unchanged": "无变化",
        "unable": "无法执行",
        "unknown": "不确定",
    },
    "check_type": {
        "local_ip": "本机地址信息",
        "gateway_ping": "网关连通性",
        "public_ping": "公网连通性",
        "dns_resolve": "DNS 解析",
        "http_check": "HTTP 访问（可选）",
    },
    "mode": {"real": "真实检测", "simulated": "模拟检测"},
    "declared_access": Config.DECLARED_ACCESS_LABELS,
}

# 四个蓝图：(模块路径, 变量名, URL 前缀)。阶段 4 会按此清单实现。
BLUEPRINT_SPECS = [
    ("routes.main", "main_bp", None),
    ("routes.auth", "auth_bp", None),
    ("routes.student", "student_bp", "/student"),
    ("routes.admin", "admin_bp", "/admin"),
]


def _lan_ip():
    """尽力获取本机局域网 IPv4（不发送任何网络数据包，断网也可用）。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.168.0.1", 80))  # UDP connect 不实际发包，只让系统选出出口网卡
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


def _register_blueprints(app):
    """容错式注册蓝图：模块已落盘则注册，未落盘则提示（配合分阶段生成）。"""
    loaded, pending = [], []
    for module_path, attr, prefix in BLUEPRINT_SPECS:
        try:
            module = importlib.import_module(module_path)
            bp = getattr(module, attr)
            if prefix:
                app.register_blueprint(bp, url_prefix=prefix)
            else:
                app.register_blueprint(bp)
            loaded.append(module_path)
        except (ModuleNotFoundError, AttributeError):
            pending.append(module_path)
    if pending:
        app.logger.warning("以下模块尚未生成，启动后相关页面暂不可访问：%s", ", ".join(pending))
    app.config["_LOADED_BLUEPRINTS"] = loaded
    app.config["_PENDING_BLUEPRINTS"] = pending
    return loaded, pending


def _render_error(app, template, code, title, message):
    """渲染错误页；模板尚未生成（分阶段期间）时退回内置极简页面。
    任何情况下都不向浏览器暴露服务器路径、连接串或异常堆栈。"""
    try:
        return render_template(template, code=code, title=title, message=message), code
    except (TemplateNotFound, TemplateError):
        return (
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            "<title>%d %s</title><div style='max-width:640px;margin:80px auto;"
            "font-family:Microsoft YaHei,sans-serif'>"
            "<h1>%d · %s</h1><p>%s</p>"
            "<a href='/'>返回首页</a></div></html>" % (code, title, code, title, message),
            code,
        )


def _register_error_handlers(app):
    """403 / 404 / 500 / 400 统一错误页。"""

    @app.errorhandler(400)
    def _400(e):
        return _render_error(app, "errors/400.html", 400, "请求无效",
                             "表单安全校验失败或请求格式不正确，请刷新页面后重试。")

    @app.errorhandler(403)
    def _403(e):
        return _render_error(app, "errors/403.html", 403, "无权访问",
                             "你的账号角色无权访问该页面，请返回本角色首页。")

    @app.errorhandler(404)
    def _404(e):
        return _render_error(app, "errors/404.html", 404, "页面不存在",
                             "你访问的页面不存在或已被移除。")

    @app.errorhandler(500)
    def _500(e):
        # 数据库会话回滚，避免失败事务污染后续请求
        db.session.rollback()
        return _render_error(app, "errors/500.html", 500, "服务暂时不可用",
                             "系统遇到一个内部问题，请稍后重试。若持续出现请联系管理员。")


def _register_context(app):
    """Jinja 全局、过滤器与 CSRF 防护。"""

    @app.context_processor
    def inject_globals():
        def csrf_token():
            """生成并缓存 CSRF 令牌，模板中写 value="{{ csrf_token() }}"。"""
            if "_csrf_token" not in session:
                session["_csrf_token"] = secrets.token_hex(32)
            return session["_csrf_token"]

        return {
            "csrf_token": csrf_token,
            "L": LABELS,
            "current_user": current_user,
            "simulation_badge": Config.SIMULATION_BADGE,
            "lan_ip": _lan_ip(),
            "role_student": Config.ROLE_STUDENT,
            "role_admin": Config.ROLE_ADMIN,
            # D1：模板据此决定是否显示「模拟检测」入口与演示账号角标。
            # 关键判定在服务端（routes/student.py），这里仅用于展示层隐藏。
            "is_demo_account": bool(getattr(current_user, "is_demo", False)),
            "declared_access_choices": Config.DECLARED_ACCESS,
        }

    @app.before_request
    def csrf_protect():
        """对所有写操作校验 CSRF 令牌。
        纯会话实现，不依赖 Flask-WTF；测试环境由 TestConfig 关闭。
        AJAX 请求可在请求头带 X-CSRF-Token。"""
        if not app.config.get("CSRF_ENABLED", True):
            return None
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None
        expected = session.get("_csrf_token", "")
        received = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
        if not expected or not received or not secrets.compare_digest(str(expected), str(received)):
            abort(400)
        return None

    @app.after_request
    def security_headers(response):
        """基础安全响应头，避免页面被嵌入或被 MIME 嗅探。"""
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response


def _init_database(app):
    """首次运行自动建表并灌入演示数据。
    models / seed_data 尚未生成时（分阶段期间）安静跳过，不阻断启动。"""
    with app.app_context():
        try:
            import models  # noqa: F401  导入包即触发所有模型注册到 db.Model
        except ModuleNotFoundError:
            return
        db.create_all()
        # 测试环境用内存库，由测试夹具自行灌入场景/步骤，不自动灌演示数据
        if not app.config.get("TESTING", False):
            try:
                from seed_data import ensure_seed
                ensure_seed(app=app)
            except ModuleNotFoundError:
                pass


def _register_user_loader(app):
    """Flask-Login 用户回载：按主键从数据库取用户对象。"""

    @login_manager.user_loader
    def load_user(user_id):
        try:
            from models.user import User
            return db.session.get(User, int(user_id))
        except (ModuleNotFoundError, ImportError, ValueError, TypeError):
            return None


def _register_cli(app):
    """flask --app app init-db / seed 两个管理命令。"""

    @app.cli.command("init-db")
    def init_db_command():
        """创建全部数据表（幂等，可重复执行）。"""
        with app.app_context():
            import models  # noqa: F401
            db.create_all()
        click.echo("数据库表已创建：" + app.config["SQLALCHEMY_DATABASE_URI"])

    @app.cli.command("seed")
    def seed_command():
        """灌入管理员、学生、场景库、知识库与示例记录。"""
        with app.app_context():
            from seed_data import seed_all
            seed_all(verbose=True)
        click.echo("演示数据已就绪（幂等，重复执行不会重复插入）。")


def create_app(config_name=None):
    """应用工厂。测试时用 create_app("testing") 获得内存数据库实例。"""
    app = Flask(__name__)
    cfg = config_by_name.get(config_name or os.environ.get("APP_CONFIG", "default"), Config)
    app.config.from_object(cfg)

    # 目录准备：项目拷到任意电脑都能直接跑
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)

    # Flask 3 的 JSON 中文不转义，便于前端展示检测结果
    try:
        app.json.ensure_ascii = False
    except AttributeError:
        pass

    db.init_app(app)
    login_manager.init_app(app)

    _register_user_loader(app)
    _register_blueprints(app)
    _register_error_handlers(app)
    _register_context(app)
    _register_cli(app)
    _init_database(app)
    return app


# 模块级实例：供 `flask --app app run` 与 WSGI 容器使用
app = create_app()


if __name__ == "__main__":
    host = app.config["HOST"]
    port = app.config["PORT"]
    print("=" * 68)
    print("  校园网络故障自助排查与报修辅助系统 · 课程设计原型")
    print("=" * 68)
    print("  本机访问   : http://127.0.0.1:%d" % port)
    if host == "0.0.0.0":
        print("  局域网访问 : http://%s:%d  （同宿舍 / 实验室多终端）" % (_lan_ip(), port))
    else:
        print("  局域网访问 : 设置环境变量 HOST=0.0.0.0 后重启即可开启")
    print("  断网可用   : 是（Bootstrap/ECharts 走 CDN，仅影响外观，不影响功能）")
    print("  已加载模块 : %s" % (", ".join(app.config["_LOADED_BLUEPRINTS"]) or "无（分阶段生成中）"))
    print("  待生成模块 : %s" % (", ".join(app.config["_PENDING_BLUEPRINTS"]) or "无"))
    print("  停止服务   : Ctrl + C")
    print("=" * 68)
    app.run(host=host, port=port, debug=app.config["DEBUG"], threaded=True, use_reloader=False)
