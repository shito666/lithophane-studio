"""参数规格 / 还原 / 一键最佳匹配 测试。"""

from __future__ import annotations

import unittest
from dataclasses import fields

import numpy as np

from lithophane import image_ops, params as P
from tests import _helpers


class TestSpecConsistency(unittest.TestCase):
    def test_spec_matches_dataclass(self):
        spec_keys = [s["key"] for s in P.PARAM_SPECS]
        field_names = [f.name for f in fields(P.Params)]
        self.assertEqual(sorted(spec_keys), sorted(field_names),
                         "参数表与 Params 数据类必须一一对应")
        self.assertEqual(len(spec_keys), len(set(spec_keys)), "参数 key 不能重复")

    def test_defaults_match(self):
        for spec in P.PARAM_SPECS:
            self.assertEqual(getattr(P.DEFAULT_PARAMS, spec["key"]), spec["default"],
                             f"{spec['key']} 的默认值与规格表不一致")

    def test_spec_fields_valid(self):
        for spec in P.PARAM_SPECS:
            self.assertIn(spec["kind"], ("float", "int", "bool", "choice", "str"))
            self.assertTrue(spec.get("label"))
            if spec["kind"] in ("float", "int"):
                self.assertIn("min", spec)
                self.assertIn("max", spec)
                self.assertLess(spec["min"], spec["max"])
                self.assertGreaterEqual(spec["default"], spec["min"])
                self.assertLessEqual(spec["default"], spec["max"])
            if spec["kind"] == "choice":
                values = [v for v, _t in spec["choices"]]
                self.assertIn(spec["default"], values)

    def test_basic_and_advanced_both_exist(self):
        basic = [s for s in P.PARAM_SPECS if not s.get("advanced")]
        advanced = [s for s in P.PARAM_SPECS if s.get("advanced")]
        self.assertGreaterEqual(len(basic), 6)
        self.assertGreaterEqual(len(advanced), 10)

    def test_required_controls_exist(self):
        keys = {s["key"] for s in P.PARAM_SPECS}
        for key in ("output_mode", "min_thickness", "max_thickness", "px_per_mm",
                    "invert", "curve_radius_mm", "hole_mm", "mesh_precision"):
            self.assertIn(key, keys)


class TestResetAndOverride(unittest.TestCase):
    def test_reset(self):
        p = P.default_params().copy(min_thickness=1.5, output_mode="circular")
        self.assertEqual(P.reset_params(), P.default_params())
        self.assertEqual(P.reset_params().as_dict(), P.DEFAULT_PARAMS.as_dict())
        self.assertNotEqual(p.as_dict(), P.reset_params().as_dict())

    def test_override_types(self):
        p = P.apply_overrides(P.default_params(), {
            "min_thickness": "1.2", "px_per_mm": 4, "invert": "true",
            "output_mode": "curved", "title": 123, "mesh_precision": 5.6,
        })
        self.assertAlmostEqual(p.min_thickness, 1.2)
        self.assertEqual(p.px_per_mm, 4.0)
        self.assertTrue(p.invert)
        self.assertEqual(p.output_mode, "curved")
        self.assertEqual(p.title, "123")
        self.assertEqual(p.mesh_precision, 6)      # round(5.6)

    def test_override_clamp(self):
        p = P.apply_overrides(P.default_params(), {"px_per_mm": 999, "gamma": -5})
        self.assertEqual(p.px_per_mm, P.SPEC_BY_KEY["px_per_mm"]["max"])
        self.assertEqual(p.gamma, 0.2)

    def test_override_unknown_key(self):
        with self.assertRaises(KeyError):
            P.apply_overrides(P.default_params(), {"nope": 1})

    def test_override_bad_choice(self):
        with self.assertRaises(ValueError):
            P.apply_overrides(P.default_params(), {"output_mode": "sphere"})


class TestNormalizeAndValidate(unittest.TestCase):
    def test_swap_thickness(self):
        p = P.normalize_params(P.default_params().copy(min_thickness=3.0, max_thickness=1.0))
        self.assertLess(p.min_thickness, p.max_thickness)

    def test_hole_clamped(self):
        p = P.normalize_params(P.default_params().copy(output_mode="circular",
                                                       width_mm=100, hole_mm=99))
        self.assertLess(p.hole_mm, 100)

    def test_validate_warnings(self):
        self.assertTrue(P.validate_params(P.default_params().copy(min_thickness=3.0,
                                                                 max_thickness=1.0)))
        self.assertTrue(P.validate_params(P.default_params().copy(min_thickness=1.0,
                                                                 max_thickness=1.02)))
        self.assertEqual(P.validate_params(P.default_params()), [])

    def test_label_texts(self):
        p = P.default_params().copy(output_mode="curved", min_thickness=0.9)
        self.assertEqual(p.label("output_mode"), "曲面")
        self.assertIn("0.9", p.label("min_thickness"))


class TestBestFit(unittest.TestCase):
    def _stats(self, lum):
        return image_ops.analyze(lum)

    def test_square_image_picks_circular(self):
        lum = np.random.default_rng(0).random((200, 200)).astype(np.float32)
        p, reasons = P.best_fit_params(self._stats(lum))
        self.assertEqual(p.output_mode, "circular")
        self.assertEqual(p.width_mm, p.height_mm)
        self.assertTrue(reasons)

    def test_wide_image_picks_curved(self):
        lum = np.random.default_rng(0).random((100, 400)).astype(np.float32)
        p, reasons = P.best_fit_params(self._stats(lum))
        self.assertEqual(p.output_mode, "curved")
        self.assertGreater(p.curve_radius_mm, 0)

    def test_portrait_image_picks_flat(self):
        lum = np.random.default_rng(0).random((260, 200)).astype(np.float32)
        p, _ = P.best_fit_params(self._stats(lum))
        self.assertEqual(p.output_mode, "flat")

    def test_reasonable_ranges(self):
        for shape in ((200, 200), (100, 400), (300, 200), (60, 60)):
            lum = np.random.default_rng(1).random(shape).astype(np.float32)
            p, reasons = P.best_fit_params(self._stats(lum))
            self.assertLess(p.min_thickness, p.max_thickness)
            self.assertGreaterEqual(p.min_thickness, 0.5)
            self.assertLessEqual(p.max_thickness, 5.0)
            self.assertGreaterEqual(p.px_per_mm, 0.75)
            self.assertLessEqual(p.px_per_mm, 6.0)
            self.assertGreaterEqual(p.gamma, 0.7)
            self.assertLessEqual(p.gamma, 1.6)
            self.assertTrue(reasons)
            # 采样规模不能超过最大三角面数
            n_side = max(p.width_mm, p.height_mm) * p.px_per_mm
            self.assertLessEqual(4 * n_side * n_side, p.max_triangles * 1.35)

    def test_dark_image_gets_positive_brightness(self):
        lum = np.full((120, 120), 0.15, dtype=np.float32)
        p, reasons = P.best_fit_params(self._stats(lum))
        self.assertGreater(p.brightness, 0)
        self.assertTrue(any("偏暗" in r for r in reasons))

    def test_bright_image_gets_negative_brightness(self):
        lum = np.full((120, 120), 0.9, dtype=np.float32)
        p, _ = P.best_fit_params(self._stats(lum))
        self.assertLess(p.brightness, 0)

    def test_low_contrast_widens_range(self):
        low = np.full((160, 160), 0.5, dtype=np.float32)
        low += np.random.default_rng(2).normal(0, 0.02, low.shape)
        p_low, _ = P.best_fit_params(self._stats(np.clip(low, 0, 1).astype(np.float32)))
        high = (np.random.default_rng(3).random((160, 160)) > 0.5).astype(np.float32)
        p_high, _ = P.best_fit_params(self._stats(high))
        self.assertGreater(p_low.max_thickness - p_low.min_thickness,
                           p_high.max_thickness - p_high.min_thickness)

    def test_real_image(self):
        lum = _helpers.load_lum(_helpers.make_test_image(400, 300, "mixed"))
        p, reasons = P.best_fit_params(self._stats(lum))
        self.assertEqual(p.output_mode, "flat")
        self.assertTrue(all(isinstance(r, str) and r for r in reasons))


class TestSizeAutoFit(unittest.TestCase):
    """导入图片时的尺寸自动匹配 + 顶部滑条的等比缩放。"""

    def test_fit_keeps_aspect(self):
        self.assertEqual(P.fit_size_to_aspect(1.5, 100.0, "flat"), (100.0, 66.7))
        self.assertEqual(P.fit_size_to_aspect(2 / 3, 100.0, "flat"), (66.7, 100.0))
        self.assertEqual(P.fit_size_to_aspect(1.0, 100.0, "flat"), (100.0, 100.0))

    def test_circular_is_always_square(self):
        self.assertEqual(P.fit_size_to_aspect(2.0, 120.0, "circular"), (120.0, 120.0))

    def test_clamped_to_spec_range(self):
        lo = P.SPEC_BY_KEY["width_mm"]["min"]
        hi = P.SPEC_BY_KEY["width_mm"]["max"]
        w, h = P.fit_size_to_aspect(1.0, 99999.0)
        self.assertEqual((w, h), (hi, hi))
        w, h = P.fit_size_to_aspect(1.0, 0.0)
        self.assertEqual((w, h), (lo, lo))

    def test_bad_aspect_falls_back_to_square(self):
        for bad in (0, -3, float("nan"), None, "abc"):
            self.assertEqual(P.fit_size_to_aspect(bad, 80.0), (80.0, 80.0))
        self.assertEqual(P.aspect_of(0, 10), 1.0)
        self.assertEqual(P.aspect_of(float("nan"), 10), 1.0)

    def test_auto_fit_keeps_long_edge(self):
        base = P.default_params().copy(width_mm=200, height_mm=100)
        w, h = P.auto_fit_size(1600, 900, base)          # 16:9 的图片
        self.assertAlmostEqual(max(w, h), 200.0, places=1)
        self.assertAlmostEqual(w / h, 16 / 9, places=2)

    def test_auto_fit_default(self):
        self.assertEqual(P.auto_fit_size(600, 300, P.default_params()), (100.0, 50.0))

    def test_scaled_size_is_proportional(self):
        base = P.auto_fit_size(600, 300, P.default_params())
        self.assertEqual(base, (100.0, 50.0))
        for long_mm in (40.0, 150.0, 260.0):
            w, h = P.scaled_size(base[0], base[1], long_mm)
            self.assertAlmostEqual(w / h, 2.0, places=2, msg=f"长边 {long_mm} 时比例被破坏")
            self.assertAlmostEqual(max(w, h), long_mm, places=1)

    def test_scaled_size_clamps_to_spec(self):
        hi = P.SPEC_BY_KEY["width_mm"]["max"]
        lo = P.SPEC_BY_KEY["width_mm"]["min"]
        self.assertEqual(P.scaled_size(100, 100, 99999), (hi, hi))
        self.assertEqual(P.scaled_size(100, 100, -5), (lo, lo))
        # 圆形模式下永远是正圆
        self.assertEqual(P.scaled_size(100, 50, 120, "circular"), (120.0, 120.0))

    def test_aspect_mismatch(self):
        self.assertAlmostEqual(P.aspect_mismatch(200, 100, 100, 50), 0.0, places=6)
        self.assertAlmostEqual(P.aspect_mismatch(200, 100, 100, 100), 0.5, places=6)
        self.assertAlmostEqual(P.aspect_mismatch(300, 100, 60, 60), 1 - 1 / 3, places=6)


class TestCropSelection(unittest.TestCase):
    """选区(局部放大)的数学: 归一化 / 像素换算 / 上下方向 / 比例。"""

    def test_normalize_clamps(self):
        self.assertEqual(P.normalize_crop(None), P.FULL_CROP)
        self.assertEqual(P.normalize_crop("bad"), P.FULL_CROP)
        self.assertEqual(P.normalize_crop((0.1, 0.2, 0.5, 0.5)), (0.1, 0.2, 0.5, 0.5))
        self.assertEqual(P.normalize_crop((0.8, 0.9, 0.5, 0.5)), (0.5, 0.5, 0.5, 0.5))
        self.assertEqual(P.normalize_crop((-1, -1, 0.001, 0.001)),
                         (0.0, 0.0, P.MIN_CROP, P.MIN_CROP))
        self.assertTrue(P.crop_is_full(P.normalize_crop((-2, -2, 9, 9))))

    def test_is_full(self):
        self.assertTrue(P.crop_is_full((0, 0, 1, 1)))
        self.assertTrue(P.crop_is_full(None))
        self.assertFalse(P.crop_is_full((0, 0, 1, 0.5)))
        self.assertFalse(P.crop_is_full((0.01, 0, 0.99, 1)))

    def test_pixel_box_top_down_conversion(self):
        """界面上是"从上往下", 数组里是"从下往上", 换算必须一致。"""
        self.assertEqual(P.crop_rect_px(400, 200, (0, 0, 0.5, 1.0)), (0, 0, 200, 200))
        self.assertEqual(P.crop_box_px(400, 200, (0, 0, 0.5, 1.0)), (0, 0, 200, 200))
        self.assertEqual(P.crop_rect_px(400, 200, (0, 0, 1.0, 0.5)), (0, 0, 400, 100))
        self.assertEqual(P.crop_box_px(400, 200, (0, 0, 1.0, 0.5)), (0, 100, 400, 200))
        self.assertEqual(P.crop_box_px(400, 200, (0.5, 0.5, 0.5, 0.5)), (200, 0, 400, 100))

    def test_min_pixels(self):
        self.assertEqual(P.crop_size_px(100, 100, (0, 0, 0.001, 0.001)),
                         (P.MIN_CROP_PX, P.MIN_CROP_PX))
        self.assertEqual(P.crop_size_px(40, 30, (0, 0, 1, 1)), (40, 30))

    def test_aspect_follows_crop(self):
        self.assertAlmostEqual(P.crop_aspect(400, 200, (0, 0, 0.5, 1.0)), 1.0, places=6)
        self.assertAlmostEqual(P.crop_aspect(400, 200, (0, 0, 1.0, 1.0)), 2.0, places=6)
        self.assertAlmostEqual(P.crop_aspect(400, 200, (0, 0, 0.25, 0.5)), 1.0, places=6)

    def test_parse_crop(self):
        self.assertIsNone(P.parse_crop(""))
        self.assertIsNone(P.parse_crop(None))
        self.assertEqual(P.parse_crop("0.25,0.1,0.5,0.6"), (0.25, 0.1, 0.5, 0.6))
        self.assertEqual(P.parse_crop("25%,10%,50%,60%"), (0.25, 0.1, 0.5, 0.6))
        self.assertEqual(P.parse_crop("0 0 1 1"), (0.0, 0.0, 1.0, 1.0))
        for bad in ("1,2,3", "a,b,c,d", "0.1,0.2,0.3,x"):
            with self.assertRaises(ValueError):
                P.parse_crop(bad)

    def test_describe(self):
        self.assertEqual(P.describe_crop((0, 0, 1, 1)), "整张图")
        text = P.describe_crop((0.5, 0, 0.25, 0.5), 400, 200)
        self.assertIn("宽 25%", text)
        self.assertIn("放大 4.0× 宽", text)
        self.assertIn("100×100px", text)

    def test_crop_then_auto_fit_keeps_long_edge(self):
        """选区只改比例: 长边(整体大小)保持不变。"""
        p = P.default_params().copy(width_mm=200, height_mm=100)
        self.assertEqual(P.crop_size_px(400, 200, (0.25, 0.25, 0.5, 0.5)), (200, 100))
        self.assertEqual(P.auto_fit_size(*P.crop_size_px(400, 200, (0.25, 0.25, 0.5, 0.5)), p),
                         (200.0, 100.0))
        square = P.crop_size_px(400, 200, (0, 0, 0.5, 1.0))     # 正方形选区
        self.assertEqual(square, (200, 200))
        self.assertEqual(P.auto_fit_size(*square, p), (200.0, 200.0))


if __name__ == "__main__":
    unittest.main()
