# -*- coding: utf-8 -*-
"""
tests/conftest.py —— 测试夹具
=====================================================================
用内存数据库 + TestConfig（关闭 CSRF），并灌入场景库/知识库/步骤。
用 unittest 编写，不依赖 pytest，直接 `python -m unittest discover tests` 可跑。
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app  # noqa: E402
from config import Config as C  # noqa: E402
from extensions import db  # noqa: E402
from services import remediation_service, scenario_loader  # noqa: E402


class BaseTestCase(unittest.TestCase):
    """每个测试用例独立的内存数据库。"""

    def setUp(self):
        self.app = create_app("testing")
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        scenario_loader.sync_scenarios(db.session)
        remediation_service.sync_steps(db.session)
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def make_user(self, username=None, role="student", demo=False):
        """创建用户，返回 User。

        demo=True 时不传 username 默认取 "demo"，密码用 C.DEMO_PASSWORD，
        与 seed_data.py 预置的演示账号口径一致；其余字段与普通账号相同。
        """
        from models.user import User
        if username is None:
            username = "demo" if demo else "tester"
        u = User(username=username, real_name="测试同学", student_id="T" + username,
                 role=role, default_building="3号楼", default_room="512")
        u.set_password(C.DEMO_PASSWORD if demo else "test123")
        db.session.add(u)
        db.session.commit()
        return u

    def make_demo_user(self):
        """创建演示账号（demo / C.DEMO_PASSWORD），返回 User。"""
        return self.make_user(username="demo", demo=True)

    def login(self, username="tester", password="test123"):
        return self.client.post("/login", data={"username": username, "password": password},
                                follow_redirects=False)


if __name__ == "__main__":
    unittest.main()
