"""模型识别判据的回归测试。

对应 1.44.0 的三处修复：
1. 控件下拉选项（前端 option_exact）成为第一判据 —— 它就是 ComfyUI 校验组合框时用的那份列表；
2. 「文件在磁盘上、但写法不在选项里」（`\\` 与 `/` 之差）判为「待改指向」，不再当成已就绪；
3. 自定义节点自建目录（seedvr2 / custom_nodes 下的 ckpts 等）不再误报缺失；
另外覆盖旁路 / 静音节点的单独计数，避免「一声不响地漏掉」。
"""

import unittest

from model_finder import analyze, match_reference, Reference, visible_inactive


WINDOWS_LORAS = ["Krea2-功能\\Krea2_Anything2RealCharacters-V3.safetensors"]


def widget(value, **extra):
    return {"name": "lora_name", "value": value, "model_selector": True, **extra}


class OptionEvidenceTests(unittest.TestCase):
    def test_option_membership_wins_over_file_index(self):
        """选项里就有这个写法：节点一定能加载，不该再去翻文件索引。"""
        payload = {"nodes": [{"id": 1, "type": "LoraLoaderModelOnly", "widgets": [widget("a.safetensors", option_exact=True)]}]}
        result = analyze(payload, lambda category: [])
        self.assertEqual(result["models"], [])
        self.assertEqual(result["summary"]["installed"], 1)

    def test_literal_option_is_installed(self):
        payload = {"nodes": [{"id": 1, "type": "LoraLoaderModelOnly",
                              "widgets": [widget(WINDOWS_LORAS[0], option_exact=True)]}]}
        result = analyze(payload, lambda category: WINDOWS_LORAS if category == "loras" else [])
        self.assertEqual(result["summary"]["installed"], 1)

    def test_forward_slash_value_is_adaptable_with_backslash_suggestion(self):
        """用户截图里的案例：值写成 `Krea2-功能/…`，下拉选项是 `Krea2-功能\\…`。"""
        payload = {"nodes": [{"id": 356, "type": "LoraLoaderModelOnly", "widgets": [
            widget("Krea2-功能/Krea2_Anything2RealCharacters-V3.safetensors", option_exact=False),
        ]}]}
        result = analyze(payload, lambda category: WINDOWS_LORAS if category == "loras" else [])
        self.assertEqual(result["summary"]["missing"], 0)
        self.assertEqual(result["summary"]["adaptable"], 1)
        model = result["models"][0]
        self.assertEqual(model["match"]["reason"], "path_spelling")
        # 建议值必须是后端原始写法（反斜杠），否则写回控件仍然不在选项里
        self.assertEqual(model["match"]["name"], WINDOWS_LORAS[0])
        self.assertTrue(model["match"]["auto_apply"])

    def test_option_alt_is_preferred_as_suggestion(self):
        reference = Reference(
            name="Krea2-功能/Krea2_Anything2RealCharacters-V3.safetensors",
            category="loras",
            node_id="356",
            widget="lora_name",
            strict=True,
            option_exact=False,
            option_alt="Krea2-功能\\Krea2_Anything2RealCharacters-V3.safetensors",
        )
        verdict = match_reference(reference, {"loras": WINDOWS_LORAS})
        self.assertEqual(verdict["status"], "adaptable")
        self.assertEqual(verdict["match"]["name"], reference.option_alt)

    def test_option_missing_and_no_file_is_missing(self):
        payload = {"nodes": [{"id": 1, "type": "LoraLoaderModelOnly",
                              "widgets": [widget("H3_Fight_Flow_V1.safetensors", option_exact=False)]}]}
        result = analyze(payload, lambda category: [])
        self.assertEqual(result["summary"]["missing"], 1)
        self.assertIsNone(result["models"][0]["match"])


class SameFileDedupTests(unittest.TestCase):
    """同一文件被多个节点引用时的去重规则。

    一个节点写对了（选项里有），不代表另一个节点写错了也能加载 ——
    ComfyUI 的组合框校验是逐字比对，写错的那一处必须单独提示改成哪种写法。
    """

    def test_wrong_spelling_survives_dedup_when_another_node_is_correct(self):
        payload = {"nodes": [
            {"id": 9001, "type": "LoraLoaderModelOnly", "widgets": [
                widget("Krea2-功能/Krea2_Anything2RealCharacters-V3.safetensors", option_exact=False),
            ]},
            {"id": 9002, "type": "LoraLoaderModelOnly", "widgets": [
                widget(WINDOWS_LORAS[0], option_exact=True),
            ]},
        ]}
        result = analyze(payload, lambda category: WINDOWS_LORAS if category == "loras" else [])
        self.assertEqual(result["summary"]["installed"], 1)
        self.assertEqual(result["summary"]["adaptable"], 1)
        self.assertEqual(result["summary"]["unresolved"], 1)
        self.assertEqual(len(result["models"]), 1)
        model = result["models"][0]
        self.assertEqual(model["match"]["reason"], "path_spelling")
        self.assertEqual([ref["node_id"] for ref in model["referencing_nodes"]], ["9001"])

    def test_same_file_same_problem_is_reported_once(self):
        """两个节点都是同一个文件、同样的问题：只报一条，但引用节点都记上。"""
        value = "Krea2-功能/Krea2_Anything2RealCharacters-V3.safetensors"
        payload = {"nodes": [
            {"id": 1, "type": "LoraLoaderModelOnly", "widgets": [widget(value, option_exact=False)]},
            {"id": 2, "type": "LoraLoaderModelOnly", "widgets": [widget(value, option_exact=False)]},
        ]}
        result = analyze(payload, lambda category: WINDOWS_LORAS if category == "loras" else [])
        self.assertEqual(result["summary"]["adaptable"], 2)
        self.assertEqual(len(result["models"]), 1)
        self.assertEqual(len(result["models"][0]["referencing_nodes"]), 2)


class StaleOptionTests(unittest.TestCase):
    """文件是页面加载之后才下载好的：控件下拉里没有，后端文件列表里有。

    这时判定应为「已就绪」（文件真的在、写法逐字一致），但要额外报 stale_options，
    让前端重载一次节点定义 —— 否则画布控件一直标红、内置「工作流总览」一直报缺失。
    """

    def test_literal_present_in_file_list_but_not_in_stale_options(self):
        payload = {"nodes": [{"id": 47, "type": "VAELoader", "widgets": [
            widget("minimax_music3_dav.safetensors", option_exact=False),
        ]}]}
        files = ["minimax_music3_dav.safetensors"]
        result = analyze(payload, lambda category: files)
        self.assertEqual(result["summary"]["installed"], 1)
        self.assertEqual(result["models"], [])
        self.assertEqual(result["stale_options"], [{
            "node_id": "47", "widget": "lora_name", "name": "minimax_music3_dav.safetensors",
        }])

    def test_fresh_options_report_nothing_stale(self):
        payload = {"nodes": [{"id": 47, "type": "VAELoader", "widgets": [
            widget("minimax_music3_dav.safetensors", option_exact=True),
        ]}]}
        result = analyze(payload, lambda category: ["minimax_music3_dav.safetensors"])
        self.assertEqual(result["summary"]["installed"], 1)
        self.assertEqual(result["stale_options"], [])


class EmbeddedMetadataTests(unittest.TestCase):
    """工作流内嵌元数据（name 必有，directory / url / hash / size 可缺）。"""

    def test_metadata_without_directory_still_reports_and_carries_url(self):
        payload = {
            "models": [{
                "name": "only_name.safetensors",
                "url": "https://example.com/only_name.safetensors",
                "hash": "abcdef",
                "hash_type": "sha256",
                "size": 1234,
            }],
            "nodes": [],
        }
        result = analyze(payload, lambda category: [])
        self.assertEqual(result["summary"]["missing"], 1)
        model = result["models"][0]
        self.assertEqual(model["name"], "only_name.safetensors")
        self.assertEqual(model["source_url"], "https://example.com/only_name.safetensors")
        self.assertEqual(model["source_hash_type"], "sha256")
        self.assertEqual(model["source_size"], 1234)

    def test_metadata_fills_url_on_matching_widget_reference(self):
        payload = {
            "nodes": [{"id": 3, "type": "VAELoader", "widgets": [
                widget("need.safetensors", option_exact=False),
            ]}],
            "models": [{"name": "need.safetensors", "directory": "vae",
                        "url": "https://example.com/need.safetensors"}],
        }
        result = analyze(payload, lambda category: [])
        model = next(item for item in result["models"]
                     if item["name"] == "need.safetensors" and item["node_id"] == "3")
        self.assertEqual(model["source_url"], "https://example.com/need.safetensors")


class ScanExtensionParityTests(unittest.TestCase):
    """扫描扩展名与内置 missingModelScan 的 MODEL_FILE_EXTENSIONS 完全一致。"""

    def test_pkl_and_pt2_are_not_scanned(self):
        for value in ("legacy.pkl", "torchscript.pt2"):
            payload = {"nodes": [{"id": 1, "type": "VAELoader",
                                  "widgets": [widget(value, option_exact=False)]}]}
            result = analyze(payload, lambda category: [])
            self.assertEqual(result["summary"]["references"], 0, value)

    def test_sft_is_scanned(self):
        payload = {"nodes": [{"id": 1, "type": "VAELoader",
                              "widgets": [widget("model.sft", option_exact=False)]}]}
        result = analyze(payload, lambda category: [])
        self.assertEqual(result["summary"]["missing"], 1)


class CustomCategoryTests(unittest.TestCase):
    def test_file_in_custom_node_folder_is_not_reported_missing(self):
        """SeedVR2 的 vae 控件声明在 vae 分类，文件实际在插件自建的 seedvr2 目录里。"""
        payload = {"nodes": [{"id": 122, "type": "SeedVR2LoadVAEModel",
                              "widgets": [{"name": "vae_name", "value": "ema_vae_fp16.safetensors",
                                           "model_selector": True, "option_exact": False}]}]}
        # 生产环境里 registered_categories 就是 folder_paths.folder_names_and_paths 的全部键，
        # 插件自建的目录也在其中；这里按同样方式传入，才能验证「兜底搜索全部目录」。
        result = analyze(
            payload,
            lambda category: ["ema_vae_fp16.safetensors"] if category == "seedvr2" else [],
            registered_categories=("checkpoints", "loras", "vae", "seedvr2"),
        )
        self.assertEqual(result["summary"]["missing"], 0)
        self.assertEqual(result["summary"]["adaptable"], 1)
        self.assertEqual(result["models"][0]["match"]["category"], "seedvr2")
        self.assertEqual(result["models"][0]["match"]["reason"], "category_mismatch")

    def test_nested_custom_node_ckpt_is_not_reported_missing(self):
        """controlnet_aux 把 ckpts 挂在 custom_nodes 分类下，路径是多层嵌套的。"""
        payload = {"nodes": [{"id": 4, "type": "DepthAnythingV2Preprocessor",
                              "widgets": [{"name": "ckpt_name", "value": "depth_anything_v2_vitl.pth",
                                           "model_selector": True}]}]}
        result = analyze(
            payload,
            lambda category: ["comfyui_controlnet_aux\\ckpts\\depth-anything\\depth_anything_v2_vitl.pth"]
            if category == "custom_nodes" else [],
            registered_categories=("checkpoints", "loras", "custom_nodes"),
        )
        self.assertEqual(result["summary"]["missing"], 0)
        self.assertEqual(result["summary"]["adaptable"], 1)

    def test_unknown_category_searches_every_folder(self):
        payload = {"nodes": [{"id": 9, "type": "MysteryLoader",
                              "widgets": [{"name": "weights", "value": "only-here.safetensors",
                                           "model_selector": True}]}]}
        result = analyze(
            payload,
            lambda category: ["only-here.safetensors"] if category == "some_new_folder" else [],
            registered_categories=("some_new_folder",),
        )
        self.assertEqual(result["summary"]["missing"], 0)


class InactiveNodeTests(unittest.TestCase):
    def test_bypassed_node_missing_is_counted_separately(self):
        payload = {"nodes": [
            {"id": 1, "type": "LoraLoaderModelOnly", "active": True,
             "widgets": [widget("active.safetensors", option_exact=False)]},
            {"id": 2, "type": "LoraLoaderModelOnly", "active": False,
             "widgets": [widget("bypassed.safetensors", option_exact=False)]},
        ]}
        result = analyze(payload, lambda category: [])
        self.assertEqual([model["name"] for model in result["models"]], ["active.safetensors"])
        self.assertEqual([model["name"] for model in result["models_inactive"]], ["bypassed.safetensors"])
        self.assertEqual(result["summary"]["inactive_unresolved"], 1)

    def test_inactive_duplicate_is_kept_for_local_match_and_deduped_when_displaying(self):
        """与 active 同名的旁路引用不能在 analyze 阶段提前丢弃：

        active 项被本地匹配移出（自动改指向）后，旁路项就两头都消失 —— 不显示、也不被修复
        （1.58.10 的线上问题：红框里的加载器模型没有识别到）。同名的去重移到扫描输出阶段，
        按最终「缺失列表」做（visible_inactive），仍缺失的同名项只显示一次。
        """
        payload = {"nodes": [
            {"id": 1, "type": "LoraLoaderModelOnly", "active": True,
             "widgets": [widget("same.safetensors", option_exact=False)]},
            {"id": 2, "type": "LoraLoaderModelOnly", "active": False,
             "widgets": [widget("same.safetensors", option_exact=False)]},
        ]}
        result = analyze(payload, lambda category: [])
        self.assertEqual(len(result["models"]), 1)
        # analyze 保留全部 inactive 条目，供本地匹配统一修复
        self.assertEqual([m["name"] for m in result["models_inactive"]], ["same.safetensors"])
        self.assertEqual([m["node_id"] for m in result["models_inactive"][0]["referencing_nodes"]], ["2"])
        # 展示阶段：active 仍缺失时同名旁路条目不重复列；active 被移出后旁路条目要露出来
        self.assertEqual(visible_inactive(result["models"], result["models_inactive"]), [])
        self.assertEqual(
            [m["name"] for m in visible_inactive([], result["models_inactive"])],
            ["same.safetensors"],
        )


class ConnectedWidgetTests(unittest.TestCase):
    def test_connected_widget_value_is_ignored_by_backend(self):
        """前端对已连线控件传 value=null：后端不能把它当成缺失模型。"""
        payload = {"nodes": [{"id": 1, "type": "LoraLoaderModelOnly",
                              "widgets": [{"name": "lora_name", "value": None, "connected": True,
                                           "model_selector": False}]}]}
        result = analyze(payload, lambda category: [])
        self.assertEqual(result["models"], [])


if __name__ == "__main__":
    unittest.main()

class StaleOptionSpellingTests(unittest.TestCase):
    """子目录模型的 stale_options 必须保留反斜杠原样写法。

    前端把它 push 进控件 options.values 后，ComfyUI 按字面比对才会通过；
    回传 normalize 后的 ``Qwen/...`` 会让节点一直标红（2026-12-04 实测）。
    """

    def test_subfolder_literal_keeps_backslash(self):
        literal = "Qwen\\qwen_image_2.1_turbo_int8_convrot.safetensors"
        payload = {"nodes": [{"id": 7, "type": "UNETLoader", "widgets": [
            widget(literal, option_exact=False, name="unet_name"),
        ]}]}
        result = analyze(payload, lambda category: [literal])
        self.assertEqual(result["summary"]["installed"], 1)
        self.assertEqual(result["stale_options"], [{
            "node_id": "7", "widget": "unet_name", "name": literal,
        }])
class RefreshTypeTests(unittest.TestCase):
    """「重新扫描」要按类型重载下拉，后端必须告诉前端哪些类型受影响。

    前端拿 refresh_types 逐个取 /object_info/<Type> 交给 app.reloadNodeDefs()，
    等价于按 F5 但不拉全量。文件是页面加载之后才下好的话，控件下拉里没有它，
    用户连选都选不到，点执行会被前端校验拦下（2026-12-04 的 VAE 案例）。
    """

    def test_installed_reference_reports_its_node_type(self):
        payload = {"nodes": [{"id": 181, "type": "VAELoader", "widgets": [
            widget("qwen_image_2.1_vae_bf16.safetensors", option_exact=False, name="vae_name"),
        ]}]}
        result = analyze(payload, lambda category: ["qwen_image_2.1_vae_bf16.safetensors"])
        self.assertEqual(result["summary"]["installed"], 1)
        self.assertEqual(result["refresh_types"], ["VAELoader"])

    def test_adaptable_reference_is_included_and_deduped(self):
        payload = {"nodes": [
            {"id": 1, "type": "UNETLoader", "widgets": [
                widget("Qwen/x.safetensors", option_exact=False, name="unet_name")]},
            {"id": 2, "type": "UNETLoader", "widgets": [
                widget("Qwen/y.safetensors", option_exact=False, name="unet_name")]},
        ]}
        files = ["Qwen\\x.safetensors", "Qwen\\y.safetensors"]
        result = analyze(payload, lambda category: files)
        self.assertEqual(result["summary"]["adaptable"], 2)
        self.assertEqual(result["refresh_types"], ["UNETLoader"])

    def test_inactive_node_type_is_not_reported(self):
        """旁路 / 静音节点不影响本次运行，不占重载名额。"""
        payload = {"nodes": [{"id": 3, "type": "VAELoader", "active": False, "widgets": [
            widget("m.safetensors", option_exact=False, name="vae_name"),
        ]}]}
        result = analyze(payload, lambda category: ["m.safetensors"])
        self.assertEqual(result["refresh_types"], [])

    def test_no_model_reference_reports_nothing(self):
        payload = {"nodes": [{"id": 4, "type": "KSampler", "widgets": [
            {"name": "seed", "value": 42, "type": "number"},
        ]}]}
        result = analyze(payload, lambda category: [])
        self.assertEqual(result["refresh_types"], [])
