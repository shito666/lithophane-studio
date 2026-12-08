"""一站式流程: 图片 -> 纹理 -> 网格 -> 3MF / 预览。"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from . import image_ops, preview as preview_mod, threemf
from . import params as params_mod
from .geometry import GridPlan, Mesh, build_mesh, mesh_issues, plan_grid
from .i18n import T
from .params import SPEC_BY_KEY, Params, normalize_params, validate_params

__all__ = ["BuildResult", "prepare", "export_3mf", "render_preview", "generate",
           "PREVIEW_MODES", "PREVIEW_LABELS"]

PREVIEW_MODES = ("solid", "flat", "backlight")
PREVIEW_LABELS = {"solid": T('立体'), "flat": T('平面'), "backlight": T('背光')}

# 预览质量 -> 预览用的厚度场分辨率(越高越细腻, 浮雕像 MakerWorld 那样是连续曲面)
_QUALITY_2D = {"low": 640, "medium": 1024, "high": 1536}


@dataclass
class BuildResult:
    params: Params
    plan: GridPlan
    texture: np.ndarray
    thickness: np.ndarray
    mesh: Mesh | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def notes(self) -> list[str]:
        return list(self.plan.notes)

    def stats(self) -> dict:
        out = {
            "mode": self.plan.mode,
            "grid": list(self.thickness.shape),
            "texture": list(self.texture.shape),
            "thickness_mm": [round(float(self.thickness.min()), 3),
                             round(float(self.thickness.max()), 3)],
            "notes": self.notes,
            "warnings": self.warnings,
        }
        if self.mesh is not None:
            out.update(self.mesh.stats())
        return out


# --------------------------------------------------------------------------------------
def prepare(lum: np.ndarray, params: Params, cap: int | None = None,
            need_mesh: bool = True, crop=None) -> BuildResult:
    """生成纹理 + 厚度 + (可选)网格。cap 用于预览降采样。

    crop 是归一化选区 (x, y, 宽, 高), 原点在左上角; None / 整张图 = 不做裁剪。
    裁剪发生在最前面, 所以后面的"原图分辨率""比例不一致"提示算的都是**选中的那一块**。

    注意: 警告要基于**调用方传进来的原始参数**来生成 —— normalize_params 会自动
    修正问题(交换厚度、限制孔洞等), 如果之后才检查就什么都发现不了了。
    """
    raw = params
    p = normalize_params(params)
    if crop is not None and not params_mod.crop_is_full(crop):
        lum = image_ops.crop_luminance(lum, crop)
    plan = plan_grid(p, cap=cap)

    if plan.mode == "circular":
        side = plan.texture_side
        texture = image_ops.build_texture(
            lum, side, side, fit=p.fit_mode, blur_px=p.blur_px, sharpen_amount=p.sharpen,
            brightness=p.brightness, contrast=p.contrast, gamma=p.gamma, invert=p.invert,
            rotate_180=p.rotate_180)
        thickness = image_ops.thickness_from_luminance(texture, p.min_thickness, p.max_thickness)
    else:
        texture = image_ops.build_texture(
            lum, plan.cols, plan.rows, fit=p.fit_mode, blur_px=p.blur_px,
            sharpen_amount=p.sharpen, brightness=p.brightness, contrast=p.contrast,
            gamma=p.gamma, invert=p.invert, rotate_180=p.rotate_180)
        # 环形灯罩是绕一圈的, 左右两边会接在一起, 所以不能加"边框"(否则接缝处会出现一条竖带)
        border_px = (int(round(p.border_mm * p.px_per_mm))
                     if p.border_mm > 0 and plan.mode != "cylinder" else 0)
        thickness = image_ops.thickness_from_luminance(texture, p.min_thickness,
                                                       p.max_thickness, border_px)

    mesh = build_mesh(plan, texture, p) if need_mesh else None
    warnings = _collect_warnings(raw, p, plan.notes)
    # 原图比模型采样细很多时提醒: 细线条会被平均掉(表现为局部小黑点 / 细线消失)
    lum_arr = np.asarray(lum)
    if lum_arr.ndim == 2 and lum_arr.size:
        img_ppm = max(lum_arr.shape) / max(1e-6, max(p.width_mm, p.height_mm))
        if img_ppm > p.px_per_mm * 1.8 and p.px_per_mm < 6.0:
            warnings.append(
                T('原图分辨率约 {0:.1f} 点/mm, 高于当前细节密度 {1:g} 点/mm, 细线条可能丢失(建议提到 {2:d} 左右, 或用「一键匹配最佳设置」)。').format(img_ppm, p.px_per_mm, min(6, math.ceil(img_ppm))))
        # 图片比例和模型比例不一致时, 无论怎么适配都会"裁掉画面"或者"留下空白边"
        if p.fit_mode in ("contain", "cover"):
            mismatch = params_mod.aspect_mismatch(lum_arr.shape[1], lum_arr.shape[0],
                                                  p.width_mm, p.height_mm)
            if mismatch > 0.02:
                img_a = params_mod.aspect_of(lum_arr.shape[1], lum_arr.shape[0])
                model_a = params_mod.aspect_of(p.width_mm, p.height_mm)
                how = (T('「裁剪填满」会裁掉约 {0:.0f}% 的画面').format(mismatch * 100)
                       if p.fit_mode == "cover" else
                       T('「完整适应」会留下约 {0:.0f}% 的空白边').format(mismatch * 100))
                warnings.append(
                    T('原图比例 {0:.2f}:1 与模型比例 {1:.2f}:1 不一致, {2}; 重新载入图片会自动匹配尺寸, 或手动把宽/高调成 {3:.2f}:1。').format(img_a, model_a, how, img_a))
    result = BuildResult(params=p, plan=plan, texture=texture, thickness=thickness,
                         mesh=mesh, warnings=warnings)
    if mesh is not None:
        # 退化面在 3MF 里允许存在, 但会被记录; 中英文提示都要能过滤掉(见 i18n_en.json)
        issues = [i for i in mesh_issues(mesh)
                  if "退化" not in i and "degenerate" not in i.lower()]
        result.warnings.extend(issues)
    return result


def _collect_warnings(raw: Params, normalized: Params,
                      notes: list[str] | None = None) -> list[str]:
    """把"调用方给的参数有问题"和"规范化做了什么修正"都变成可读提示。"""
    messages: list[str] = list(notes or [])
    for msg in validate_params(raw):
        if msg not in messages:
            messages.append(msg)
    if raw is not normalized:
        fixed = [k for k in raw.as_dict()
                 if getattr(raw, k) != getattr(normalized, k)]
        if fixed:
            readable = T('、').join(T(SPEC_BY_KEY[k]["label"]) for k in fixed
                                    if k in SPEC_BY_KEY)
            note = T('参数已自动修正为合法值: {0}').format(readable)
            if note not in messages:
                messages.append(note)
    return messages


def load_image_luminance(source) -> np.ndarray:
    """source 可以是路径, 也可以是已经读好的亮度数组。"""
    if isinstance(source, np.ndarray):
        return source.astype(np.float32)
    return image_ops.load_luminance(str(source))


# --------------------------------------------------------------------------------------
def export_3mf(result: BuildResult, out_path: str) -> dict:
    if result.mesh is None:
        raise ValueError(T('该 BuildResult 没有网格, 请用 need_mesh=True 重新构建'))
    p = result.params
    report = threemf.write_3mf(
        out_path, result.mesh, title=p.title, author=p.author,
        precision=int(p.mesh_precision), compress=bool(p.zip_compress),
        level=int(p.zip_level))
    report["issues"] = mesh_issues(result.mesh)
    report["ok"] = not report["issues"]
    return report


# --------------------------------------------------------------------------------------
def render_preview(result: BuildResult, mode: str, lum: np.ndarray | None = None,
                   size: int = 560, view: dict | None = None) -> Image.Image:
    """渲染单个预览。mode ∈ {solid, flat, backlight}。view 支持 {yaw,pitch,zoom,panX,panY}。"""
    if mode not in PREVIEW_MODES:
        raise ValueError(T('未知预览模式: {0!r}').format(mode))
    if mode == "solid":
        return preview_mod.render_relief(result.thickness, result.plan,
                                         size=size, view=view)
    if mode == "flat":
        return preview_mod.render_flat(result.thickness, result.plan, size=size, view=view)
    return preview_mod.render_backlight(result.thickness, result.plan, size=size,
                                        intensity=result.params.light_intensity, view=view)


def preview_for(lum: np.ndarray, params: Params, mode: str, size: int = 560,
                view: dict | None = None, fast: bool = False, crop=None) -> Image.Image:
    """按需构建合适分辨率的模型并渲染预览(界面用)。

    立体预览现在是逐像素连续着色, 不需要网格, 所以只需要一张厚度场;
    分辨率取"模型自身分辨率"与画质上限的较小值, 预览就是打印出来的样子。
    fast=True 用于拖动过程中(降一档, 保证跟手)。
    """
    quality = params.preview_quality if params.preview_quality in _QUALITY_2D else "medium"
    long_mm = max(params.width_mm, params.height_mm)
    cap = min(_QUALITY_2D[quality], max(256, int(math.ceil(long_mm * params.px_per_mm))))
    if fast:
        cap = max(200, int(cap * 0.6))
    res = prepare(lum, params, cap=cap, need_mesh=False, crop=crop)
    return render_preview(res, mode, lum, size, view)


# --------------------------------------------------------------------------------------
def generate(source, params: Params, out_path: str | None = None,
             preview_dir: str | None = None,
             preview_modes: tuple[str, ...] = PREVIEW_MODES,
             preview_size: int = 640, crop=None) -> dict:
    """完整流程: 读图 -> (可选)裁出选区 -> 生成 3MF -> 导出预览图 -> 校验。"""
    lum = load_image_luminance(source)
    result = prepare(lum, params, need_mesh=True, crop=crop)
    summary: dict = {
        "ok": True,
        "stats": result.stats(),
        "warnings": list(result.warnings),
        "notes": list(result.notes),
        "previews": {},
    }

    if out_path:
        rep = export_3mf(result, out_path)
        summary["3mf"] = rep
        if not rep["ok"]:
            summary["ok"] = False
            summary["warnings"].extend(rep["issues"])

    if preview_dir:
        os.makedirs(preview_dir, exist_ok=True)
        for mode in preview_modes:
            img = preview_for(lum, result.params, mode, size=preview_size, crop=crop)
            path = os.path.join(preview_dir, f"preview_{mode}.png")
            img.save(path)
            summary["previews"][mode] = path

    return summary
