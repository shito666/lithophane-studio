"""三种预览渲染: 立体(连续曲面着色) / 平面(厚度灰阶) / 背光(透光模拟)。

立体预览不再用"一个三角面一个颜色"的方式(那样会看到一块块多边形), 而是按**逐像素
法线**对高度场做连续着色 —— 和 MakerWorld 的透光浮雕预览是一个思路: 表面是连续的曲面,
放大也不会出现多面体的棱面感。

只依赖 numpy + Pillow, 不依赖 GUI, 可以脱离界面单独测试和导出图片。
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import image_ops
from .geometry import GridPlan, sample_bilinear

__all__ = ["render_relief", "render_flat", "render_backlight", "make_canvas",
           "shape_mask", "fit_transform", "load_ui_font", "DEFAULT_VIEW"]

BG_TOP = (30, 34, 44)
BG_BOTTOM = (12, 13, 17)
MATERIAL = np.array([236, 228, 208], dtype=np.float64)   # 米白 PLA
LIGHT_DIR = np.array([-0.45, 0.55, 0.70])
FILL_DIR = np.array([0.55, -0.25, 0.35])
# 默认视角: 稍微侧一点看, 既有立体感又不会把圆盘压得太扁
DEFAULT_VIEW = {"yaw": 24.0, "pitch": 14.0, "zoom": 1.0, "panX": 0.0, "panY": 0.0}


# --------------------------------------------------------------------------------------
# 画布工具
# --------------------------------------------------------------------------------------
def make_canvas(size: int) -> Image.Image:
    """竖直渐变背景。"""
    top = np.array(BG_TOP, dtype=np.float32)
    bottom = np.array(BG_BOTTOM, dtype=np.float32)
    t = np.linspace(0.0, 1.0, size, dtype=np.float32)[:, None]
    rows = top[None, :] * (1 - t) + bottom[None, :] * t
    arr = np.repeat(rows[:, None, :], size, axis=1)
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def _model_size_mm(plan: GridPlan) -> tuple[float, float]:
    """模型在屏幕上的投影尺寸(曲面模式用弦长, 因为看到的宽度就是弦长)。"""
    if plan.mode == "circular":
        return plan.disk_radius * 2.0, plan.disk_radius * 2.0
    if plan.mode == "cylinder":
        r = plan.proj_radius or (plan.width / 2.0)
        return r * 2.0, plan.height
    if plan.mode == "curved" and plan.curve_radius > 1e-6:
        chord = 2.0 * plan.curve_radius * math.sin(math.radians(plan.curve_angle) / 2.0)
        return abs(chord), plan.height
    return plan.width, plan.height


def fit_transform(plan: GridPlan, size: int, margin: int = 26, view: dict | None = None) -> dict:
    """把模型按比例放进 size×size 画布(支持缩放/平移/旋转)。"""
    view = view or {}
    zoom = float(view.get("zoom", 1.0) or 1.0)
    pan_x = float(view.get("panX", 0.0) or 0.0)
    pan_y = float(view.get("panY", 0.0) or 0.0)
    yaw = math.radians(float(view.get("yaw", DEFAULT_VIEW["yaw"]) or 0.0))
    pitch = math.radians(float(view.get("pitch", DEFAULT_VIEW["pitch"]) or 0.0))
    w_mm, h_mm = _model_size_mm(plan)
    avail = size - 2 * margin
    scale = avail / max(w_mm, h_mm, 1e-6) * zoom
    # 旋转后模型在屏幕上会变窄(正交投影); 画面本身不裁切, 只是整体压窄
    w_px = max(2, int(round(w_mm * scale * max(0.25, abs(math.cos(yaw))))))
    h_px = max(2, int(round(h_mm * scale * max(0.25, abs(math.cos(pitch))))))
    return {
        "w_mm": w_mm, "h_mm": h_mm, "w_px": w_px, "h_px": h_px, "scale": scale,
        "x0": int(round((size - w_px) / 2 + pan_x)),
        "y0": int(round((size - h_px) / 2 + pan_y)),
        "size": size,
    }


def shape_mask(plan: GridPlan, size: int, margin: int = 26,
               view: dict | None = None) -> np.ndarray:
    """形状遮罩(True = 该像素属于模型)。"""
    tr = fit_transform(plan, size, margin, view)
    yy, xx = np.mgrid[0:size, 0:size]
    cx = tr["x0"] + tr["w_px"] / 2.0
    cy = tr["y0"] + tr["h_px"] / 2.0
    if plan.mode == "circular":
        rx = max(1e-6, tr["w_px"] / 2.0)
        ry = max(1e-6, tr["h_px"] / 2.0)
        d = np.hypot((xx - cx) / rx, (yy - cy) / ry)
        mask = d <= 1.0
        if plan.hole_radius > 1e-9:
            mask &= d >= plan.hole_radius / max(1e-9, plan.disk_radius)
        return mask
    mask = np.zeros((size, size), dtype=bool)
    x0, y0 = max(0, tr["x0"]), max(0, tr["y0"])
    x1, y1 = min(size, tr["x0"] + tr["w_px"]), min(size, tr["y0"] + tr["h_px"])
    if x1 > x0 and y1 > y0:
        mask[y0:y1, x0:x1] = True
    return mask


def load_ui_font(size: int = 13):
    """尽量找一个能显示中文的字体; 找不到就退回默认字体。"""
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc",
                 "NotoSansCJK-Regular.ttc", "DejaVuSans.ttf"):
        for base in (r"C:\Windows\Fonts", "/usr/share/fonts", "/System/Library/Fonts",
                     "/Library/Fonts"):
            path = f"{base}/{name}"
            try:
                return ImageFont.truetype(path, size)
            except (OSError, IOError):
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # 老版本 Pillow
        return ImageFont.load_default()


def _screen_uv(plan: GridPlan, tr: dict, size: int, view: dict):
    """屏幕像素 -> 模型贴图归一化坐标 (u, v)。

    曲面模式把屏幕上的弦长坐标反算成弧长坐标, 所以弧面上的画面不会被左右拉伸。
    """
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    x_norm = (xx + 0.5 - tr["x0"]) / max(1.0, tr["w_px"]) - 0.5     # -0.5 ~ 0.5
    y_norm = 0.5 - (yy + 0.5 - tr["y0"]) / max(1.0, tr["h_px"])
    if plan.mode == "cylinder":
        # 环形灯罩: 屏幕横向只能看到正面的半圈, 反算成圆周角度
        r = max(1e-6, plan.proj_radius or (plan.width / 2.0))
        theta_view = np.arcsin(np.clip(x_norm * tr["w_mm"] / r, -1.0, 1.0))
        yaw = math.radians(float(view.get("yaw", DEFAULT_VIEW["yaw"]) or 0.0))
        u = (theta_view / (2.0 * math.pi) + yaw / (2.0 * math.pi)) % 1.0
    elif plan.mode == "curved" and plan.curve_radius > 1e-6:
        x_mm = x_norm * tr["w_mm"]
        theta = np.arcsin(np.clip(x_mm / plan.curve_radius, -1.0, 1.0))
        u = 0.5 + (theta * plan.curve_radius) / max(1e-6, plan.width)
    else:
        u = 0.5 + x_norm
    v = 0.5 + y_norm
    return u, v


def _visible_mask(plan: GridPlan, size: int, margin: int, view: dict,
                  u: np.ndarray, v: np.ndarray) -> np.ndarray:
    return (shape_mask(plan, size, margin, view)
            & (u >= 0.0) & (u <= 1.0) & (v >= 0.0) & (v <= 1.0))


# --------------------------------------------------------------------------------------
# 立体预览: 连续曲面着色
# --------------------------------------------------------------------------------------
def render_relief(thickness: np.ndarray, plan: GridPlan, size: int = 560,
                  margin: int = 26, view: dict | None = None,
                  material: np.ndarray | None = None, smooth: float = 0.6) -> Image.Image:
    """把厚度场当作连续曲面, 逐像素算法线并着色(不会出现多面体的棱面)。"""
    view = dict(view or {})
    T = np.asarray(thickness, dtype=np.float64)
    rows, cols = T.shape
    w_mm, h_mm = _model_size_mm(plan)
    dx = w_mm / max(1, cols - 1)
    if plan.mode == "cylinder":
        # 贴图横向对应的是圆周长, 不是投影宽度
        r = max(1e-6, plan.proj_radius or (plan.width / 2.0))
        dx = 2.0 * math.pi * r / max(1, cols - 1)
    dy = h_mm / max(1, rows - 1)

    # 轻微平滑后再求梯度: 更像真实透光浮雕(光线在材料里会散开), 预览也不会有噪点
    base = image_ops.gaussian_blur(T.astype(np.float32), smooth) if smooth > 0.01 else T
    gy, gx = np.gradient(np.asarray(base, dtype=np.float64), dy, dx)

    if plan.mode == "curved" and plan.curve_radius > 1e-6:
        s = ((np.arange(cols) + 0.5) / cols - 0.5) * plan.width      # 弧长坐标
        theta = s / plan.curve_radius
        gx = gx - plan.curve_direction * np.sin(theta)[None, :]      # 底板曲率带来的整体倾斜

    tr = fit_transform(plan, size, margin, view)
    u, v = _screen_uv(plan, tr, size, view)
    uu, vv = np.clip(u, 0, 1), np.clip(v, 0, 1)

    gxs = sample_bilinear(gx, uu, vv)
    gys = sample_bilinear(gy, uu, vv)
    if plan.mode == "cylinder":
        # 圆柱面: 底法线是径向, 横向是切向, 竖向还是 Z
        r = max(1e-6, plan.proj_radius or (plan.width / 2.0))
        taper_slope = (float(getattr(plan, "taper", 1.0) or 1.0) - 1.0) * r / max(1e-6, plan.height)
        phi = 2.0 * math.pi * uu
        cos_p, sin_p = np.cos(phi), np.sin(phi)
        normals = np.stack([
            cos_p - gxs * (-sin_p),
            sin_p - gxs * cos_p,
            -(taper_slope + gys),
        ], axis=-1)
    else:
        normals = np.stack([-gxs, -gys, np.ones_like(gxs)], axis=-1)
    normals /= (np.linalg.norm(normals, axis=-1, keepdims=True) + 1e-12)

    yaw = math.radians(float(view.get("yaw", DEFAULT_VIEW["yaw"]) or 0.0))
    pitch = math.radians(float(view.get("pitch", DEFAULT_VIEW["pitch"]) or 0.0))
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    rot = (np.array([[1.0, 0.0, 0.0], [0.0, cp, -sp], [0.0, sp, cp]])
           @ np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]]))
    nv = normals @ rot.T

    light = LIGHT_DIR / np.linalg.norm(LIGHT_DIR)
    fill = FILL_DIR / np.linalg.norm(FILL_DIR)
    half = light + np.array([0.0, 0.0, 1.0])
    half /= np.linalg.norm(half)
    lam = np.clip(nv @ light, 0.0, 1.0)
    fil = np.clip(nv @ fill, 0.0, 1.0)
    spec = np.clip(nv @ half, 0.0, 1.0) ** 24
    shade = 0.20 + 0.72 * lam + 0.16 * fil

    mat = MATERIAL if material is None else np.asarray(material, dtype=np.float64)
    rgb = shade[..., None] * mat[None, None, :] + (spec * 0.35 * 255.0)[..., None]

    mask = _visible_mask(plan, size, margin, view, u, v)
    arr = np.asarray(make_canvas(size)).copy()
    if mask.any():
        arr[mask] = np.clip(rgb[mask], 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, "RGB")

    draw = ImageDraw.Draw(img)
    _draw_outline(draw, plan, tr, mask)
    _draw_scale(draw, tr, size)
    return img


# --------------------------------------------------------------------------------------
# 平面预览(厚度灰阶)
# --------------------------------------------------------------------------------------
def render_flat(thickness: np.ndarray, plan: GridPlan, size: int = 560,
                margin: int = 26, view: dict | None = None) -> Image.Image:
    view = dict(view or {})
    thick = np.asarray(thickness, dtype=np.float32)
    tr = fit_transform(plan, size, margin, view)
    tmin, tmax = float(thick.min()), float(thick.max())
    span = max(1e-6, tmax - tmin)

    u, v = _screen_uv(plan, tr, size, view)
    gray = 255.0 * (1.0 - (sample_bilinear(thick, np.clip(u, 0, 1), np.clip(v, 0, 1)) - tmin) / span)
    mask = _visible_mask(plan, size, margin, view, u, v)

    arr = np.asarray(make_canvas(size)).copy()
    if mask.any():
        grey = np.clip(gray, 0, 255).astype(np.uint8)
        arr[mask] = np.repeat(grey[mask][:, None], 3, axis=1)
    img = Image.fromarray(arr, "RGB")

    draw = ImageDraw.Draw(img)
    _draw_outline(draw, plan, tr, mask)
    _draw_scale(draw, tr, size)
    return img


# --------------------------------------------------------------------------------------
# 背光预览(透光模拟)
# --------------------------------------------------------------------------------------
def render_backlight(thickness: np.ndarray, plan: GridPlan, size: int = 560,
                     margin: int = 26, intensity: float = 1.0,
                     light_color: tuple[int, int, int] = (255, 240, 214),
                     glow: bool = True, view: dict | None = None) -> Image.Image:
    view = dict(view or {})
    thick = np.asarray(thickness, dtype=np.float32)
    tr = fit_transform(plan, size, margin, view)
    tmin, tmax = float(thick.min()), float(thick.max())
    span = max(1e-6, tmax - tmin)

    u, v = _screen_uv(plan, tr, size, view)
    norm = (sample_bilinear(thick, np.clip(u, 0, 1), np.clip(v, 0, 1)) - tmin) / span
    trans = np.exp(-2.2 * norm)
    lo, hi = float(trans.min()), float(trans.max())
    trans = np.power((trans - lo) / max(1e-6, hi - lo), 0.85) * float(intensity)
    mask = _visible_mask(plan, size, margin, view, u, v)

    light = np.array(light_color, dtype=np.float64) / 255.0
    rgb = np.clip(trans[..., None] * light[None, None, :] * 255.0, 0, 255).astype(np.uint8)
    tile = Image.fromarray(rgb, "RGB")
    if glow:
        tile = Image.blend(tile, tile.filter(ImageFilter.GaussianBlur(max(2.0, size / 140.0))), 0.45)

    img = Image.new("RGB", (size, size), (6, 6, 8))
    img.paste(tile, (0, 0), Image.fromarray((mask * 255).astype(np.uint8), "L"))

    draw = ImageDraw.Draw(img)
    _draw_outline(draw, plan, tr, mask, color=(70, 70, 78))
    _draw_scale(draw, tr, size, color=(150, 150, 158))
    return img


# --------------------------------------------------------------------------------------
# 装饰
# --------------------------------------------------------------------------------------
def _draw_outline(draw: ImageDraw.ImageDraw, plan: GridPlan, tr: dict, mask: np.ndarray,
                  color: tuple[int, int, int] = (120, 120, 130)) -> None:
    if plan.mode == "circular":
        cx = tr["x0"] + tr["w_px"] / 2.0
        cy = tr["y0"] + tr["h_px"] / 2.0
        rx, ry = tr["w_px"] / 2.0, tr["h_px"] / 2.0
        draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=color, width=1)
        if plan.hole_radius > 1e-9:
            ratio = plan.hole_radius / max(1e-9, plan.disk_radius)
            draw.ellipse([cx - rx * ratio, cy - ry * ratio,
                          cx + rx * ratio, cy + ry * ratio], outline=color, width=1)
    else:
        draw.rectangle([tr["x0"], tr["y0"], tr["x0"] + tr["w_px"] - 1,
                        tr["y0"] + tr["h_px"] - 1], outline=color, width=1)


def _draw_scale(draw: ImageDraw.ImageDraw, tr: dict, size: int,
                color: tuple[int, int, int] = (170, 170, 180)) -> None:
    """右下角比例尺: 自动选一个好看的整数毫米长度。"""
    font = load_ui_font(12)
    target_px = size * 0.22
    raw_mm = target_px / tr["scale"]
    nice = [1, 2, 5, 10, 20, 25, 50, 100, 200]
    mm = min(nice, key=lambda v: abs(v - raw_mm))
    length = mm * tr["scale"]
    x1 = size - 18
    x0 = x1 - length
    y = size - 16
    draw.line([x0, y, x1, y], fill=color, width=2)
    draw.line([x0, y - 4, x0, y + 4], fill=color, width=2)
    draw.line([x1, y - 4, x1, y + 4], fill=color, width=2)
    draw.text(((x0 + x1) / 2 - 10, y - 16), f"{mm} mm", fill=color, font=font)
