"""ensure_drive_folder：多级转存路径（AICG/ComfyUI模型转存）的逐级查找与创建。"""

import importlib.util
import inspect
import unittest
from pathlib import Path
from unittest.mock import patch

# 直接按文件路径加载引擎模块：不走包 __init__（那里会 import find_models，需要 ComfyUI 运行时）
_MODULE_PATH = Path(__file__).resolve().parents[1] / "quark_client_fetch.py"
_spec = importlib.util.spec_from_file_location("qcf_under_test", _MODULE_PATH)
qcf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(qcf)


class FakeDrive:
    """按 pdir_fid 返回预设子项；记录 /file/sort 与创建调用。"""

    def __init__(self, listing=None, list_code=0, create_code=0, create_fid=""):
        self.listing = listing or {}
        self.list_code = list_code
        self.create_code = create_code
        self.create_fid = create_fid
        self.created: list[tuple[str, str]] = []
        self.list_calls: list[tuple[str, int]] = []
        self._seq = 0

    def __call__(self, method, path, cookie, body=None, params=None, timeout=30):
        if path == "/file/sort":
            pdir = (params or {}).get("pdir_fid")
            page = int((params or {}).get("_page", "1"))
            size = int((params or {}).get("_size", "100"))
            self.list_calls.append((pdir, page))
            if self.list_code:
                return {"code": self.list_code, "message": "boom"}
            items = self.listing.get(pdir, [])
            start = (page - 1) * size
            return {"code": 0, "data": {"list": items[start:start + size]}}
        if path == "/file":
            self.created.append((body.get("pdir_fid"), body.get("file_name")))
            if self.create_code:
                return {"code": self.create_code, "message": "denied"}
            if self.create_fid:
                return {"code": 0, "data": {"fid": self.create_fid}}
            self._seq += 1
            return {"code": 0, "data": {"fid": f"new{self._seq}"}}
        raise AssertionError(f"unexpected path: {path}")


def dir_item(name, fid, is_dir=True):
    return {"file_name": name, "fid": fid, "dir": is_dir}


class NestedDriveFolderTests(unittest.TestCase):
    def test_nested_both_exist_returns_child_fid(self):
        fake = FakeDrive({
            "0": [dir_item("AICG", "f_ai")],
            "f_ai": [dir_item("ComfyUI模型转存", "f_sub")],
        })
        with patch.object(qcf, "drive_api", fake):
            fid = qcf.ensure_drive_folder("ck", "AICG/ComfyUI模型转存")
        self.assertEqual(fid, "f_sub")
        self.assertEqual(fake.created, [])

    def test_missing_child_created_under_existing_parent(self):
        fake = FakeDrive({"0": [dir_item("AICG", "f_ai")], "f_ai": []})
        with patch.object(qcf, "drive_api", fake):
            fid = qcf.ensure_drive_folder("ck", "AICG/ComfyUI模型转存")
        self.assertEqual(fake.created, [("f_ai", "ComfyUI模型转存")])
        self.assertEqual(fid, "new1")

    def test_both_levels_created_in_order(self):
        fake = FakeDrive({"0": []})
        with patch.object(qcf, "drive_api", fake):
            fid = qcf.ensure_drive_folder("ck", "AICG/ComfyUI模型转存")
        self.assertEqual(fake.created, [("0", "AICG"), ("new1", "ComfyUI模型转存")])
        self.assertEqual(fid, "new2")

    def test_single_level_name_still_works(self):
        fake = FakeDrive({"0": [dir_item("ComfyUI模型转存", "f_old")]})
        with patch.object(qcf, "drive_api", fake):
            fid = qcf.ensure_drive_folder("ck", "ComfyUI模型转存")
        self.assertEqual(fid, "f_old")
        self.assertEqual(fake.created, [])

    def test_backslash_separator_supported(self):
        fake = FakeDrive({"0": [dir_item("AICG", "f_ai")], "f_ai": [dir_item("ComfyUI模型转存", "f_sub")]})
        with patch.object(qcf, "drive_api", fake):
            fid = qcf.ensure_drive_folder("ck", "AICG\\ComfyUI模型转存")
        self.assertEqual(fid, "f_sub")

    def test_file_with_same_name_is_not_reused(self):
        fake = FakeDrive({"0": [dir_item("AICG", "f_file", is_dir=False)]})
        with patch.object(qcf, "drive_api", fake):
            qcf.ensure_drive_folder("ck", "AICG")
        self.assertEqual(fake.created, [("0", "AICG")])

    def test_pagination_scans_beyond_first_page(self):
        filler = [dir_item(f"f{i}", f"x{i}") for i in range(100)]
        fake = FakeDrive({"0": filler + [dir_item("AICG", "f_ai")], "f_ai": [dir_item("ComfyUI模型转存", "f_sub")]})
        with patch.object(qcf, "drive_api", fake):
            fid = qcf.ensure_drive_folder("ck", "AICG/ComfyUI模型转存")
        self.assertEqual(fid, "f_sub")
        self.assertEqual(fake.created, [])
        self.assertIn(("0", 2), fake.list_calls)

    def test_blank_name_rejected(self):
        with self.assertRaises(qcf.ClientError) as ctx:
            qcf.ensure_drive_folder("ck", "  /  ")
        self.assertEqual(ctx.exception.code, "bad_folder")

    def test_list_failure_raises(self):
        fake = FakeDrive({"0": []}, list_code=31001)
        with patch.object(qcf, "drive_api", fake):
            with self.assertRaises(qcf.ClientError) as ctx:
                qcf.ensure_drive_folder("ck", "AICG")
        self.assertEqual(ctx.exception.code, "list_failed")

    def test_mkdir_failure_raises(self):
        fake = FakeDrive({"0": []}, create_code=31001)
        with patch.object(qcf, "drive_api", fake):
            with self.assertRaises(qcf.ClientError) as ctx:
                qcf.ensure_drive_folder("ck", "AICG")
        self.assertEqual(ctx.exception.code, "mkdir_failed")


class DriveFolderDefaultTests(unittest.TestCase):
    """默认值只能有一个来源，三处引用必须同源，避免再次漂移。"""

    def test_constant_points_under_aicg(self):
        self.assertEqual(qcf.DRIVE_FOLDER_DEFAULT, "AICG/ComfyUI模型转存")

    def test_download_via_client_uses_constant(self):
        default = inspect.signature(qcf.download_via_client).parameters["drive_folder"].default
        self.assertEqual(default, qcf.DRIVE_FOLDER_DEFAULT)

    def test_cli_default_uses_constant(self):
        source = Path(qcf.__file__).read_text(encoding="utf-8")
        self.assertIn('ap.add_argument("--drive-folder", default=DRIVE_FOLDER_DEFAULT)', source)
        self.assertNotIn('default="ComfyUI模型转存"', source)


if __name__ == "__main__":
    unittest.main()
