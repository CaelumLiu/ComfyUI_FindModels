"""ComfyUI 运行环境的最小桩，供各测试文件共用。

为什么要共用：``find_models`` 在 import 时就读取 ``folder_paths`` 模块对象。
若每个测试文件各建一份桩并用 ``sys.modules.setdefault`` 注册，谁先被 import 谁赢；
后导入的文件拿到的是**另一个** module 对象，它对自己那份的 monkeypatch 对
``find_models`` 不可见 —— 表现就是「单独跑全过、整套跑一片红」（1.58.3 实测：
test_client_cookie_sync 抢先注册后，test_download_helpers 的
``test_supports_legacy_comfyui_folder_aliases`` 等 10 项失败）。

``install()`` 幂等：已有桩就原样复用，保证全进程只有一个 ``folder_paths``。
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

CATEGORIES = (
    "checkpoints",
    "loras",
    "vae",
    "controlnet",
    "clip_vision",
    "text_encoders",
    "clip",
    "diffusion_models",
    "unet",
    "upscale_models",
    "embeddings",
    "audio_encoders",
)


class Routes:
    """只实现测试需要的两个装饰器：注册路由即原样返回函数。"""

    def post(self, path):
        return lambda function: function

    def get(self, path):
        return lambda function: function


def install() -> types.ModuleType:
    """安装（或复用）server 与 folder_paths 桩，返回 folder_paths 模块。"""
    existing = sys.modules.get("folder_paths")
    if existing is not None and hasattr(existing, "get_folder_paths"):
        return existing

    server = sys.modules.get("server")
    if server is None:
        server = types.ModuleType("server")
        sys.modules["server"] = server
    if not hasattr(server, "PromptServer"):
        server.PromptServer = types.SimpleNamespace(instance=types.SimpleNamespace(routes=Routes()))

    folder_paths = types.ModuleType("folder_paths")
    folder_paths.get_filename_list = lambda category: []
    folder_paths.get_folder_paths = lambda category: [str(Path.cwd() / "models" / category)]
    folder_paths.filename_list_cache = {}
    folder_paths.models_dir = str(Path.cwd() / "models")
    folder_paths.folder_names_and_paths = {
        category: ([str(Path.cwd() / "models" / category)], set()) for category in CATEGORIES
    }
    sys.modules["folder_paths"] = folder_paths
    return folder_paths
