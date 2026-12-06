"""端到端流程测试: 图片 -> 3MF + 三种预览。"""

from __future__ import annotations

import os
import unittest

import numpy as np
from PIL import Image, ImageChops

from lithophane import image_ops, pipeline, preview, threemf
from lithophane.params import default_params
from tests import _helpers


def _fast_params(mode: str):
    return default_params().copy(output_mode=mode, px_per_mm=1.0, width_mm=60, height_mm=60)


class TestPrepare(unittest.TestCase):
    def setUp(self):
        self.lum = _helpers.load_lum(_helpers.make_test_image(300, 300, "mixed"))

    def test_three_modes(self):
        for mode in ("flat", "curved", "circular", "cylinder"):
            res = pipeline.prepare(self.lum, _fast_params(mode), need_mesh=True)
            self.assertIsNotNone(res.mesh)
            self.assertGreater(res.mesh.n_tris, 0)
            self.assertEqual(res.mesh.meta["mode"], "circular" if mode == "circular" else mode)
            self.assertGreaterEqual(res.thickness.min(), _fast_params(mode).min_thickness - 1e-5)
            self.assertLessEqual(res.thickness.max(), _fast_params(mode).max_thickness + 1e-5)
            # 测试用 ppm=1.0 很低, 会触发"原图分辨率高于细节密度"的合理提示, 这里只关心其它警告
            hard = [w for w in res.warnings if "原图分辨率" not in w]
            self.assertEqual(hard, [], f"{mode} 不应有警告: {hard}")

    def test_thickness_range_exact(self):
        res = pipeline.prepare(self.lum, _fast_params("flat"), need_mesh=False)
        self.assertAlmostEqual(float(res.thickness.min()), 0.8, places=4)
        self.assertAlmostEqual(float(res.thickness.max()), 3.0, places=4)

    def test_no_mesh_when_not_needed(self):
        res = pipeline.prepare(self.lum, _fast_params("flat"), need_mesh=False)
        self.assertIsNone(res.mesh)

    def test_cap_reduces_grid(self):
        full = pipeline.prepare(self.lum, _fast_params("flat"), need_mesh=True)
        small = pipeline.prepare(self.lum, _fast_params("flat"), cap=40, need_mesh=True)
        self.assertLess(small.mesh.n_tris, full.mesh.n_tris)
        self.assertLessEqual(max(small.plan.rows, small.plan.cols), 40)

    def test_stats_keys(self):
        res = pipeline.prepare(self.lum, _fast_params("flat"), need_mesh=True)
        st = res.stats()
        for key in ("mode", "grid", "tris", "verts", "size_x", "size_y", "size_z",
                    "thickness_mm", "volume"):
            self.assertIn(key, st)


class TestPreviews(unittest.TestCase):
    def setUp(self):
        self.lum = _helpers.load_lum(_helpers.make_test_image(240, 240, "mixed"))

    def test_all_modes_produce_images(self):
        for mode in ("flat", "circular", "cylinder"):
            for pm in pipeline.PREVIEW_MODES:
                img = pipeline.preview_for(self.lum, _fast_params(mode), pm, size=320)
                self.assertIsInstance(img, Image.Image)
                self.assertEqual(img.size, (320, 320))
                arr = np.asarray(img.convert("L"), dtype=np.float32)
                self.assertGreater(arr.std(), 3.0, f"{mode}/{pm} 预览几乎空白")

    def test_previews_differ(self):
        base = pipeline.preview_for(self.lum, _fast_params("flat"), "solid", size=240)
        for pm in ("flat", "backlight"):
            other = pipeline.preview_for(self.lum, _fast_params("flat"), pm, size=240)
            diff = ImageChops.difference(base.convert("L"), other.convert("L"))
            self.assertGreater(np.asarray(diff).mean(), 3.0)

    def test_preview_size_parameter(self):
        for size in (200, 512):
            img = pipeline.preview_for(self.lum, _fast_params("flat"), "backlight", size=size)
            self.assertEqual(img.size, (size, size))

    def test_circular_preview_corners_are_background(self):
        img = pipeline.preview_for(self.lum, _fast_params("circular"), "backlight", size=300)
        arr = np.asarray(img.convert("L"))
        self.assertLess(int(arr[2, 2]), 40, "圆盘预览的角落应是背景")
        self.assertGreater(int(arr[150, 150]), 60, "圆盘中心应该有内容")

    def test_unknown_mode(self):
        res = pipeline.prepare(self.lum, _fast_params("flat"), need_mesh=False)
        with self.assertRaises(ValueError):
            pipeline.render_preview(res, "hologram")

    def test_solid_preview_needs_no_mesh(self):
        """立体预览现在是逐像素连续着色, 不再需要网格。"""
        res = pipeline.prepare(self.lum, _fast_params("flat"), need_mesh=False)
        img = pipeline.render_preview(res, "solid")
        self.assertEqual(img.size, (560, 560))

    def test_relief_is_continuous_not_faceted(self):
        """连续曲面: 平滑的高度场上不应该出现"一格一格"的台阶。

        (旧的多面体渲染每个三角面一个颜色, 相邻像素会出现明显跳变)
        """
        rows, cols = 400, 400
        ramp = np.tile(np.linspace(0.15, 0.85, cols, dtype=np.float32), (rows, 1))
        p = _fast_params("flat").copy(width_mm=100, height_mm=100, px_per_mm=4)
        res = pipeline.prepare(ramp, p, need_mesh=False)
        img = preview.render_relief(res.thickness, res.plan, size=400)
        arr = np.asarray(img.convert("L"), dtype=np.float64)
        row = arr[200, :]
        step = np.abs(np.diff(row, 2))          # 二阶差分: 多面体棱面会在每个面边界跳一下
        # 只有轮廓/背景交界处才允许出现跳变, 面内必须连续
        self.assertLess(float((step > 8).mean()), 0.02,
                        f"画面出现大面积台阶, 不连续像素占比 {(step > 8).mean():.1%}")


class TestGenerate(unittest.TestCase):
    def test_full_generate(self):
        img = _helpers.make_test_image(200, 200, "mixed")
        out = _helpers.artifact_path("gen_flat.3mf")
        pdir = _helpers.artifact_path("gen_previews")
        summary = pipeline.generate(img, _fast_params("flat"), out_path=out,
                                    preview_dir=pdir, preview_size=280)
        self.assertTrue(summary["ok"], summary["warnings"])
        self.assertTrue(os.path.exists(out))
        rep = threemf.validate_3mf(out)
        self.assertTrue(rep["ok"], rep["issues"])
        for mode in pipeline.PREVIEW_MODES:
            self.assertTrue(os.path.exists(summary["previews"][mode]))

    def test_generate_all_modes(self):
        img = _helpers.make_test_image(160, 160, "mixed")
        for mode in ("flat", "curved", "circular"):
            out = _helpers.artifact_path(f"gen_{mode}.3mf")
            summary = pipeline.generate(img, _fast_params(mode), out_path=out)
            self.assertTrue(summary["ok"], f"{mode}: {summary['warnings']}")
            self.assertTrue(threemf.validate_3mf(out)["ok"])


class TestEdgeCases(unittest.TestCase):
    def test_tiny_image(self):
        path = _helpers.artifact_path("tiny.png")
        Image.new("L", (2, 2), 128).save(path)
        lum = image_ops.load_luminance(path)
        res = pipeline.prepare(lum, _fast_params("flat"), need_mesh=True)
        self.assertGreater(res.mesh.n_tris, 0)
        self.assertEqual(res.warnings, [])

    def test_wide_strip_image(self):
        path = _helpers.artifact_path("strip.png")
        arr = np.tile(np.linspace(0, 255, 600, dtype=np.uint8), (3, 1))
        Image.fromarray(arr, "L").save(path)
        lum = image_ops.load_luminance(path)
        p = _fast_params("curved").copy(width_mm=120, height_mm=20)
        res = pipeline.prepare(lum, p, need_mesh=True)
        self.assertGreater(res.mesh.n_tris, 0)
        # 这里只关心"没有意外警告": 分辨率提示和比例不匹配提示都是刻意设计的
        self.assertEqual([w for w in res.warnings if "原图分辨率" not in w and "比例" not in w], [])

    def test_aspect_mismatch_warns_about_cropping(self):
        """图片比例和模型比例不一致时, 必须提示会裁掉 / 留白多少。"""
        path = _helpers.artifact_path("wide_ratio.png")
        Image.new("L", (300, 100), 128).save(path)          # 3:1
        lum = image_ops.load_luminance(path)
        cover = _fast_params("flat").copy(width_mm=60, height_mm=60, fit_mode="cover")
        res = pipeline.prepare(lum, cover, need_mesh=False)
        msg = " ".join(w for w in res.warnings if "比例" in w)
        self.assertIn("裁掉", msg)
        self.assertIn("67%", msg)                           # 1 - 1/3 = 66.7%
        contain = cover.copy(fit_mode="contain")
        res2 = pipeline.prepare(lum, contain, need_mesh=False)
        self.assertTrue(any("空白边" in w for w in res2.warnings), res2.warnings)
        # 拉伸模式无所谓比例, 不该提示
        stretch = cover.copy(fit_mode="stretch")
        res3 = pipeline.prepare(lum, stretch, need_mesh=False)
        self.assertFalse(any("比例" in w for w in res3.warnings), res3.warnings)

    def test_auto_fit_size_removes_crop_warning(self):
        """按原图比例自动匹配尺寸后, 既没有裁切也不该再有提示。"""
        from lithophane.params import auto_fit_size
        path = _helpers.artifact_path("wide_ratio2.png")
        Image.new("L", (300, 100), 128).save(path)
        lum = image_ops.load_luminance(path)
        p = _fast_params("flat").copy(width_mm=60, height_mm=60, fit_mode="cover")
        fitted = auto_fit_size(300, 100, p)
        self.assertAlmostEqual(fitted[0] / fitted[1], 3.0, places=1)
        res = pipeline.prepare(lum, p.copy(width_mm=fitted[0], height_mm=fitted[1]),
                               need_mesh=False)
        self.assertFalse(any("比例" in w for w in res.warnings), res.warnings)

    def test_flat_white_image(self):
        path = _helpers.artifact_path("white.png")
        Image.new("L", (64, 64), 255).save(path)
        lum = image_ops.load_luminance(path)
        res = pipeline.prepare(lum, _fast_params("circular"), need_mesh=True)
        self.assertGreater(res.mesh.n_tris, 0)
        self.assertEqual(res.warnings, [])

    def test_black_image(self):
        path = _helpers.artifact_path("black.png")
        Image.new("L", (64, 64), 0).save(path)
        lum = image_ops.load_luminance(path)
        res = pipeline.prepare(lum, _fast_params("flat"), need_mesh=True)
        self.assertEqual(res.warnings, [])

    def test_high_detail_is_capped(self):
        lum = np.random.default_rng(0).random((3000, 3000)).astype(np.float32)
        p = _fast_params("flat").copy(px_per_mm=8.0, width_mm=200, height_mm=200,
                                      max_triangles=20000)
        res = pipeline.prepare(lum, p, need_mesh=True)
        self.assertLessEqual(res.mesh.n_tris, 40000)

    def test_warnings_for_bad_params(self):
        lum = np.full((64, 64), 0.5, dtype=np.float32)
        p = _fast_params("flat").copy(min_thickness=1.0, max_thickness=1.02)
        res = pipeline.prepare(lum, p, need_mesh=False)
        self.assertTrue(any("厚度" in w for w in res.warnings))


class TestCropRegion(unittest.TestCase):
    """选区(局部放大): 只有选中的那一块参与计算, 比例按选区算。"""

    def setUp(self):
        self.lum = np.zeros((200, 200), dtype=np.float32)
        self.lum[100:, :] = 1.0         # 画面上面一半是白色(最薄)

    def _p(self):
        return default_params().copy(output_mode="flat", px_per_mm=1.0,
                                     width_mm=100, height_mm=100)

    def test_only_selected_region_is_used(self):
        p = self._p().copy(fit_mode="stretch")     # 拉伸: 选区铺满整个网格, 不含留白
        top = pipeline.prepare(self.lum, p, need_mesh=False, crop=(0.0, 0.0, 1.0, 0.5))
        self.assertAlmostEqual(float(top.thickness.mean()), p.min_thickness, places=3)
        bottom = pipeline.prepare(self.lum, p, need_mesh=False, crop=(0.0, 0.5, 1.0, 0.5))
        self.assertAlmostEqual(float(bottom.thickness.mean()), p.max_thickness, places=3)
        full = pipeline.prepare(self.lum, p, need_mesh=False)
        self.assertAlmostEqual(float(full.thickness.mean()),
                               (p.min_thickness + p.max_thickness) / 2.0, places=2)

    def test_crop_aspect_drives_warning(self):
        """4:1 的图里裁出一个正方形 -> 不该再提示"留白/裁切"。"""
        lum = np.zeros((50, 200), dtype=np.float32)
        p = self._p().copy(width_mm=80, height_mm=80)
        cropped = pipeline.prepare(lum, p, need_mesh=False, crop=(0.0, 0.5, 0.25, 1.0))
        self.assertFalse(any("比例" in w for w in cropped.warnings), cropped.warnings)
        whole = pipeline.prepare(lum, p, need_mesh=False)
        self.assertTrue(any("比例" in w for w in whole.warnings), whole.warnings)

    def test_preview_uses_crop(self):
        p = self._p().copy(px_per_mm=2.0, fit_mode="stretch")
        thin = pipeline.preview_for(self.lum, p, "backlight", size=200,
                                    crop=(0.0, 0.0, 1.0, 0.5))     # 白色 -> 最薄 -> 最亮
        thick = pipeline.preview_for(self.lum, p, "backlight", size=200,
                                     crop=(0.0, 0.5, 1.0, 0.5))    # 黑色 -> 最厚 -> 最暗
        self.assertEqual(thin.size, (200, 200))
        self.assertGreater(float(np.asarray(thin.convert("L")).mean()),
                           float(np.asarray(thick.convert("L")).mean()) + 8.0)

    def test_generate_with_crop(self):
        img = _helpers.make_test_image(400, 200, "mixed")
        out = _helpers.artifact_path("gen_crop.3mf")
        p = self._p()
        summary = pipeline.generate(img, p, out_path=out, crop=(0.0, 0.0, 0.5, 1.0))
        self.assertTrue(summary["ok"], summary["warnings"])
        st = summary["stats"]
        self.assertAlmostEqual(st["size_x"], 100.0, delta=0.6)
        self.assertAlmostEqual(st["size_y"], 100.0, delta=0.6)
        self.assertTrue(threemf.validate_3mf(out)["ok"])


if __name__ == "__main__":
    unittest.main()
