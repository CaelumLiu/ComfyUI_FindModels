"""1.58.8 护栏：点「定位引用节点」把缩放档位固定到 224%，且不影响其它操作。

为什么锁这些：
1. 224 必须只作用在定位这一条动作上。`focusCanvasNode` 的默认分支（越界才纠正到
   85%）是别的调用方也可能走到的路径，不能被改掉；
2. 档位必须经 `ds.changeScale(2.24, 视口中心)` 落下去：它按 `min/max` 夹取、以视口中心
   重算 offset，并把新值写进 `ds.state` —— 渲染帧的 `computeVisibleArea` 检测到 state 变化
   才触发 `ds.onChanged`，`canvasStore` 靠这个回调刷工具栏百分比。直接写 `ds.scale` 虽然
   也动 state，但不夹取、不重算锚点，受限配置下控件档位会和画布对不上；
3. 已经在目标档位时不要重复 `changeScale`，否则每次连点都白标脏重绘。
"""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def function_body(source: str, name: str) -> str:
    """取 `function name(...)` 的函数体（先跳过参数表的解构大括号，再配平函数体）。"""
    return source[function_source(source, name).index("{"):]


def function_source(source: str, name: str) -> str:
    """取完整的函数声明（含 `function` 关键字、参数表与函数体），可直接放进 node 执行。"""
    match = re.search(rf"(?:async\s+)?function\s+{re.escape(name)}\s*\(", source)
    if not match:
        raise AssertionError(f"web/find_models.js 里找不到函数 {name}")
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
                return source[match.start():index + 1]
    raise AssertionError(f"函数 {name} 的大括号不配平")


class LocateZoomSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (ROOT / "web" / "find_models.js").read_text(encoding="utf-8")

    def test_zoom_constant_is_224(self):
        self.assertRegex(
            self.js, r"const LOCATE_ZOOM_PERCENT = 224;",
            "定位档位固定为 224%，改了这里就等于改了产品行为",
        )

    def test_locate_passes_zoom_percent(self):
        self.assertIn(
            "focusCanvasNode(target, { zoomPercent: LOCATE_ZOOM_PERCENT })", self.js,
            "只有定位这一条要传档位，别的调用点保持不传",
        )
        # 只有一处调用点会带 zoomPercent：多出来就是有别的操作被改了缩放
        self.assertEqual(self.js.count("zoomPercent: LOCATE_ZOOM_PERCENT"), 1)

    def test_zoom_goes_through_change_scale(self):
        body = function_body(self.js, "applyCanvasZoomPercent")
        self.assertIn("ds.changeScale(", body, "必须走官方缩放入口：夹取上下限并以视口中心重算锚点")
        self.assertIn("const ratio = target / 100;", body, "控件显示的是百分比，画布要的是比值")
        self.assertIn("[width * 0.5, height * 0.5]", body, "以视口中心为锚点缩放")

    def test_default_branch_still_clamps_only_when_out_of_range(self):
        """不传 zoomPercent 时行为不变：只在越界时纠正到 85%。"""
        self.assertRegex(
            self.js, r"function focusCanvasNode\(node, \{ zoomPercent = 0 \} = \{\}\)",
            "默认不设档位，其它调用方不受影响",
        )
        body = function_body(self.js, "focusCanvasNode")
        self.assertIn("scale < 0.5 || scale > 1.6", body)
        self.assertIn("applyCanvasZoomPercent(canvas, 85)", body)

    def test_zoom_is_applied_before_centering(self):
        """先定缩放再居中：centerOnNode 用的是当前 scale，顺序反了会偏。"""
        body = function_body(self.js, "focusCanvasNode")
        self.assertLess(
            body.index("applyCanvasZoomPercent(canvas, zoomPercent)"),
            body.index("canvas.centerOnNode(node)"),
            "必须先改缩放，再居中",
        )


@unittest.skipIf(NODE is None, "环境里没有 node，跳过行为测试")
class LocateZoomBehaviourTests(unittest.TestCase):
    """把两个函数体抽出来放进 node 跑，验证真实数值与调用次数。"""

    def run_js(self, script: str) -> dict:
        source = (ROOT / "web" / "find_models.js").read_text(encoding="utf-8")
        zoom = function_source(source, "applyCanvasZoomPercent")
        focus = function_source(source, "focusCanvasNode")
        prelude = """
const calls = [];
const ds = {
  scale: 0.85,
  offset: [0, 0],
  element: { width: 1000, height: 600 },
  changeScale(ratio, center) {
    calls.push([ratio, center]);
    this.scale = ratio;
  },
};
const app = {
  canvas: {
    ds,
    canvas: { width: 1000, height: 600 },
    dpr: 1,
    centerOnNode(node) {
      this.ds.offset = [-node.pos[0], -node.pos[1]];
      this.centered = "yes";
    },
    selectNode() {},
    setDirty() { this.dirty = true; },
  },
};
"""
        epilogue = """
console.log(JSON.stringify({
  scale: ds.scale,
  percent: Math.round(ds.scale * 100),
  calls,
  centered: app.canvas.centered || null,
  dirty: app.canvas.dirty || false,
}));
"""
        program = prelude + zoom + "\n" + focus + "\n" + script + epilogue
        result = subprocess.run(
            [NODE, "-e", program], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
        )
        if result.returncode != 0:
            raise AssertionError(f"node 执行失败：{result.stderr[:600]}")
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_locate_zoom_is_exactly_224_percent(self):
        out = self.run_js(
            "focusCanvasNode({ pos: [10, 20], size: [300, 200], id: 1 },"
            " { zoomPercent: 224 });"
        )
        self.assertEqual(out["scale"], 2.24)
        self.assertEqual(out["percent"], 224, "工具栏百分比应与画布一致")
        self.assertEqual(out["calls"], [[2.24, [500, 300]]], "以视口中心缩放一次")
        self.assertEqual(out["centered"], "yes", "缩放之后仍要居中到目标节点")

    def test_same_zoom_does_not_retrigger(self):
        out = self.run_js(
            "ds.scale = 2.24;"
            "focusCanvasNode({ pos: [0, 0], size: [100, 100], id: 2 },"
            " { zoomPercent: 224 });"
        )
        self.assertEqual(out["scale"], 2.24)
        self.assertEqual(out["calls"], [], "已在目标档位时不应再调 changeScale")

    def test_default_path_keeps_user_zoom(self):
        """不传档位、当前 85% 属于正常范围 → 一点都不该动。"""
        out = self.run_js("focusCanvasNode({ pos: [0, 0], size: [100, 100], id: 3 });")
        self.assertEqual(out["scale"], 0.85)
        self.assertEqual(out["calls"], [])

    def test_default_path_fixes_out_of_range(self):
        out = self.run_js("ds.scale = 0.3; focusCanvasNode({ pos: [0, 0], size: [100, 100], id: 4 });")
        self.assertEqual(out["percent"], 85, "越界才纠正到 85%，这是原有行为")


if __name__ == "__main__":
    unittest.main()
