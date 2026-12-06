"""命令行入口测试(直接调用 main(), 不起子进程)。"""

from __future__ import annotations

import contextlib
import io
import os
import unittest

from lithophane import threemf
from lithophane_studio import main
from tests import _helpers


def _run(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = main(argv)
    return code, buf.getvalue()


class TestCli(unittest.TestCase):
    def setUp(self):
        self.image = _helpers.make_test_image(200, 200, "mixed")

    def test_list_params(self):
        code, out = _run(["--list-params"])
        self.assertEqual(code, 0)
        for key in ("output_mode", "min_thickness", "hole_mm", "mesh_precision"):
            self.assertIn(key, out)
        self.assertIn("高级", out)

    def test_generate_flat(self):
        out_path = _helpers.artifact_path("cli_flat.3mf")
        code, out = _run([self.image, "-o", out_path, "--mode", "flat",
                          "--set", "px_per_mm=1", "--set", "width_mm=60",
                          "--set", "height_mm=60"])
        self.assertEqual(code, 0, out)
        self.assertIn("3MF 自检: 通过", out)
        self.assertTrue(os.path.exists(out_path))
        self.assertTrue(threemf.validate_3mf(out_path)["ok"], out)

    def test_generate_curved_with_previews(self):
        out_path = _helpers.artifact_path("cli_curved.3mf")
        pdir = _helpers.artifact_path("cli_previews2")
        code, out = _run([self.image, "-o", out_path, "--mode", "curved",
                          "--preview-dir", pdir, "--preview-size", "200",
                          "--set", "px_per_mm=1"])
        self.assertEqual(code, 0, out)
        for mode in ("solid", "flat", "backlight"):
            self.assertTrue(os.path.exists(os.path.join(pdir, f"preview_{mode}.png")))
        self.assertTrue(threemf.validate_3mf(out_path)["ok"])

    def test_best_fit_respects_explicit_mode(self):
        out_path = _helpers.artifact_path("cli_best.3mf")
        code, out = _run([self.image, "-o", out_path, "--best", "--mode", "flat",
                          "--set", "px_per_mm=1"])
        self.assertEqual(code, 0, out)
        self.assertIn("成型模式: flat", out)
        self.assertIn("已保留", out)

    def test_best_fit_auto(self):
        out_path = _helpers.artifact_path("cli_best_auto.3mf")
        code, out = _run([self.image, "-o", out_path, "--best", "--set", "px_per_mm=1"])
        self.assertEqual(code, 0, out)
        self.assertIn("一键匹配最佳设置", out)

    def test_circular_with_hole(self):
        out_path = _helpers.artifact_path("cli_circle.3mf")
        code, out = _run([self.image, "-o", out_path, "--mode", "circular",
                          "--set", "hole_mm=12", "--set", "px_per_mm=1"])
        self.assertEqual(code, 0, out)
        self.assertTrue(threemf.validate_3mf(out_path)["ok"])

    def test_auto_size_matches_image_ratio(self):
        """命令行默认也按原图比例自动匹配尺寸(和界面里的「导入即匹配」一致)。"""
        wide = _helpers.make_test_image(400, 200, "flat")
        out_path = _helpers.artifact_path("cli_autosize.3mf")
        code, out = _run([wide, "-o", out_path, "--set", "px_per_mm=1"])
        self.assertEqual(code, 0, out)
        self.assertIn("已按原图比例自动匹配尺寸: 100×50 mm", out)
        # 显式指定尺寸时不能覆盖用户的选择(但会提示这样会留白/裁切多少)
        code2, out2 = _run([wide, "-o", out_path, "--set", "px_per_mm=1",
                            "--set", "width_mm=80", "--set", "height_mm=80"])
        self.assertEqual(code2, 0, out2)
        self.assertNotIn("已按原图比例自动匹配尺寸", out2)
        self.assertIn("空白边", out2)

    def test_crop_selects_region_and_sizes_by_it(self):
        """--crop: 只做选中的一块, 尺寸按选区比例自动匹配。"""
        wide = _helpers.make_test_image(400, 200, "flat")
        out_path = _helpers.artifact_path("cli_crop.3mf")
        code, out = _run([wide, "-o", out_path, "--set", "px_per_mm=1",
                          "--crop", "0,0,0.5,1"])
        self.assertEqual(code, 0, out)
        self.assertIn("选区", out)
        self.assertIn("200×200px", out)
        self.assertIn("已按选区比例自动匹配尺寸: 100×100 mm", out)
        self.assertIn("3MF 自检: 通过", out)
        self.assertTrue(threemf.validate_3mf(out_path)["ok"], out)

    def test_crop_percent_and_bad_value(self):
        wide = _helpers.make_test_image(400, 200, "flat")
        out_path = _helpers.artifact_path("cli_crop2.3mf")
        code, out = _run([wide, "-o", out_path, "--set", "px_per_mm=1",
                          "--crop", "0%,0%,25%,50%"])
        self.assertEqual(code, 0, out)
        self.assertIn("100×100px", out)
        code2, out2 = _run([wide, "-o", out_path, "--crop", "1,2,3"])
        self.assertEqual(code2, 2)
        self.assertIn("选区参数错误", out2)

    def test_invalid_param(self):
        code, out = _run([self.image, "-o", "x.3mf", "--set", "nope=1"])
        self.assertEqual(code, 2)
        self.assertIn("参数错误", out)

    def test_bad_set_syntax(self):
        code, out = _run([self.image, "-o", "x.3mf", "--set", "nonsense"])
        self.assertEqual(code, 2)

    def test_missing_image_in_cli_mode(self):
        code, out = _run(["-o", "x.3mf"])
        self.assertEqual(code, 2)

    def test_check(self):
        out_path = _helpers.artifact_path("cli_check.3mf")
        _run([self.image, "-o", out_path, "--set", "px_per_mm=1",
              "--set", "width_mm=40", "--set", "height_mm=40"])
        code, out = _run(["--check", out_path])
        self.assertEqual(code, 0, out)
        self.assertIn("OK", out)

    def test_check_broken(self):
        bad = _helpers.artifact_path("cli_broken.3mf")
        with open(bad, "wb") as fh:
            fh.write(b"nope")
        code, out = _run(["--check", bad])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
