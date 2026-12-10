"""登录态可见性：本机默认身份认领最近一份可用记录的边界行为。

背景（1.58.2 实测）：唯一有效的登录态落在 ``quark_auth/u_787ef....json``（浏览器带
``X-FindModels-Client`` 时写入），而 ``local.json`` 不存在。于是命令行、另一个浏览器、
清过 localStorage 的页面全部落到 local 身份，界面显示「未配置」，本机明明有可用 Cookie
却用不上。1.58.3 起：仅当请求来自 loopback 时，local 身份认领最近更新的那份记录。
"""
import sys
import tempfile
import types
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
from _comfy_stubs import install  # noqa: E402

folder_paths = install()
sys.path.insert(0, str(Path.cwd().parent))

import ComfyUI_FindModels.find_models as fm  # noqa: E402


class AuthAdoptTests(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.auth_dir = Path(self._tmp.name) / "quark_auth"
        self.auth_dir.mkdir(parents=True, exist_ok=True)
        self._old_dir = fm.QUARK_AUTH_DIR
        self._old_config = fm.QUARK_AUTH_CONFIG
        fm.QUARK_AUTH_DIR = self.auth_dir
        fm.QUARK_AUTH_CONFIG = Path(self._tmp.name) / "quark_auth.json"
        fm._AUTH_READ_ERRORS.clear()
        fm._ALLOW_LOCAL_BORROW.set(True)
        self.addCleanup(self._restore)

    def _restore(self):
        fm.QUARK_AUTH_DIR = self._old_dir
        fm.QUARK_AUTH_CONFIG = self._old_config
        fm._AUTH_READ_ERRORS.clear()
        fm._ALLOW_LOCAL_BORROW.set(True)
        self._tmp.cleanup()

    def _write_isolated(self, name, cookie, *, saved_at, valid=True, nickname="", member="SUPER_VIP"):
        fm._write_auth_record(self.auth_dir / f"u_{name}.json", {
            "cookie": cookie,
            "saved_at": saved_at,
            "valid": valid,
            "checked_at": saved_at,
            "nickname": nickname,
            "member_type": member,
        })

    def test_local_identity_adopts_newest_record(self):
        self._write_isolated("old", "__pus=OLD", saved_at=100.0)
        self._write_isolated("new", "__pus=NEW", saved_at=200.0)

        record = fm._load_auth_record(fm.LOCAL_USER_KEY)

        self.assertEqual("__pus=NEW", record["cookie"])
        self.assertEqual(fm.LOCAL_USER_KEY, record["user_key"])
        self.assertEqual("u_new.json", record["borrowed_from"])
        self.assertFalse((self.auth_dir / "local.json").exists(), "读取路径不得写盘")

    def test_adoption_is_one_time_and_keeps_metadata(self):
        self._write_isolated("only", "__pus=X", saved_at=150.0, nickname="小明", member="SUPER_VIP")

        first = fm._load_auth_record(fm.LOCAL_USER_KEY)
        second = fm._load_auth_record(fm.LOCAL_USER_KEY)

        self.assertEqual("小明", first.get("nickname"))
        self.assertEqual("SUPER_VIP", first.get("member_type"))
        self.assertEqual("__pus=X", second["cookie"])
        self.assertEqual("u_only.json", second.get("borrowed_from"), "没有 local.json 时每次都借用同一份")

    def test_existing_local_record_wins(self):
        fm._write_auth_record(self.auth_dir / "local.json", {"cookie": "__pus=LOCAL", "saved_at": 50.0})
        self._write_isolated("newer", "__pus=NEWER", saved_at=999.0)

        self.assertEqual("__pus=LOCAL", fm._load_auth_record(fm.LOCAL_USER_KEY)["cookie"])

    def test_empty_local_record_does_not_re_adopt(self):
        """用户主动清除后不能又被认领回来，否则“清除”形同虚设。"""
        fm._write_auth_record(self.auth_dir / "local.json", {"cookie": "", "saved_at": 1.0})
        self._write_isolated("left", "__pus=LEFT", saved_at=999.0)

        self.assertEqual("", fm._load_auth_record(fm.LOCAL_USER_KEY)["cookie"])

    def test_isolated_identity_never_inherits(self):
        self._write_isolated("only", "__pus=OTHER", saved_at=100.0)

        record = fm._load_auth_record("u_" + "0" * 20)

        self.assertEqual("", record["cookie"])

    def test_remote_caller_cannot_adopt(self):
        self._write_isolated("only", "__pus=OTHER", saved_at=100.0)
        fm._ALLOW_LOCAL_BORROW.set(False)

        self.assertEqual("", fm._load_auth_record(fm.LOCAL_USER_KEY)["cookie"])

    def test_rejected_record_is_not_adopted(self):
        self._write_isolated("dead", "__pus=DEAD", saved_at=999.0, valid=False)

        self.assertEqual("", fm._load_auth_record(fm.LOCAL_USER_KEY)["cookie"])

    def test_loopback_detection(self):
        cases = [
            (types.SimpleNamespace(remote="127.0.0.1"), True),
            (types.SimpleNamespace(remote="::1"), True),
            (types.SimpleNamespace(remote="127.0.1.5"), True),
            (types.SimpleNamespace(remote="192.168.0.20"), False),
            (types.SimpleNamespace(), True),
        ]
        for request, expected in cases:
            with self.subTest(remote=getattr(request, "remote", "<none>")):
                self.assertEqual(expected, fm._is_loopback_request(request))


if __name__ == "__main__":
    unittest.main()
