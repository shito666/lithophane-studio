"""网格生成: 平面 / 曲面 / 圆形 三种成型模式。

所有面都由统一的"上下表面 + 侧壁"思路生成, 保证模型是**封闭且法线朝外**的流形,
这样切片软件(Bambu Studio / Orca / Cura / PrusaSlicer)才不会报错。

坐标: X 向右, Y 向上, Z 指向观察者。背面 Z=0(贴打印床), 正面 Z=厚度。
亮度数组第 0 行 = 模型最下方一行。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .i18n import T
from .image_ops import thickness_from_luminance
from .params import Params, normalize_params

__all__ = ["Mesh", "GridPlan", "plan_grid", "build_mesh", "sample_bilinear",
           "mesh_issues", "estimate_triangles"]


# --------------------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------------------
@dataclass
class Mesh:
    vertices: np.ndarray            # (N,3) float64
    triangles: np.ndarray           # (M,3) int64
    meta: dict = field(default_factory=dict)

    @property
    def n_verts(self) -> int:
        return int(self.vertices.shape[0])

    @property
    def n_tris(self) -> int:
        return int(self.triangles.shape[0])

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        return self.vertices.min(axis=0), self.vertices.max(axis=0)

    def volume(self) -> float:
        """散度定理求有向体积, 法线朝外时为正。"""
        v = self.vertices
        t = self.triangles
        a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
        return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)

    def stats(self) -> dict:
        lo, hi = self.bounds()
        return {
            "verts": self.n_verts,
            "tris": self.n_tris,
            "size_x": float(hi[0] - lo[0]),
            "size_y": float(hi[1] - lo[1]),
            "size_z": float(hi[2] - lo[2]),
            "z_min": float(lo[2]),
            "volume": self.volume(),
        }


@dataclass
class GridPlan:
    mode: str = "flat"
    cols: int = 100
    rows: int = 100
    width: float = 100.0
    height: float = 100.0
    curve_radius: float = 0.0      # 曲面实际使用的半径
    curve_angle: float = 0.0       # 曲面实际张角(度)
    curve_direction: int = 1       # +1 外凸, -1 内凹
    disk_radius: float = 0.0       # 圆形半径
    hole_radius: float = 0.0
    rings: int = 0                 # 圆形: 半径方向分段
    segments: int = 0              # 圆形: 圆周方向分段
    taper: float = 1.0             # 环形灯罩: 顶部直径 / 底部直径
    proj_radius: float = 0.0       # 环形灯罩: 预览用的外半径
    texture_side: int = 0          # 圆形: 方形贴图边长
    px_per_mm: float = 2.5
    notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------------------
# 采样工具
# --------------------------------------------------------------------------------------
def sample_bilinear(tex: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """在 [0,1]² 上双线性采样; v=0 对应数组第 0 行(即模型最下方)。"""
    h, w = tex.shape
    x = np.clip(np.asarray(u, dtype=np.float64), 0.0, 1.0) * (w - 1)
    y = np.clip(np.asarray(v, dtype=np.float64), 0.0, 1.0) * (h - 1)
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = (x - x0).astype(np.float32)
    fy = (y - y0).astype(np.float32)
    t00 = tex[y0, x0]
    t10 = tex[y0, x1]
    t01 = tex[y1, x0]
    t11 = tex[y1, x1]
    top = t00 * (1.0 - fx) + t10 * fx
    bot = t01 * (1.0 - fx) + t11 * fx
    return (top * (1.0 - fy) + bot * fy).astype(np.float32)


# --------------------------------------------------------------------------------------
# 网格规划
# --------------------------------------------------------------------------------------
def estimate_triangles(plan: GridPlan) -> int:
    if plan.mode == "circular":
        quads = plan.rings * plan.segments            # 正面 + 背面 -> 每个 quad 2 个三角形
        return int(quads * 4 + plan.segments * 4)
    quads = (plan.rows - 1) * (plan.cols - 1)
    walls = 2 * ((plan.rows - 1) + (plan.cols - 1)) * 2
    return int(quads * 4 + walls)


def plan_grid(params: Params, cap: int | None = None) -> GridPlan:
    """根据参数计算采样网格尺寸。

    cap: 预览用的最大采样数(沿最长方向), None 表示按参数满配。
    """
    p = normalize_params(params)
    ppm = float(p.px_per_mm)
    plan = GridPlan(mode=p.output_mode, width=float(p.width_mm), height=float(p.height_mm),
                    px_per_mm=ppm)

    if p.output_mode == "curved":
        radius = max(5.0, float(p.curve_radius_mm))
        if p.curve_angle_deg > 0.01:
            angle = math.radians(min(170.0, float(p.curve_angle_deg)))
            radius = plan.width / max(1e-6, angle)
            plan.notes.append(T('按张角 {0:g}° 反算半径 {1:.1f}mm').format(p.curve_angle_deg, radius))
        else:
            angle = plan.width / radius
            if math.degrees(angle) > 170.0:
                angle = math.radians(170.0)
                radius = plan.width / angle
                plan.notes.append(T('宽度/半径组合张角超过 170°, 已自动增大半径避免自相交'))
        plan.curve_radius = radius
        plan.curve_angle = math.degrees(angle)
        plan.curve_direction = -1 if p.curve_direction == "in" else 1

    if p.output_mode == "cylinder":
        # 环形灯罩: 图片绕筒身一圈, u = 角度, v = 高度
        t_mid = (p.min_thickness + p.max_thickness) / 2.0
        r_out = plan.width / 2.0 + t_mid
        circumference = 2.0 * math.pi * r_out
        cols = int(np.clip(round(circumference * ppm), 16, 4000))
        rows = int(np.clip(round(plan.height * ppm), 8, 2400))
        guard = 0
        while (rows - 1) * (cols - 1) * 4 > p.max_triangles and max(rows, cols) > 16 and guard < 200:
            rows = max(8, int(rows * 0.9))
            cols = max(16, int(cols * 0.9))
            guard += 1
        if cap:
            longest = max(rows, cols)
            if longest > cap:
                s = cap / float(longest)
                rows = max(8, int(round(rows * s)))
                cols = max(16, int(round(cols * s)))
        plan.rows, plan.cols = rows, cols
        plan.taper = float(np.clip(p.taper, 0.4, 1.6))
        plan.proj_radius = r_out
        return plan

    if p.output_mode == "circular":
        plan.disk_radius = plan.width / 2.0
        plan.hole_radius = min(float(p.hole_mm) / 2.0, plan.disk_radius * 0.9)
        rings = int(round((plan.disk_radius - plan.hole_radius) * ppm))
        segments = int(round(2.0 * math.pi * plan.disk_radius * ppm))
        plan.rings = int(np.clip(rings, 4, 800))
        plan.segments = int(np.clip(segments, 24, 1440))
        # 三角形上限(每个采样方格正反共 4 个三角形)
        guard = 0
        while plan.rings * plan.segments * 4 > p.max_triangles and plan.rings > 8 and guard < 64:
            plan.rings = max(8, int(plan.rings * 0.85))
            plan.segments = max(32, int(plan.segments * 0.85))
            guard += 1
        if cap:
            if plan.rings > cap:
                plan.rings = cap
            plan.segments = max(32, min(plan.segments, cap * 3))
        # 保证圆周分段是 4 的倍数: 让 0°/90°/180°/270° 都落在顶点上,
        # 这样圆盘的外接包围盒正好等于直径(否则会小一点点, 影响装灯座)
        plan.segments = max(24, int(math.ceil(plan.segments / 4.0)) * 4)
        plan.texture_side = int(np.clip(plan.rings * 2, 64, 2048))
        return plan

    cols = int(round(plan.width * ppm))
    rows = int(round(plan.height * ppm))
    cols = int(np.clip(cols, 8, 2400))
    rows = int(np.clip(rows, 8, 2400))
    while (rows - 1) * (cols - 1) * 4 > p.max_triangles and max(rows, cols) > 16:
        rows = max(8, int(rows * 0.9))
        cols = max(8, int(cols * 0.9))
        plan.notes.append(T('已按最大三角面数自动降低采样密度'))
    if cap:
        longest = max(rows, cols)
        if longest > cap:
            scale = cap / float(longest)
            rows = max(8, int(round(rows * scale)))
            cols = max(8, int(round(cols * scale)))
    plan.rows, plan.cols = rows, cols
    return plan


# --------------------------------------------------------------------------------------
# 面片工具
# --------------------------------------------------------------------------------------
def _quad_faces(idx: np.ndarray, flip: bool = False) -> np.ndarray:
    rows, cols = idx.shape
    i = np.arange(rows - 1)[:, None]
    j = np.arange(cols - 1)[None, :]
    a = idx[i, j]
    b = idx[i, j + 1]
    c = idx[i + 1, j + 1]
    d = idx[i + 1, j]
    f1 = np.stack([a, b, c], axis=-1).reshape(-1, 3)
    f2 = np.stack([a, c, d], axis=-1).reshape(-1, 3)
    if flip:
        f1 = f1[:, ::-1]
        f2 = f2[:, ::-1]
    return np.concatenate([f1, f2], axis=0)


def _wall_faces(front_a: np.ndarray, front_b: np.ndarray,
                back_a: np.ndarray, back_b: np.ndarray) -> np.ndarray:
    """侧壁: A->B 方向需满足 d = outward × ẑ, 生成的两个三角形法线正好朝外。"""
    t1 = np.stack([front_a, front_b, back_b], axis=-1)
    t2 = np.stack([front_a, back_b, back_a], axis=-1)
    return np.concatenate([t1, t2], axis=0)


def _rect_walls(idx: np.ndarray, n_front: int) -> np.ndarray:
    rows, cols = idx.shape
    back = idx + n_front
    parts = []

    i = np.arange(rows - 1)
    parts.append(_wall_faces(idx[i, 0], idx[i + 1, 0], back[i, 0], back[i + 1, 0]))       # 左 (-X)
    parts.append(_wall_faces(idx[i + 1, cols - 1], idx[i, cols - 1],
                             back[i + 1, cols - 1], back[i, cols - 1]))                  # 右 (+X)
    j = np.arange(cols - 1)
    parts.append(_wall_faces(idx[0, j + 1], idx[0, j], back[0, j + 1], back[0, j]))       # 下 (-Y)
    parts.append(_wall_faces(idx[rows - 1, j], idx[rows - 1, j + 1],
                             back[rows - 1, j], back[rows - 1, j + 1]))                  # 上 (+Y)
    return np.concatenate(parts, axis=0)


# --------------------------------------------------------------------------------------
# 三种模式
# --------------------------------------------------------------------------------------
def _build_rect(plan: GridPlan, thickness: np.ndarray) -> Mesh:
    rows, cols = thickness.shape
    xs = np.linspace(-plan.width / 2.0, plan.width / 2.0, cols)
    ys = np.linspace(-plan.height / 2.0, plan.height / 2.0, rows)
    X, Y = np.meshgrid(xs, ys)

    if plan.mode == "curved":
        theta = (X / plan.curve_radius).astype(np.float64)
        if plan.curve_direction > 0:  # 外凸: 中间最高, 边缘落在床上
            top = plan.curve_radius * (1.0 - math.cos(plan.curve_angle * math.pi / 360.0))
            Zb = top - plan.curve_radius * (1.0 - np.cos(theta))
        else:                          # 内凹: 中间落在床上, 边缘翘起
            Zb = plan.curve_radius * (1.0 - np.cos(theta))
        X = plan.curve_radius * np.sin(theta)
    else:
        Zb = np.zeros_like(X)

    front = np.column_stack([X.ravel(), Y.ravel(), (Zb + thickness).ravel()])
    back = np.column_stack([X.ravel(), Y.ravel(), Zb.ravel()])
    vertices = np.vstack([front, back])

    n_front = rows * cols
    idx = np.arange(n_front, dtype=np.int64).reshape(rows, cols)
    faces = [
        _quad_faces(idx, flip=False),                  # 正面 (+Z 一侧)
        _quad_faces(idx + n_front, flip=True),         # 背面
        _rect_walls(idx, n_front),                     # 四边侧壁
    ]
    return Mesh(vertices, np.concatenate(faces, axis=0), _rect_meta(plan, thickness))


def _rect_meta(plan: GridPlan, thickness: np.ndarray) -> dict:
    return {
        "mode": plan.mode,
        "grid": [int(thickness.shape[0]), int(thickness.shape[1])],
        "curve_radius": round(plan.curve_radius, 3),
        "curve_angle": round(plan.curve_angle, 3),
        "notes": list(plan.notes),
    }


def _build_disc(plan: GridPlan, texture: np.ndarray) -> Mesh:
    """圆盘: 极坐标网格 + 圆心三角扇(无孔) 或 中心通孔内壁(有孔)。"""
    rings, segs = plan.rings, plan.segments
    r_in, r_out = plan.hole_radius, plan.disk_radius
    has_center = r_in <= 1e-9

    if has_center:
        # 没有中心孔时, 半径环从 r_out/rings 开始, 圆心单独用一个顶点,
        # 这样不会出现半径为 0 的一圈重合顶点(那会产生大量退化三角形)。
        n_ring = max(2, rings)
        radii = r_out * (np.arange(n_ring) + 1.0) / n_ring
    else:
        radii = np.linspace(r_in, r_out, rings + 1)
        n_ring = radii.shape[0]

    theta = np.arange(segs) * (2.0 * math.pi / segs)
    R = radii[:, None]
    T = theta[None, :]
    u = 0.5 + 0.5 * (R / r_out) * np.cos(T)
    v = 0.5 + 0.5 * (R / r_out) * np.sin(T)
    lum = sample_bilinear(texture, u, v)
    thick = thickness_from_luminance(lum, plan_min(plan), plan_max(plan))

    X = R * np.cos(T)
    Y = R * np.sin(T)
    front = np.column_stack([X.ravel(), Y.ravel(), thick.ravel()])
    back = np.column_stack([X.ravel(), Y.ravel(), np.zeros_like(X).ravel()])
    n_front = front.shape[0]
    idx = np.arange(n_front, dtype=np.int64).reshape(n_ring, segs)
    b_off = n_front

    j2 = (np.arange(segs) + 1) % segs
    jj = np.arange(segs)[None, :]
    bands = n_ring - 1
    ip = np.arange(bands)[:, None]

    a = idx[ip, jj]
    b = idx[ip, j2]
    c = idx[ip + 1, j2]
    d = idx[ip + 1, jj]
    front_faces = np.concatenate([
        np.stack([a, c, b], axis=-1).reshape(-1, 3),     # 圆盘正面: 反向绕序才得到 +Z
        np.stack([a, d, c], axis=-1).reshape(-1, 3),
    ], axis=0)
    back_faces = np.concatenate([
        np.stack([a + b_off, b + b_off, c + b_off], axis=-1).reshape(-1, 3),
        np.stack([a + b_off, c + b_off, d + b_off], axis=-1).reshape(-1, 3),
    ], axis=0)

    faces_extra = []
    if has_center:
        center = np.array([[0.0, 0.0, float(thick[0].mean())]])
        center_back = np.array([[0.0, 0.0, 0.0]])
        center_i = 2 * n_front           # front: [0,n)  back: [n,2n)  center: 2n  center_back: 2n+1
        center_back_i = 2 * n_front + 1
        ring0 = idx[0, :]
        faces_extra.append(np.stack([np.full(segs, center_i), ring0, ring0[j2]], axis=-1))
        faces_extra.append(np.stack([np.full(segs, center_back_i), ring0[j2] + b_off,
                                     ring0 + b_off], axis=-1))
        vertices = np.vstack([front, back, center, center_back])
    else:
        # 中心通孔: 内壁
        faces_extra.append(_wall_faces(idx[0, jj].ravel(), idx[0, j2].ravel(),
                                       (idx[0, jj] + b_off).ravel(), (idx[0, j2] + b_off).ravel()))
        vertices = np.vstack([front, back])

    outer = np.arange(segs)
    jm = (outer - 1) % segs
    outer_wall = _wall_faces(idx[n_ring - 1, outer], idx[n_ring - 1, jm],
                             (idx[n_ring - 1, outer] + b_off), (idx[n_ring - 1, jm] + b_off))

    faces = [front_faces, back_faces, outer_wall] + faces_extra
    return Mesh(vertices, np.concatenate(faces, axis=0), {
        "mode": "circular",
        "rings": int(n_ring),
        "segments": int(segs),
        "disk_radius": round(r_out, 3),
        "hole_radius": 0.0 if has_center else round(float(r_in), 3),
        "notes": list(plan.notes),
    })


# 圆形模式需要知道厚度上下限; 由 build_mesh 注入到 plan 上(避免再多传参数)
def plan_min(plan: GridPlan) -> float:
    return getattr(plan, "_min_t", 0.8)


def plan_max(plan: GridPlan) -> float:
    return getattr(plan, "_max_t", 3.0)


def to_standing(mesh: Mesh) -> Mesh:
    """把模型转成"竖着站在打印床上"的姿态(和 MakerWorld 导出的姿势一致)。

    变换: X 不变, 厚度方向 Z -> Y, 画面高度方向 Y -> Z, 最后平移到 Z>=0。
    """
    v = mesh.vertices.copy()
    lo, hi = v.min(axis=0), v.max(axis=0)
    out = np.column_stack([v[:, 0], hi[2] - v[:, 2], v[:, 1] - lo[1]])
    return Mesh(out, mesh.triangles.copy(), dict(mesh.meta, standing=True))


def sample_seamless(tex: np.ndarray, u: np.ndarray, v: np.ndarray,
                    band: float = 0.06) -> np.ndarray:
    """环形灯罩专用采样: 左右边缘在接缝处交叉淡化, 绕一圈不会出现明显接缝。"""
    u = np.asarray(u, dtype=np.float64)
    lum = sample_bilinear(tex, u, v)
    w = np.zeros_like(u)
    left = u < band
    right = u > 1.0 - band
    w[left] = 0.5 * (1.0 - u[left] / band)
    w[right] = 0.5 * (1.0 - (1.0 - u[right]) / band)
    if np.any(w > 0):
        other = np.where(left, u + 1.0, np.where(right, u - 1.0, u))
        lum = (1.0 - w) * lum + w * sample_bilinear(tex, np.clip(other, 0.0, 1.0), v)
    return lum.astype(np.float32)


def _build_cylinder(plan: GridPlan, texture: np.ndarray, params: Params) -> Mesh:
    """环形灯罩: 内壁是光滑圆柱(光从里面出来), 外壁厚度按图片变化。"""
    rows, cols = plan.rows, plan.cols
    height = plan.height
    r_in = plan.width / 2.0
    taper = float(getattr(plan, "taper", 1.0) or 1.0)
    theta = np.arange(cols) * (2.0 * math.pi / cols)
    z = np.linspace(0.0, height, rows)

    u = np.tile(theta[None, :] / (2.0 * math.pi), (rows, 1))
    v = np.tile((z / max(1e-6, height))[:, None], (1, cols))
    lum = sample_seamless(texture, u, v)
    thick = thickness_from_luminance(lum, plan_min(plan), plan_max(plan))

    # 底部半径 r_in, 顶部半径 r_in * taper (锥形灯罩)
    R = (r_in * (1.0 + (taper - 1.0) * (z / max(1e-6, height))))[:, None]
    cos_t, sin_t = np.cos(theta)[None, :], np.sin(theta)[None, :]
    inner = np.column_stack([(R * cos_t).ravel(), (R * sin_t).ravel(), np.repeat(z, cols)])
    R_out = R + thick
    outer = np.column_stack([(R_out * cos_t).ravel(), (R_out * sin_t).ravel(),
                             np.repeat(z, cols)])
    vertices = np.vstack([inner, outer])
    n_front = rows * cols

    idx_in = np.arange(n_front, dtype=np.int64).reshape(rows, cols)
    idx_out = idx_in + n_front
    i = np.arange(rows - 1)[:, None]
    j = np.arange(cols)[None, :]
    j2 = (j + 1) % cols

    # 外壁(法线朝外)
    a, b = idx_out[i, j], idx_out[i, j2]
    c, d = idx_out[i + 1, j2], idx_out[i + 1, j]
    outer_faces = np.concatenate([
        np.stack([a, b, c], axis=-1).reshape(-1, 3),
        np.stack([a, c, d], axis=-1).reshape(-1, 3)], axis=0)
    # 内壁(法线朝内 -> 反向绕序)
    a, b = idx_in[i, j], idx_in[i, j2]
    c, d = idx_in[i + 1, j2], idx_in[i + 1, j]
    inner_faces = np.concatenate([
        np.stack([a, c, b], axis=-1).reshape(-1, 3),
        np.stack([a, d, c], axis=-1).reshape(-1, 3)], axis=0)
    # 下环(法线 -Z) / 上环(法线 +Z)
    jj = np.arange(cols)
    j2b = (jj + 1) % cols
    bottom = np.concatenate([
        np.stack([idx_in[0, jj], idx_in[0, j2b], idx_out[0, j2b]], axis=-1).reshape(-1, 3),
        np.stack([idx_in[0, jj], idx_out[0, j2b], idx_out[0, jj]], axis=-1).reshape(-1, 3)],
        axis=0)
    top = np.concatenate([
        np.stack([idx_in[-1, jj], idx_out[-1, j2b], idx_in[-1, j2b]], axis=-1).reshape(-1, 3),
        np.stack([idx_in[-1, jj], idx_out[-1, jj], idx_out[-1, j2b]], axis=-1).reshape(-1, 3)],
        axis=0)

    return Mesh(vertices, np.concatenate([outer_faces, inner_faces, bottom, top], axis=0), {
        "mode": "cylinder",
        "grid": [int(rows), int(cols)],
        "diameter": round(r_in * 2.0, 3),
        "taper": round(taper, 3),
        "height": round(height, 3),
        "notes": list(plan.notes),
    })


def build_mesh(plan: GridPlan, texture: np.ndarray, params: Params) -> Mesh:
    """按 plan 生成网格。

    texture: 平面/曲面模式为 (rows, cols) 亮度图; 圆形模式为方形亮度贴图。
    """
    p = normalize_params(params)
    setattr(plan, "_min_t", float(p.min_thickness))
    setattr(plan, "_max_t", float(p.max_thickness))

    if plan.mode == "cylinder":
        mesh = _build_cylinder(plan, texture.astype(np.float32), p)
        mesh.meta.update({"min_thickness": float(p.min_thickness),
                          "max_thickness": float(p.max_thickness)})
        return mesh                      # 灯罩本来就是竖着的, 不需要再立起来

    if plan.mode == "circular":
        if abs(texture.shape[0] - texture.shape[1]) > 1:
            raise ValueError(T('圆形模式的贴图必须是正方形'))
        mesh = _build_disc(plan, texture.astype(np.float32))
        mesh.meta.update({"min_thickness": float(p.min_thickness),
                          "max_thickness": float(p.max_thickness)})
    else:
        border_px = int(round(p.border_mm * p.px_per_mm)) if p.border_mm > 0 else 0
        thickness = thickness_from_luminance(texture.astype(np.float32),
                                             p.min_thickness, p.max_thickness, border_px)
        mesh = _build_rect(plan, thickness)
        mesh.meta.update({"min_thickness": float(p.min_thickness),
                          "max_thickness": float(p.max_thickness),
                          "border_mm": float(p.border_mm)})

    if bool(getattr(p, "standing", False)):
        mesh = to_standing(mesh)
    return mesh


# --------------------------------------------------------------------------------------
# 网格自检
# --------------------------------------------------------------------------------------
def mesh_issues(mesh: Mesh, tol: float = 1e-6) -> list[str]:
    """返回网格问题列表(空 = 封闭流形、法线朝外、无退化面)。"""
    issues: list[str] = []
    v, t = mesh.vertices, mesh.triangles
    if t.shape[1] != 3:
        issues.append(T('三角形数组形状错误'))
        return issues
    if t.min() < 0 or t.max() >= v.shape[0]:
        issues.append(T('三角形索引越界'))
        return issues

    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    area2 = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    if (area2 < tol).any():
        issues.append(T('存在 {0} 个退化(零面积)三角形').format(int((area2 < tol).sum())))

    # 重复三角形用字典序排序比较(比 np.unique(axis=0) 快一个数量级)
    order = np.lexsort((t[:, 2], t[:, 1], t[:, 0]))
    ts = t[order]
    dup = int(np.all(ts[1:] == ts[:-1], axis=1).sum()) if ts.shape[0] > 1 else 0
    if dup:
        issues.append(T('存在 {0} 个重复三角形').format(dup))

    n = int(v.shape[0])
    edges = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]], axis=0).astype(np.int64)
    # 有向边: 每条应只出现一次(两次说明法线朝向不一致 / 非流形)
    dkey = np.sort(edges[:, 0] * n + edges[:, 1])
    same = int((dkey[1:] == dkey[:-1]).sum()) if dkey.shape[0] > 1 else 0
    if same:
        issues.append(T('有 {0} 条有向边被重复使用(法线不一致或非流形)').format(same))

    # 无向边: 每条应恰好被两个面共享(否则模型不封闭)
    lo = np.minimum(edges[:, 0], edges[:, 1])
    hi = np.maximum(edges[:, 0], edges[:, 1])
    ukey = np.sort(lo * n + hi)
    uniq, counts = np.unique(ukey, return_counts=True)
    bad = int((counts != 2).sum())
    if bad:
        issues.append(T('有 {0} 条边不是恰好被两个面共享(模型不封闭)').format(bad))

    vol = mesh.volume()
    if vol <= 0:
        issues.append(T('有向体积 {0:.4f} <= 0, 法线朝向可能反了').format(vol))
    if v[:, 2].min() < -1e-6:
        issues.append(T('存在 Z<0 的顶点 (zmin={0:.4f}), 模型会陷入打印床').format(v[:, 2].min()))
    return issues
