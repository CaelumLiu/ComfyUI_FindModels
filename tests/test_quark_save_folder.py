"""转存目标目录的回归测试（1.58.6）。

线上事实（2026-12-04）：模型确实转存了，但落在网盘根目录的「来自：分享」里，
`AICG/ComfyUI模型转存` 一直是空的。根因是保存请求把目标目录写成了
`to_pdir_fid_id`，而夸克 `/share/sharepage/save` 只认 `to_pdir_fid`，服务端直接
忽略该字段，按默认位置落盘。

这里锁三件事：
1. 请求体必须用 `to_pdir_fid`，且不能再出现 `to_pdir_fid_id`；
2. 服务端仍存到别处时，要主动 move 回目标目录，并以目标目录的实际列表为准；
3. move 也失败时必须报错，不能返回「已转存」让上层以为放对了位置。
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))

import quark_client_fetch as qcf  # noqa: E402

TARGET = "target-fid"
SHARE_DEFAULT = "from-share-fid"
FILE_FID = "saved-fid"


class FakeDrive:
    """按调用顺序记录 body，并按端点返回预设响应。"""

    def __init__(self, *, landed_fid: str = TARGET, move_code: int = 0, listing_fid: str = TARGET):
        self.landed_fid = landed_fid
        self.move_code = move_code
        self.listing_fid = listing_fid
        self.bodies: list[dict] = []
        self.moves: list[dict] = []

    def __call__(self, method, path, cookie, body=None, params=None, timeout=None):
        if path == "/share/sharepage/save":
            self.bodies.append(body or {})
            return {"code": 0, "data": {"task_id": "task-1"}}
        if path == "/task":
            return {
                "code": 0,
                "data": {
                    "status": 2,
                    "save_as": {
                        "save_as_top_fids": [FILE_FID],
                        "to_pdir_fid": self.landed_fid,
                    },
                },
            }
        if path == "/file/move":
            self.moves.append(body or {})
            return {"code": self.move_code, "data": {}}
        if path == "/file/sort":
            return {
                "code": 0,
                "data": {
                    "list": [{
                        "fid": FILE_FID,
                        "file_name": "qwen_image_2.1_vae_bf16.safetensors",
                        "size": 675509688,
                        "dir_fid": self.listing_fid,
                    }],
                },
            }
        raise AssertionError(f"未预期的端点 {path}")


def hit() -> dict:
    return {"fid": "share-file-fid", "fid_token": "token", "share_id": "share-id", "stoken": "stoken"}


def run(fake: FakeDrive) -> dict:
    with patch.object(qcf, "drive_api", fake), patch.object(qcf.time, "sleep", lambda _seconds: None):
        return qcf.save_share_file("cookie", hit(), TARGET)


class SaveToTargetFolderTests(unittest.TestCase):
    def test_request_uses_to_pdir_fid(self):
        fake = FakeDrive()
        result = run(fake)
        body = fake.bodies[0]
        self.assertEqual(body["to_pdir_fid"], TARGET)
        self.assertNotIn("to_pdir_fid_id", body)
        self.assertEqual(result["cloud_dir_fid"], TARGET)
        self.assertEqual(fake.moves, [])

    def test_moves_file_back_when_server_lands_in_from_share(self):
        """服务端改存到「来自：分享」时，必须挪回目标目录再汇报成功。"""
        fake = FakeDrive(landed_fid=SHARE_DEFAULT)
        result = run(fake)
        self.assertEqual(len(fake.moves), 1)
        self.assertEqual(fake.moves[0]["to_pdir_fid"], TARGET)
        self.assertEqual(fake.moves[0]["filelist"], [FILE_FID])
        self.assertEqual(fake.moves[0]["pdir_fid"], SHARE_DEFAULT)
        self.assertEqual(result["cloud_dir_fid"], TARGET)

    def test_reports_error_when_move_fails(self):
        fake = FakeDrive(landed_fid=SHARE_DEFAULT, move_code=23000)
        with self.assertRaises(qcf.ClientError) as caught:
            run(fake)
        self.assertEqual(caught.exception.code, "save_wrong_folder")

    def test_reports_error_when_target_listing_lacks_file(self):
        """目标目录里查不到该文件时不能冒充成功。"""
        fake = FakeDrive()
        fake_listing = {"code": 0, "data": {"list": []}}

        def drive_api(method, path, cookie, body=None, params=None, timeout=None):
            if path == "/file/sort":
                return fake_listing
            return fake(method, path, cookie, body=body, params=params)

        with patch.object(qcf, "drive_api", drive_api), patch.object(qcf.time, "sleep", lambda _s: None):
            with self.assertRaises(qcf.ClientError) as caught:
                qcf.save_share_file("cookie", hit(), TARGET)
        self.assertEqual(caught.exception.code, "save_verify_failed")

    def test_move_exception_does_not_break_save(self):
        """move 抛异常时（夸克对「来自：分享」里的文件回 HTTP 400）要收敛成可读错误。"""

        class RaisingDrive(FakeDrive):
            def __call__(self, method, path, cookie, body=None, params=None, timeout=None):
                if path == "/file/move":
                    raise RuntimeError("HTTP Error 400: Bad Request")
                return super().__call__(method, path, cookie, body=body, params=params)

        with self.assertRaises(qcf.ClientError) as caught:
            run(RaisingDrive(landed_fid=SHARE_DEFAULT))
        self.assertEqual(caught.exception.code, "save_wrong_folder")


if __name__ == "__main__":
    unittest.main()
