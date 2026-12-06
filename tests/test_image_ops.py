"""图像处理模块测试。"""

from __future__ import annotations

import unittest

import numpy as np
from PIL import Image

from lithophane import image_ops
from tests import _helpers


class TestLoad(unittest.TestCase):
    def test_orientation_is_bottom_up(self):
        """图像上半白、下半黑 -> 数组第 0 行(最下方)应该是黑。"""
        arr = np.zeros((40, 20), dtype=np.uint8)
        arr[:20, :] = 255                      # 上半 = 白
        path = _helpers.artifact_path("orientation.png")
        Image.fromarray(arr, "L").save(path)
        lum = image_ops.load_luminance(path)
        self.assertEqual(lum.shape, (40, 20))
        self.assertLess(lum[0].mean(), 0.05, "第 0 行应对应图像最下方(黑)")
        self.assertGreater(lum[-1].mean(), 0.95, "最后一行应对应图像最上方(白)")

    def test_rgba_transparent_becomes_white(self):
        img = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
        path = _helpers.artifact_path("rgba.png")
        img.save(path)
        lum = image_ops.load_luminance(path)
        self.assertAlmostEqual(float(lum.mean()), 1.0, places=5)

    def test_16bit_gray_is_scaled_not_truncated(self):
        """16 位灰度必须按满量程缩放 —— 之前 convert("L") 是截断, 会把模型压成平板。"""
        rows = [0, 128, 32768, 65535]
        arr = np.tile(np.array([rows], dtype=np.uint16), (8, 1))
        path = _helpers.artifact_path("gray16.png")
        Image.fromarray(arr, mode="I;16").save(path)
        lum = image_ops.load_luminance(path)
        expect = np.array(rows, dtype=np.float64) / 65535.0
        self.assertTrue(np.allclose(lum[0], expect, atol=2 / 255),
                        f"16 位解码错误: {lum[0]} 应为 {expect}")
        # [0, 128, 32768, 65535] -> [0, 0.002, 0.5, 1.0], 平均约 0.3755
        self.assertAlmostEqual(float(lum[0].mean()), 0.3755, places=2)

    def test_16bit_ramp_mean(self):
        ramp = np.tile(np.linspace(0, 65535, 64, dtype=np.uint16), (16, 1))
        path = _helpers.artifact_path("gray16_ramp.png")
        Image.fromarray(ramp, mode="I;16").save(path)
        lum = image_ops.load_luminance(path)
        self.assertAlmostEqual(float(lum.mean()), 0.5, places=1)

    def test_float_tiff_scaled(self):
        """32 位浮点 0..1 不能被当成 8 位。"""
        ramp = np.tile(np.linspace(0.0, 1.0, 32, dtype=np.float32), (8, 1))
        path = _helpers.artifact_path("float32.tif")
        Image.fromarray(ramp, mode="F").save(path)
        lum = image_ops.load_luminance(path)
        self.assertAlmostEqual(float(lum.mean()), 0.5, places=1)

    def test_normalize_to_unit(self):
        f = image_ops.normalize_to_unit
        self.assertTrue(np.allclose(f(np.array([0, 32768, 65535], dtype=np.uint16)),
                                    [0.0, 0.5, 1.0], atol=1e-4))
        self.assertTrue(np.allclose(f(np.array([0, 128, 255], dtype=np.uint8)),
                                    [0.0, 0.502, 1.0], atol=1e-3))
        self.assertTrue(np.allclose(f(np.array([0.0, 0.5, 1.0], dtype=np.float32)),
                                    [0.0, 0.5, 1.0], atol=1e-6))
        # 16 位容器里其实只用了 8 位数据
        self.assertTrue(np.allclose(f(np.array([0, 128, 255], dtype=np.uint16)),
                                    [0.0, 0.502, 1.0], atol=1e-3))

    def test_luminance_from_array_16bit(self):
        arr = np.array([[0, 128, 32768, 65535]], dtype=np.uint16)
        lum = image_ops.luminance_from_array(arr)
        self.assertAlmostEqual(float(lum[0, 2]), 0.5, places=2)

    def test_color_image_to_gray(self):
        img = Image.new("RGB", (8, 8), (255, 0, 0))
        path = _helpers.artifact_path("red.png")
        img.save(path)
        lum = image_ops.load_luminance(path)
        # 纯红 -> PIL 使用 ITU-R 601-2 亮度公式, 约 0.299
        self.assertAlmostEqual(float(lum.mean()), 0.299, places=2)


class TestResizeFit(unittest.TestCase):
    def setUp(self):
        self.lum = np.ones((50, 100), dtype=np.float32) * 0.2      # 宽扁图

    def test_stretch(self):
        out = image_ops.resize_fit(self.lum, 40, 60, "stretch")
        self.assertEqual(out.shape, (60, 40))
        self.assertAlmostEqual(float(out.mean()), 0.2, places=5)

    def test_contain_keeps_aspect_and_pads(self):
        out = image_ops.resize_fit(self.lum, 100, 100, "contain", pad_value=1.0)
        self.assertEqual(out.shape, (100, 100))
        # 上下应该被填充成 1.0
        self.assertGreater(float(out[0].mean()), 0.95)
        self.assertGreater(float(out[-1].mean()), 0.95)
        self.assertLess(float(out[50].mean()), 0.3)

    def test_cover_fills(self):
        out = image_ops.resize_fit(self.lum, 100, 100, "cover")
        self.assertEqual(out.shape, (100, 100))
        self.assertLess(float(out.std()), 0.05)
        self.assertAlmostEqual(float(out.mean()), 0.2, places=4)

    def test_invalid_mode(self):
        with self.assertRaises(ValueError):
            image_ops.resize_fit(self.lum, 10, 10, "nope")


class TestFilters(unittest.TestCase):
    def test_blur_reduces_contrast_keeps_mean(self):
        img = _helpers.make_test_image(160, 160, "mixed")
        lum = _helpers.load_lum(img)
        blurred = image_ops.gaussian_blur(lum, 2.0)
        self.assertLess(blurred.std(), lum.std())
        self.assertAlmostEqual(float(blurred.mean()), float(lum.mean()), places=3)

    def test_blur_zero_is_identity(self):
        lum = _helpers.load_lum(_helpers.make_test_image(64, 64, "mixed"))
        out = image_ops.gaussian_blur(lum, 0)
        self.assertTrue(np.array_equal(out, lum))

    def test_sharpen_increases_std(self):
        lum = _helpers.load_lum(_helpers.make_test_image(160, 160, "mixed"))
        sharp = image_ops.sharpen(lum, 1.0)
        self.assertGreater(sharp.std(), lum.std())


class TestTexture(unittest.TestCase):
    def setUp(self):
        self.lum = _helpers.load_lum(_helpers.make_test_image(120, 120, "mixed"))

    def test_size_and_range(self):
        tex = image_ops.build_texture(self.lum, 40, 30, fit="stretch")
        self.assertEqual(tex.shape, (30, 40))
        self.assertGreaterEqual(tex.min(), 0.0)
        self.assertLessEqual(tex.max(), 1.0)

    def test_invert(self):
        a = image_ops.build_texture(self.lum, 30, 30, fit="stretch")
        b = image_ops.build_texture(self.lum, 30, 30, fit="stretch", invert=True)
        self.assertTrue(np.allclose(a + b, 1.0, atol=1e-5))

    def test_rotate_180(self):
        a = image_ops.build_texture(self.lum, 30, 30, fit="stretch")
        b = image_ops.build_texture(self.lum, 30, 30, fit="stretch", rotate_180=True)
        self.assertTrue(np.allclose(a, np.flipud(np.fliplr(b)), atol=1e-6))

    def test_gamma_range(self):
        bright = image_ops.build_texture(self.lum, 30, 30, fit="stretch", gamma=2.0)
        base = image_ops.build_texture(self.lum, 30, 30, fit="stretch")
        self.assertGreater(float(bright.mean()), float(base.mean()))

    def test_thickness_mapping(self):
        tex = np.array([[1.0, 0.0]], dtype=np.float32)
        thick = image_ops.thickness_from_luminance(tex, 0.8, 3.0)
        self.assertAlmostEqual(float(thick[0, 0]), 0.8, places=6)
        self.assertAlmostEqual(float(thick[0, 1]), 3.0, places=6)

    def test_thickness_border(self):
        tex = np.zeros((10, 10), dtype=np.float32)      # 全黑 -> 全厚
        thick = image_ops.thickness_from_luminance(tex, 0.8, 3.0, border_px=2)
        self.assertAlmostEqual(float(thick[0, 0]), 0.8, places=6)
        self.assertAlmostEqual(float(thick[-1, -1]), 0.8, places=6)
        self.assertAlmostEqual(float(thick[5, 5]), 3.0, places=6)


class TestAnalyze(unittest.TestCase):
    def test_keys(self):
        lum = _helpers.load_lum(_helpers.make_test_image(200, 100, "mixed"))
        stats = image_ops.analyze(lum)
        for key in ("width", "height", "aspect", "mean", "std", "detail",
                    "bright_ratio", "dark_ratio"):
            self.assertIn(key, stats)
        self.assertEqual(stats["width"], 200)
        self.assertEqual(stats["height"], 100)
        self.assertAlmostEqual(stats["aspect"], 2.0, places=5)

    def test_flat_image_has_low_detail(self):
        lum = np.full((64, 64), 0.5, dtype=np.float32)
        stats = image_ops.analyze(lum)
        self.assertLess(stats["detail"], 1e-6)
        self.assertLess(stats["std"], 1e-6)


class TestCropLuminance(unittest.TestCase):
    """选区裁剪: 上下方向必须正确(选了画面上面的一半, 拿到的就是上面那半)。"""

    def setUp(self):
        self.lum = np.zeros((100, 100), dtype=np.float32)
        self.lum[50:, :] = 1.0          # y 向上: 行 50..99 = 画面**上面**那一半

    def test_orientation(self):
        top = image_ops.crop_luminance(self.lum, (0.0, 0.0, 1.0, 0.5))
        self.assertAlmostEqual(float(top.mean()), 1.0, places=5)
        bottom = image_ops.crop_luminance(self.lum, (0.0, 0.5, 1.0, 0.5))
        self.assertAlmostEqual(float(bottom.mean()), 0.0, places=5)

    def test_shape_and_left_right(self):
        left = image_ops.crop_luminance(self.lum, (0.0, 0.0, 0.5, 1.0))
        self.assertEqual(left.shape, (100, 50))
        self.assertAlmostEqual(float(left.mean()), 0.5, places=5)
        quarter = image_ops.crop_luminance(self.lum, (0.5, 0.0, 0.5, 0.5))
        self.assertEqual(quarter.shape, (50, 50))
        self.assertAlmostEqual(float(quarter.mean()), 1.0, places=5)

    def test_full_crop_is_noop(self):
        for crop in (None, (0, 0, 1, 1), (0.0, 0.0, 1.0, 1.0)):
            out = image_ops.crop_luminance(self.lum, crop)
            self.assertEqual(out.shape, self.lum.shape)
            self.assertTrue(np.allclose(out, self.lum))

    def test_bad_crop_falls_back_to_full(self):
        out = image_ops.crop_luminance(self.lum, "nonsense")
        self.assertEqual(out.shape, self.lum.shape)

    def test_tiny_crop_still_has_pixels(self):
        out = image_ops.crop_luminance(self.lum, (0.5, 0.5, 0.0001, 0.0001))
        self.assertGreaterEqual(out.shape[0], 1)
        self.assertGreaterEqual(out.shape[1], 1)


if __name__ == "__main__":
    unittest.main()
