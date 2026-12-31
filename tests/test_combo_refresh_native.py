"""1.58.7 护栏：下拉重载后必须让 ComfyUI 的「缺失模型」账本重算。

背景（2026-12-04 现场）：VAE 文件已下到 `models\\vae\\`，面板「缺失模型 0」，
画布节点却仍是红框。原因是 ComfyUI 自己维护一份 missingModels 账本，
据此给节点打 `node.has_errors`（红框由此而来）；我们换了控件选项，它不重算，
红框就一直挂着。这里锁住三件事，防止以后又把这一步删掉：

1. `reloadComboDefs` 成功重载定义后必须调用 `refreshNativeMissingModels`；
2. 重算只能 `{reloadDefs: false}` —— 绝不退回拉全量 `/object_info`（1.58.2 冻结）；
3. 下载完成即使没有 `node_id`（从模型库发起），也要按文件名反查节点类型重载。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def function_body(source: str, name: str) -> str:
    """取 `function name(...)` / `async function name(...)` 的函数体（按大括号配平）。"""
    match = re.search(rf"(?:async\s+)?function\s+{re.escape(name)}\s*\(", source)
    if not match:
        raise AssertionError(f"web/find_models.js 里找不到函数 {name}")
    # 先跳过参数表（可能含解构的 { ... }），再找函数体
    cursor = match.end()
    depth = 1
    while cursor < len(source) and depth:
        if source[cursor] == "(":
            depth += 1
        elif source[cursor] == ")":
            depth -= 1
        cursor += 1
    start = source.index("{", cursor)
    depth = 0
    for index in range(start, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise AssertionError(f"函数 {name} 的大括号不配平")


class NativeMissingModelRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (ROOT / "web" / "find_models.js").read_text(encoding="utf-8")

    def test_reload_defs_settles_native_missing_models(self):
        body = function_body(self.js, "reloadComboDefs")
        self.assertIn("await app.reloadNodeDefs", body)
        self.assertIn(
            "refreshNativeMissingModels(reason)", body,
            "重载定义后必须重算缺失模型账本，否则节点红框不会撤",
        )
        self.assertLess(
            body.index("await app.reloadNodeDefs"),
            body.index("refreshNativeMissingModels(reason)"),
            "必须先把新定义装上，再让账本按新定义重算",
        )

    def test_native_refresh_never_pulls_full_object_info(self):
        body = function_body(self.js, "refreshNativeMissingModels")
        self.assertIn("app.refreshMissingModels(", body)
        self.assertIn("reloadDefs: false", body, "只能重算账本，不能重载全部节点定义")
        self.assertIn("silent: true", body, "重算不该再弹一次缺失提示")
        for forbidden in ("refreshComboInNodes", "fetchReloadedNodeDefs", "reloadNodeDefs()"):
            self.assertNotIn(
                forbidden, body,
                f"{forbidden} 会拉全量 /object_info，页面会僵住几十秒",
            )

    def test_relink_path_refreshes_native_missing_models(self):
        """本地匹配把控件值改成真实相对路径后，同样要重算缺失模型账本，否则红框不撤。"""
        self.assertIn(".then(async (outcome) => {", self.js)
        self.assertIn('await refreshNativeMissingModels("relink")', self.js)
        self.assertRegex(
            self.js,
            r"if \(outcome\.relinked\) \{\s*(?://[^\r\n]*\n\s*)*await refreshNativeMissingModels\(\"relink\"\);",
            "必须在 relink 成功（outcome.relinked）后、且只重算账本，不拉全量定义",
        )

    def test_adopt_only_path_also_refreshes(self):
        """没有 refreshTypes、只补了值的那条分支同样要重算，否则红框还在。"""
        body = function_body(self.js, "syncCombosWithScan")
        self.assertIn('refreshNativeMissingModels("scan:adopt")', body)

    def test_download_without_node_id_resolves_types_by_filename(self):
        body = function_body(self.js, "refreshNodeCombos")
        self.assertIn("modelNames", body)
        self.assertIn("typesReferencingModels", body)
        resolver = function_body(self.js, "typesReferencingModels")
        self.assertIn("collectGraphNodes", resolver)
        matcher = function_body(self.js, "widgetRefersToModel")
        # 正反斜杠都要能当分隔符：控件里可能写 Qwen\ 或 Qwen/
        self.assertIn(r"split(/[\\/]/)", matcher)

    def test_download_completion_passes_filename_and_node_id(self):
        self.assertRegex(
            self.js,
            r"refreshNodeCombos\(`download: \$\{job\.original\}`,\s*\{[^}]*nodeIds: \[job\.node_id\][^}]*modelNames:",
            "下载完成要同时给 node_id 与文件名：任一为空另一条仍能反查出类型",
        )


if __name__ == "__main__":
    unittest.main()
