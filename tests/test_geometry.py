"""网格生成测试: 封闭性 / 流形性 / 法线朝向 / 欧拉示性数 / 尺寸。"""

from __future__ import annotations

import math
import unittest

import numpy as np

from lithophane import geometry
from lithophane.params import default_params


def _texture(rows: int, cols: int, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    grad = np.linspace(0, 1, cols)[None, :] * np.linspace(0, 1, rows)[:, None]
    return np.clip(0.5 * grad + 0.25 * rng.random((rows, cols)) + 0.1, 0, 1).astype(np.float32)


def _euler(mesh) -> int:
    v = mesh.n_verts
    e = len(np.unique(np.sort(np.concatenate(
        [mesh.triangles[:, [0, 1]], mesh.triangles[:, [1, 2]],
         mesh.triangles[:, [2, 0]]], axis=0), axis=1), axis=0))
    return v - e + mesh.n_tris


class TestPlan(unittest.TestCase):
    def test_flat_grid_matches_size(self):
        p = default_params().copy(width_mm=100, height_mm=50, px_per_mm=2.0)
        plan = geometry.plan_grid(p)
        self.assertEqual(plan.cols, 200)
        self.assertEqual(plan.rows, 100)

    def test_max_triangles_is_respected(self):
        p = default_params().copy(width_mm=200, height_mm=200, px_per_mm=6.0,
                                  max_triangles=50000)
        plan = geometry.plan_grid(p)
        self.assertLessEqual(geometry.estimate_triangles(plan), 60000)

    def test_curved_auto_angle(self):
        p = default_params().copy(output_mode="curved", width_mm=100, curve_radius_mm=50)
        plan = geometry.plan_grid(p)
        self.assertAlmostEqual(plan.curve_angle, math.degrees(100 / 50), places=3)

    def test_curved_angle_over_170_is_clamped(self):
        p = default_params().copy(output_mode="curved", width_mm=300, curve_radius_mm=20)
        plan = geometry.plan_grid(p)
        self.assertLessEqual(plan.curve_angle, 170.001)
        self.assertTrue(any("170" in n for n in plan.notes))

    def test_curved_radius_from_angle(self):
        p = default_params().copy(output_mode="curved", width_mm=100, curve_angle_deg=90)
        plan = geometry.plan_grid(p)
        self.assertAlmostEqual(plan.curve_radius, 100 / math.radians(90), places=2)
        self.assertAlmostEqual(plan.curve_angle, 90, places=3)

    def test_cap_for_preview(self):
        p = default_params().copy(width_mm=200, height_mm=200, px_per_mm=4.0)
        plan = geometry.plan_grid(p, cap=64)
        self.assertLessEqual(max(plan.rows, plan.cols), 64)

    def test_circular_hole_limited(self):
        p = default_params().copy(output_mode="circular", width_mm=100, hole_mm=500)
        plan = geometry.plan_grid(p)
        self.assertLessEqual(plan.hole_radius, plan.disk_radius * 0.9 + 1e-9)


class TestMeshes(unittest.TestCase):
    """核心: 每种模式都必须生成封闭、法线朝外、无退化的流形网格。"""

    def _check(self, params, expect_issue: bool = False, texture=None):
        plan = geometry.plan_grid(params)
        tex = texture if texture is not None else _texture(plan.rows, plan.cols)
        if plan.mode == "circular":
            tex = _texture(plan.texture_side, plan.texture_side)
        mesh = geometry.build_mesh(plan, tex, params)
        issues = geometry.mesh_issues(mesh)
        self.assertEqual(issues, [], f"网格问题: {issues}")
        self.assertGreater(mesh.n_tris, 0)
        self.assertGreater(mesh.volume(), 0, "有向体积应为正(法线朝外)")
        self.assertGreaterEqual(mesh.vertices[:, 2].min(), -1e-9, "模型不应低于打印床")
        return mesh, plan

    def test_flat(self):
        p = default_params().copy(output_mode="flat", width_mm=80, height_mm=60, px_per_mm=1.0)
        mesh, _ = self._check(p)
        self.assertAlmostEqual(float(np.ptp(mesh.vertices[:, 0])), 80, places=3)
        self.assertAlmostEqual(float(np.ptp(mesh.vertices[:, 1])), 60, places=3)
        self.assertEqual(_euler(mesh), 2, "平板应为亏格 0 的封闭曲面 (V-E+F=2)")

    def test_flat_with_border(self):
        p = default_params().copy(output_mode="flat", border_mm=3.0, px_per_mm=1.0)
        mesh, plan = self._check(p)
        n = int(round(p.border_mm * p.px_per_mm))
        # 边框处厚度应等于最薄厚度
        z = mesh.vertices[: plan.rows * plan.cols, 2].reshape(plan.rows, plan.cols)
        self.assertAlmostEqual(float(z[0, 0]), p.min_thickness, places=4)
        self.assertGreater(float(z[10, 10]), p.min_thickness)

    def test_curved_out(self):
        p = default_params().copy(output_mode="curved", width_mm=120, height_mm=80,
                                  px_per_mm=1.0, curve_direction="out", curve_radius_mm=60)
        mesh, plan = self._check(p)
        self.assertEqual(_euler(mesh), 2)
        # 外凸: 中间最高
        z = mesh.vertices[: plan.rows * plan.cols, 2].reshape(plan.rows, plan.cols)
        self.assertGreater(z[plan.rows // 2, plan.cols // 2], z[0, 0])

    def test_curved_in(self):
        p = default_params().copy(output_mode="curved", width_mm=120, px_per_mm=1.0,
                                  curve_direction="in")
        mesh, plan = self._check(p)
        z = mesh.vertices[: plan.rows * plan.cols, 2].reshape(plan.rows, plan.cols)
        self.assertLess(z[plan.rows // 2, plan.cols // 2], z[0, 0])

    def test_circular_no_hole(self):
        p = default_params().copy(output_mode="circular", width_mm=100, px_per_mm=1.0)
        mesh, plan = self._check(p)
        self.assertEqual(_euler(mesh), 2, "实心圆盘应为亏格 0")
        r = np.hypot(mesh.vertices[:, 0], mesh.vertices[:, 1])
        self.assertAlmostEqual(float(r.max()), 50.0, places=3)

    def test_circular_with_hole(self):
        p = default_params().copy(output_mode="circular", width_mm=100, hole_mm=20,
                                  px_per_mm=1.0)
        mesh, plan = self._check(p)
        self.assertEqual(_euler(mesh), 0, "带通孔的圆盘应为环面拓扑 (V-E+F=0)")
        r = np.hypot(mesh.vertices[:, 0], mesh.vertices[:, 1])
        self.assertAlmostEqual(float(r.min()), 10.0, places=3)
        self.assertAlmostEqual(float(r.max()), 50.0, places=3)

    def test_cylinder_lampshade(self):
        """环形灯罩: 内壁光滑圆柱 + 外壁按图片变化, 上下环封闭。"""
        p = default_params().copy(output_mode="cylinder", width_mm=100, height_mm=110,
                                  px_per_mm=1.0, taper=1.0)
        plan = geometry.plan_grid(p)
        self.assertEqual(plan.mode, "cylinder")
        tex = _texture(plan.rows, plan.cols)
        mesh = geometry.build_mesh(plan, tex, p)
        self.assertEqual(geometry.mesh_issues(mesh), [])
        self.assertEqual(_euler(mesh), 0, "筒形闭合壳体应为环面拓扑 V-E+F=0")
        r = np.hypot(mesh.vertices[:, 0], mesh.vertices[:, 1])
        self.assertAlmostEqual(float(r.min()), 50.0, places=4)          # 内半径
        self.assertAlmostEqual(float(np.ptp(mesh.vertices[:, 2])), 110.0, places=4)
        self.assertGreaterEqual(float(mesh.vertices[:, 2].min()), -1e-9)

    def test_cylinder_taper(self):
        p = default_params().copy(output_mode="cylinder", width_mm=60, height_mm=80,
                                  px_per_mm=1.0, taper=1.5)
        plan = geometry.plan_grid(p)
        mesh = geometry.build_mesh(plan, _texture(plan.rows, plan.cols), p)
        self.assertEqual(geometry.mesh_issues(mesh), [])
        r = np.hypot(mesh.vertices[:, 0], mesh.vertices[:, 1])
        z = mesh.vertices[:, 2]
        r_bottom = float(r[z < 1.0].max())
        r_top = float(r[z > 79.0].max())
        self.assertLess(r_bottom, r_top, "锥度 1.5 时顶部应该更宽")

    def test_circular_thin_ring(self):
        p = default_params().copy(output_mode="circular", width_mm=60, hole_mm=40,
                                  px_per_mm=1.5)
        mesh, _ = self._check(p)
        self.assertGreater(mesh.n_tris, 0)

    def test_extreme_thickness(self):
        p = default_params().copy(min_thickness=0.2, max_thickness=8.0, px_per_mm=0.5)
        plan = geometry.plan_grid(p)
        tex = np.linspace(0, 1, plan.rows * plan.cols, dtype=np.float32).reshape(plan.rows,
                                                                                 plan.cols)
        mesh, _ = self._check(p, texture=tex)
        self.assertAlmostEqual(float(np.ptp(mesh.vertices[:, 2])), 8.0, places=2)

    def test_flat_texture(self):
        """全白图 -> 全部等于最薄厚度。"""
        p = default_params().copy(width_mm=40, height_mm=40, px_per_mm=1.0)
        tex = np.ones((40, 40), dtype=np.float32)
        mesh, plan = self._check(p, texture=tex)
        z = mesh.vertices[: plan.rows * plan.cols, 2]
        self.assertAlmostEqual(float(z.max() - p.min_thickness), 0.0, places=4)

    def test_estimate_close_to_actual(self):
        for mode in ("flat", "circular"):
            p = default_params().copy(output_mode=mode, px_per_mm=1.0)
            plan = geometry.plan_grid(p)
            tex = (_texture(plan.texture_side, plan.texture_side) if mode == "circular"
                   else _texture(plan.rows, plan.cols))
            mesh = geometry.build_mesh(plan, tex, p)
            est = geometry.estimate_triangles(plan)
            self.assertLess(abs(est - mesh.n_tris) / mesh.n_tris, 0.1,
                            f"{mode}: 预估 {est} 与实际 {mesh.n_tris} 偏差过大")


class TestBreaks(unittest.TestCase):
    """故意破坏网格, 确认自检能发现问题(验证测试本身有效)。"""

    def test_detect_flipped(self):
        p = default_params().copy(width_mm=20, height_mm=20, px_per_mm=1.0)
        plan = geometry.plan_grid(p)
        mesh = geometry.build_mesh(plan, _texture(plan.rows, plan.cols), p)
        mesh.triangles = mesh.triangles[:, ::-1]
        issues = geometry.mesh_issues(mesh)
        self.assertTrue(issues, "翻转法线后自检必须报错")
        self.assertTrue(any("体积" in i or "边" in i for i in issues))

    def test_detect_hole_in_mesh(self):
        p = default_params().copy(width_mm=20, height_mm=20, px_per_mm=1.0)
        plan = geometry.plan_grid(p)
        mesh = geometry.build_mesh(plan, _texture(plan.rows, plan.cols), p)
        mesh.triangles = np.delete(mesh.triangles, 0, axis=0)
        self.assertTrue(geometry.mesh_issues(mesh))

    def test_detect_degenerate(self):
        p = default_params().copy(width_mm=20, height_mm=20, px_per_mm=1.0)
        plan = geometry.plan_grid(p)
        mesh = geometry.build_mesh(plan, _texture(plan.rows, plan.cols), p)
        mesh.triangles[0] = [0, 0, 0]
        self.assertTrue(any("退化" in i for i in geometry.mesh_issues(mesh)))

    def test_detect_below_bed(self):
        p = default_params().copy(width_mm=20, height_mm=20, px_per_mm=1.0)
        plan = geometry.plan_grid(p)
        mesh = geometry.build_mesh(plan, _texture(plan.rows, plan.cols), p)
        mesh.vertices[:, 2] -= 1.0
        self.assertTrue(any("Z<0" in i for i in geometry.mesh_issues(mesh)))


if __name__ == "__main__":
    unittest.main()
