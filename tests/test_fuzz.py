"""随机参数模糊测试: 用固定随机种子跑 200+ 组极端组合, 保证任何组合都不崩、不出坏模型。

这是"反复测试"的主要防线 —— 只测正常参数是不够的, 网格生成最容易死在奇怪组合上。
"""

from __future__ import annotations

import random
import unittest

import numpy as np

from lithophane import geometry, pipeline, threemf
from lithophane.params import PARAM_SPECS, Params, apply_overrides, default_params
from tests import _helpers

MODES = ["flat", "curved", "circular"]
FITS = ["contain", "cover", "stretch"]


def _random_params(rng: random.Random) -> Params:
    raw = {
        "output_mode": rng.choice(MODES),
        "width_mm": round(rng.uniform(10, 200), 1),
        "height_mm": round(rng.uniform(10, 200), 1),
        "px_per_mm": round(rng.uniform(0.5, 1.5), 2),
        "min_thickness": round(rng.uniform(0.2, 1.2), 2),
        "max_thickness": round(rng.uniform(0.4, 4.0), 2),
        "invert": rng.random() < 0.3,
        "fit_mode": rng.choice(FITS),
        "border_mm": round(rng.uniform(0, 8), 1),
        "brightness": round(rng.uniform(-40, 40), 1),
        "contrast": round(rng.uniform(-40, 40), 1),
        "gamma": round(rng.uniform(0.5, 2.0), 2),
        "blur_px": round(rng.uniform(0, 2), 2),
        "sharpen": round(rng.uniform(0, 1), 2),
        "rotate_180": rng.random() < 0.3,
        "curve_radius_mm": round(rng.uniform(15, 300), 1),
        "curve_angle_deg": rng.choice([0, 0, 30, 90, 160, 200]),
        "curve_direction": rng.choice(["out", "in"]),
        "hole_mm": round(rng.uniform(0, 60), 1),
        "mesh_precision": rng.choice([2, 3, 4, 6]),
        "max_triangles": rng.choice([10000, 30000, 120000]),
        "zip_compress": rng.random() < 0.7,
        "zip_level": rng.choice([0, 1, 6, 9]),
        "light_intensity": round(rng.uniform(0.2, 2.0), 2),
        "preview_quality": rng.choice(["low", "medium"]),
    }
    return apply_overrides(default_params(), raw)


def _random_image(rng: random.Random) -> np.ndarray:
    np_rng = np.random.default_rng(rng.randint(0, 2 ** 31 - 1))
    kind = rng.choice(["random", "flat", "gradient", "stripe", "one_pixel", "wide", "tall"])
    if kind == "one_pixel":
        return np.full((1, 1), rng.random(), dtype=np.float32)
    if kind == "flat":
        return np.full((rng.randint(2, 40), rng.randint(2, 40)), rng.random(), dtype=np.float32)
    if kind == "wide":
        return np_rng.random((1, rng.randint(50, 300))).astype(np.float32)
    if kind == "tall":
        return np_rng.random((rng.randint(50, 300), 1)).astype(np.float32)
    if kind == "gradient":
        a = np.linspace(0, 1, 60, dtype=np.float32)
        return np.outer(a, a)
    if kind == "stripe":
        c = np.indices((80, 80))[1] % 2
        return c.astype(np.float32)
    return np_rng.random((rng.randint(2, 120), rng.randint(2, 120))).astype(np.float32)


class TestFuzz(unittest.TestCase):
    N = 200
    SEED = 20261013

    def test_random_combinations(self):
        rng = random.Random(self.SEED)
        checked_exports = 0
        for i in range(self.N):
            p = _random_params(rng)
            lum = _random_image(rng)
            with self.subTest(i=i, mode=p.output_mode):
                res = pipeline.prepare(lum, p, need_mesh=True)
                self.assertIsNotNone(res.mesh)

                # 1) 网格必须干净
                issues = geometry.mesh_issues(res.mesh)
                self.assertEqual(issues, [], f"#{i} {p.output_mode} 网格问题: {issues}")

                # 2) 数值必须有限
                self.assertTrue(np.isfinite(res.mesh.vertices).all(), f"#{i} 顶点出现 NaN/Inf")
                self.assertTrue(np.isfinite(res.thickness).all(), f"#{i} 厚度出现 NaN/Inf")

                # 3) 厚度必须在设定区间内
                lo = min(res.params.min_thickness, res.params.max_thickness)
                hi = max(res.params.min_thickness, res.params.max_thickness)
                self.assertGreaterEqual(float(res.thickness.min()), lo - 1e-4, f"#{i} 厚度低于下限")
                self.assertLessEqual(float(res.thickness.max()), hi + 1e-4, f"#{i} 厚度高于上限")

                # 4) 模型必须在打印床上, 且尺寸与设定相符(圆形用直径)
                self.assertGreaterEqual(float(res.mesh.vertices[:, 2].min()), -1e-6, f"#{i} 陷入床面")
                # 正反面一一对应: 两者之差的极值必须正好落在设定厚度区间内。
                # (曲面模式下背面本身带弧度, 不能用"z>0"来挑正面顶点)
                plan = res.plan
                if plan.mode == "circular":
                    n_front = res.mesh.meta["rings"] * res.mesh.meta["segments"]
                else:
                    n_front = plan.rows * plan.cols
                verts = res.mesh.vertices
                mesh_thick = verts[:n_front, 2] - verts[n_front:2 * n_front, 2]
                self.assertGreaterEqual(float(mesh_thick.min()), lo - 1e-4, f"#{i} 实际厚度低于下限")
                self.assertLessEqual(float(mesh_thick.max()), hi + 1e-4, f"#{i} 实际厚度高于上限")
                stats = res.mesh.stats()
                if res.params.output_mode == "circular":
                    self.assertAlmostEqual(stats["size_x"], res.params.width_mm, delta=0.05)
                    self.assertAlmostEqual(stats["size_y"], res.params.width_mm, delta=0.05)
                elif res.params.output_mode == "curved":
                    # 曲面模式的「宽度」是弧长(印在弧面上的实际宽度), 投影宽度必然更小
                    self.assertAlmostEqual(stats["size_y"], res.params.height_mm, delta=0.05)
                    self.assertLessEqual(stats["size_x"], res.params.width_mm + 0.05)
                    angle = res.plan.curve_angle * np.pi / 180.0
                    chord = 2 * res.plan.curve_radius * np.sin(angle / 2)
                    self.assertAlmostEqual(stats["size_x"], chord, delta=0.05)
                else:
                    self.assertAlmostEqual(stats["size_x"], res.params.width_mm, delta=0.05)
                    self.assertAlmostEqual(stats["size_y"], res.params.height_mm, delta=0.05)

                # 5) 三角面数不能超过设定上限太多
                self.assertLessEqual(res.mesh.n_tris, p.max_triangles * 1.4 + 2000)

                # 6) 每 20 组抽一个真的写盘 + 回读校验
                if i % 20 == 0:
                    out = _helpers.artifact_path(f"fuzz_{i:03d}.3mf")
                    rep = pipeline.export_3mf(res, out)
                    self.assertTrue(rep["ok"], f"#{i} 导出问题: {rep['issues']}")
                    val = threemf.validate_3mf(out)
                    self.assertTrue(val["ok"], f"#{i} 3MF 校验失败: {val['issues']}")
                    checked_exports += 1
        self.assertGreaterEqual(checked_exports, 8)

    def test_previews_never_crash(self):
        """预览对任何参数都不能抛异常(界面每改一次参数就会渲染一次)。"""
        rng = random.Random(self.SEED + 1)
        for i in range(40):
            p = _random_params(rng)
            lum = _random_image(rng)
            for mode in pipeline.PREVIEW_MODES:
                img = pipeline.preview_for(lum, p, mode, size=160)
                arr = np.asarray(img.convert("L"), dtype=np.float32)
                self.assertTrue(np.isfinite(arr).all(), f"#{i}/{mode} 预览出现 NaN")
                self.assertGreater(arr.std(), 0.5, f"#{i}/{mode} 预览是纯色")

    def test_hostile_params_are_clamped(self):
        """即使有人绕过界面/命令行直接构造非法参数, 也必须算出合法网格。

        (独立复核的模糊测试发现: width_mm 为负数时会出现反向法线 / Z<0 的网格)
        """
        bad_sets = [
            {"width_mm": -5, "height_mm": -3},
            {"width_mm": 0, "height_mm": 0},
            {"width_mm": 1e9, "height_mm": 1e9},
            {"output_mode": "curved", "width_mm": -0.39, "curve_angle_deg": 30.6,
             "curve_radius_mm": 395.7},
            {"output_mode": "circular", "width_mm": -0.73, "hole_mm": 119.6},
            {"px_per_mm": -3, "min_thickness": -1, "max_thickness": -2},
            {"px_per_mm": 1e6, "max_triangles": 1},
        ]
        lum = _random_image(random.Random(4))
        for raw in bad_sets:
            with self.subTest(raw=raw):
                params = default_params()  # 故意不走 apply_overrides 的夹取
                for key, value in raw.items():
                    params = params.copy(**{key: value})
                res = pipeline.prepare(lum, params, need_mesh=True)
                self.assertEqual(geometry.mesh_issues(res.mesh), [],
                                 f"{raw} -> {geometry.mesh_issues(res.mesh)}")
                self.assertGreater(res.mesh.volume(), 0)
                self.assertGreaterEqual(float(res.mesh.vertices[:, 2].min()), -1e-6)
                self.assertGreaterEqual(res.params.width_mm, 10)
                self.assertLessEqual(res.params.width_mm, 400)
                self.assertTrue(res.warnings, "非法参数必须给出提示")

    def test_warnings_are_reported_for_raw_params(self):
        """prepare 的警告必须基于调用方传入的原始参数, 否则自动修正就静默了。"""
        lum = np.full((32, 32), 0.5, dtype=np.float32)
        p = default_params().copy(min_thickness=2.0, max_thickness=0.5)
        res = pipeline.prepare(lum, p, need_mesh=False)
        self.assertTrue(any("厚度" in w for w in res.warnings), res.warnings)
        self.assertLess(res.params.min_thickness, res.params.max_thickness)

    def test_param_spec_covers_all_fields(self):
        """参数表里的每一行都要能被界面的四种控件类型正确处理。"""
        keys = {s["key"] for s in PARAM_SPECS}
        self.assertEqual(keys, set(default_params().as_dict().keys()))
        for spec in PARAM_SPECS:
            self.assertIn(spec["kind"], ("float", "int", "bool", "choice", "str"))
            if spec["kind"] == "choice":
                for value, _label in spec["choices"]:
                    p = apply_overrides(default_params(), {spec["key"]: value})
                    self.assertEqual(getattr(p, spec["key"]), value)


if __name__ == "__main__":
    unittest.main()
