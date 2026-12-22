"""Unit tests for comfyui_dispatch (no network, nodes are faked)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "kytran_system_operations", "services"))
import comfyui_dispatch as cd  # noqa: E402


def make_node(**kw):
    defaults = dict(
        name="fake", url="http://fake:8188", online=True,
        vram_total_mb=8192, vram_free_mb=4096,
        gpu_name="fake gpu", tier="base",
        checkpoints=["v1-5-pruned-emaonly.ckpt"], queue_running=0, queue_pending=0,
    )
    defaults.update(kw)
    return cd.ComfyNode(**defaults)


class TierTests(unittest.TestCase):
    def test_vram_tier_boundaries(self):
        self.assertEqual(cd._vram_tier(24576), "high")
        self.assertEqual(cd._vram_tier(12181), "mid")
        self.assertEqual(cd._vram_tier(10240), "mid")
        self.assertEqual(cd._vram_tier(8191), "base")
        self.assertEqual(cd._vram_tier(6144), "base")
        self.assertEqual(cd._vram_tier(4095), "cpu")
        self.assertEqual(cd._vram_tier(0), "cpu")

    def test_features_by_tier(self):
        self.assertIn("sd15_slow", cd.TIER_FEATURES["cpu"])
        self.assertIn("sdxl", cd.TIER_FEATURES["mid"])
        self.assertNotIn("sdxl", cd.TIER_FEATURES["base"])
        self.assertIn("sdxl_single", cd.TIER_FEATURES["base"])

    def test_degraded_variants_satisfy_base_feature(self):
        self.assertTrue(cd._satisfies(cd.TIER_FEATURES["cpu"], "sd15"))
        self.assertTrue(cd._satisfies(cd.TIER_FEATURES["base"], "sdxl"))
        self.assertFalse(cd._satisfies(cd.TIER_FEATURES["base"], "animatediff_sdxl"))

    def test_node_specs_parsing(self):
        with mock.patch.dict(os.environ, {"COMFYUI_NODES": "a@http://x:8188, b@http://y:8188,"}):
            self.assertEqual(cd._node_specs(), [("a", "http://x:8188"), ("b", "http://y:8188")])


class SelectionTests(unittest.TestCase):
    def test_pick_nodes_prefers_least_loaded_then_vram(self):
        nodes = [
            make_node(name="busy", vram_free_mb=9000, queue_running=1),
            make_node(name="free-big", vram_free_mb=8000),
            make_node(name="free-small", vram_free_mb=2000),
            make_node(name="offline", online=False),
        ]
        with mock.patch.object(cd, "inventory", return_value=nodes):
            picked = cd.pick_nodes("image_sd15")
        self.assertEqual([n.name for n in picked], ["free-big", "free-small", "busy"])

    def test_pick_nodes_filters_by_capability(self):
        nodes = [
            make_node(name="low", tier="cpu"),
            make_node(name="mid", tier="mid"),
        ]
        with mock.patch.object(cd, "inventory", return_value=nodes):
            self.assertEqual([n.name for n in cd.pick_nodes("image_sdxl")], ["mid"])

    def test_pick_nodes_filters_by_checkpoint(self):
        nodes = [
            make_node(name="has", checkpoints=["sdxl_turbo.safetensors"]),
            make_node(name="missing", checkpoints=["v1-5-pruned-emaonly.ckpt"]),
        ]
        with mock.patch.object(cd, "inventory", return_value=nodes):
            picked = cd.pick_nodes("image_sd15", checkpoint="sdxl_turbo.safetensors")
        self.assertEqual([n.name for n in picked], ["has"])

    def test_first_checkpoint_prefers_xl(self):
        node = make_node(checkpoints=["v1-5.ckpt", "sd_xl_base_1.0.safetensors"])
        self.assertEqual(node.first_checkpoint(prefer_xl=True), "sd_xl_base_1.0.safetensors")
        self.assertEqual(node.first_checkpoint(prefer_xl=False), "v1-5.ckpt")


class WorkflowTests(unittest.TestCase):
    def test_build_txt2img_structure(self):
        wf = cd.build_txt2img("ckpt.ckpt", "a cat", "ugly", 512, 640, 12, 6.5, 42)
        self.assertEqual(wf["1"]["class_type"], "CheckpointLoaderSimple")
        self.assertEqual(wf["1"]["inputs"]["ckpt_name"], "ckpt.ckpt")
        self.assertEqual(wf["2"]["inputs"]["text"], "a cat")
        self.assertEqual(wf["3"]["inputs"]["text"], "ugly")
        self.assertEqual(wf["4"]["inputs"]["width"], 512)
        self.assertEqual(wf["4"]["inputs"]["height"], 640)
        self.assertEqual(wf["5"]["inputs"]["steps"], 12)
        self.assertEqual(wf["5"]["inputs"]["cfg"], 6.5)
        self.assertEqual(wf["5"]["inputs"]["seed"], 42)
        self.assertEqual(wf["7"]["class_type"], "SaveImage")
        # graph wiring
        self.assertEqual(wf["6"]["inputs"]["samples"], ["5", 0])
        self.assertEqual(wf["5"]["inputs"]["latent_image"], ["4", 0])


class DispatchTests(unittest.TestCase):
    def test_no_capable_node(self):
        with mock.patch.object(cd, "inventory", return_value=[]):
            result = cd.dispatch("x")
        self.assertFalse(result["ok"])
        self.assertIn("no online node", result["error"])

    def test_fallback_to_second_node(self):
        n1 = make_node(name="n1")
        n2 = make_node(name="n2", vram_free_mb=1000)
        with mock.patch.object(cd, "inventory", return_value=[n1, n2]), \
             mock.patch.object(cd, "_submit", side_effect=[None, "pid-2"]), \
             mock.patch.object(cd, "_wait", return_value=[{"filename": "i.png"}]), \
             mock.patch.object(cd, "_download", return_value="/out/i.png"):
            result = cd.dispatch("x", out_dir="/out")
        self.assertTrue(result["ok"])
        self.assertEqual(result["node"], "n2")
        self.assertEqual(len(result["attempts"]), 2)

    def test_timeout_then_third_node(self):
        nodes = [make_node(name=f"n{i}") for i in range(3)]
        with mock.patch.object(cd, "inventory", return_value=nodes), \
             mock.patch.object(cd, "_submit", return_value="pid"), \
             mock.patch.object(cd, "_wait", side_effect=[None, None, [{"filename": "i.png"}]]), \
             mock.patch.object(cd, "_download", return_value="/out/i.png"):
            result = cd.dispatch("x", out_dir="/out")
        self.assertTrue(result["ok"])
        self.assertEqual(result["node"], "n2")

    def test_all_fail(self):
        nodes = [make_node(name="n1")]
        with mock.patch.object(cd, "inventory", return_value=nodes), \
             mock.patch.object(cd, "_submit", return_value=None):
            result = cd.dispatch("x")
        self.assertFalse(result["ok"])
        self.assertTrue(result["error"])


if __name__ == "__main__":
    unittest.main()
