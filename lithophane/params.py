"""参数规格表 / 默认值 / 一键最佳匹配 / 还原。

界面、命令行、测试全部由 PARAM_SPECS 驱动, 保证三者永远不会走偏:
新增一个参数 = 在 SPECS 里加一行 + 在 Params 数据类加一个字段(测试会校验一致性)。
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field, fields, replace
from typing import Any

from .i18n import T

__all__ = [
    "PARAM_SPECS", "SPEC_BY_KEY", "Params", "DEFAULT_PARAMS",
    "default_params", "reset_params", "apply_overrides",
    "best_fit_params", "validate_params", "mode_choices",
    "SIZE_KEYS", "size_limits", "aspect_of", "long_edge",
    "fit_size_to_aspect", "auto_fit_size", "scaled_size", "aspect_mismatch",
    "CROP_KEYS", "FULL_CROP", "MIN_CROP", "MIN_CROP_PX",
    "normalize_crop", "crop_is_full", "crop_size_px", "crop_rect_px", "crop_box_px",
    "crop_aspect", "parse_crop", "describe_crop",
]

# --------------------------------------------------------------------------------------
# 参数表
# --------------------------------------------------------------------------------------
# kind: float / int / bool / choice / str
PARAM_SPECS: list[dict[str, Any]] = [
    # -------- 基础参数 --------
    dict(key="output_mode", label=T('输出模式'), kind="choice", basic=True, default="flat",
         choices=[("flat", T('平面')), ("curved", T('曲面')), ("circular", T('圆形')),
                  ("cylinder", T('环形灯罩'))],
         help=T('平面=经典直板；曲面=弧面；圆形=圆盘(可开中心孔)；环形灯罩=图片绕一圈的筒形灯罩(光从内部透出)。')),
    dict(key="width_mm", label=T('宽度 / 圆盘直径'), kind="float", basic=True, default=100.0,
         min=10.0, max=400.0, step=1.0, unit="mm",
         help=T('曲面模式下指弧长(图片印在弧面上的实际宽度), 投影宽度会更小。')),
    dict(key="height_mm", label=T('高度'), kind="float", basic=True, default=100.0,
         min=10.0, max=400.0, step=1.0, unit="mm"),
    dict(key="px_per_mm", label=T('细节密度'), kind="float", basic=True, default=10.0,
         min=0.5, max=16.0, step=0.25, unit=T('像素/mm'),
         help=T('每毫米的采样点数(=网格格子大小)。10 点/mm = 0.1mm 一格, 已经细过 0.4mm 喷嘴; MakerWorld 约 5.5 点/mm。调太小切片软件里就是一块块格子。')),
    dict(key="min_thickness", label=T('最薄处厚度'), kind="float", basic=True, default=0.8,
         min=0.2, max=2.5, step=0.1, unit="mm",
         help=T('白色/高光区域厚度。FDM 建议 ≥0.6, 光固化可到 0.3。')),
    dict(key="max_thickness", label=T('最厚处厚度'), kind="float", basic=True, default=3.0,
         min=0.4, max=8.0, step=0.1, unit="mm",
         help=T('黑色/暗部厚度。太厚会明显发暗, 3mm 左右通常最通透。')),
    dict(key="invert", label=T('反相(负片)'), kind="bool", basic=True, default=False,
         help=T('勾选后亮处变厚、暗处变薄。')),
    dict(key="fit_mode", label=T('图片适配'), kind="choice", basic=True, default="contain",
         choices=[("contain", T('完整适应(留白)')), ("cover", T('裁剪填满')), ("stretch", T('拉伸填满'))]),

    # -------- 高级参数 --------
    dict(key="border_mm", label=T('平面边框宽度'), kind="float", advanced=True, default=0.0,
         min=0.0, max=20.0, step=0.5, unit="mm",
         help=T('外圈固定为「最薄厚度」的边框, 可防止边缘过薄翘边。')),
    dict(key="brightness", label=T('亮度'), kind="float", advanced=True, default=0.0,
         min=-100.0, max=100.0, step=1.0),
    dict(key="contrast", label=T('对比度'), kind="float", advanced=True, default=0.0,
         min=-100.0, max=100.0, step=1.0),
    dict(key="gamma", label=T('伽马'), kind="float", advanced=True, default=1.0,
         min=0.2, max=3.0, step=0.05, help=T('>1 提亮中间调, <1 压暗中间调。')),
    dict(key="blur_px", label=T('平滑模糊'), kind="float", advanced=True, default=0.0,
         min=0.0, max=6.0, step=0.1, unit=T('采样像素')),
    dict(key="sharpen", label=T('锐化'), kind="float", advanced=True, default=0.0,
         min=0.0, max=2.0, step=0.05),
    dict(key="rotate_180", label=T('旋转 180°'), kind="bool", advanced=True, default=False),
    dict(key="curve_radius_mm", label=T('曲面半径'), kind="float", advanced=True, default=80.0,
         min=15.0, max=500.0, step=1.0, unit="mm", help=T('越小越弯。')),
    dict(key="curve_angle_deg", label=T('曲面张角'), kind="float", advanced=True, default=0.0,
         min=0.0, max=170.0, step=1.0, unit="°",
         help=T('0 = 由「宽度 ÷ 曲面半径」自动计算；>0 时用张角反算半径(此时宽度受张角约束)。')),
    dict(key="curve_direction", label=T('弯曲方向'), kind="choice", advanced=True, default="out",
         choices=[("out", T('外凸')), ("in", T('内凹'))]),
    dict(key="taper", label=T('灯罩锥度'), kind="float", advanced=True, default=1.0,
         min=0.4, max=1.6, step=0.05,
         help=T('顶部直径 ÷ 底部直径。1=直筒, >1=上大下小(喇叭形灯罩)。')),
    dict(key="hole_mm", label=T('圆形中心孔直径'), kind="float", advanced=True, default=0.0,
         min=0.0, max=120.0, step=1.0, unit="mm", help=T('0 = 无孔；可穿灯座或挂绳。')),
    dict(key="mesh_precision", label=T('坐标精度'), kind="int", advanced=True, default=4,
         min=2, max=6, unit=T('位小数')),
    dict(key="max_triangles", label=T('最大三角面数'), kind="int", advanced=True, default=6000000,
         min=10000, max=12000000, step=10000,
         help=T('超过上限会自动降低采样密度(密度降了格子就变粗)。MakerWorld 的浮雕约 286 万面。')),
    dict(key="standing", label=T('竖立摆放'), kind="bool", advanced=True, default=False,
         help=T('开启后模型直接竖着站在打印床上(和 MakerWorld 导出的一样), 省得在切片软件里再转一次。')),
    dict(key="zip_compress", label=T('压缩 3MF 包'), kind="bool", advanced=True, default=True),
    dict(key="zip_level", label=T('压缩级别'), kind="int", advanced=True, default=6,
         min=0, max=9),
    dict(key="title", label=T('模型标题'), kind="str", advanced=True, default=T('透光浮雕')),
    dict(key="author", label=T('作者'), kind="str", advanced=True, default=""),
    dict(key="light_intensity", label=T('背光强度'), kind="float", advanced=True, default=1.0,
         min=0.2, max=2.0, step=0.05, help=T('仅影响「背光预览」的亮度。')),
    dict(key="preview_quality", label=T('预览质量'), kind="choice", advanced=True, default="medium",
         choices=[("low", T('低')), ("medium", T('中')), ("high", T('高'))]),
]

SPEC_BY_KEY: dict[str, dict[str, Any]] = {s["key"]: s for s in PARAM_SPECS}


# --------------------------------------------------------------------------------------
# 参数数据类
# --------------------------------------------------------------------------------------
@dataclass
class Params:
    output_mode: str = "flat"
    width_mm: float = 100.0
    height_mm: float = 100.0
    px_per_mm: float = 10.0
    min_thickness: float = 0.8
    max_thickness: float = 3.0
    invert: bool = False
    fit_mode: str = "contain"

    border_mm: float = 0.0
    brightness: float = 0.0
    contrast: float = 0.0
    gamma: float = 1.0
    blur_px: float = 0.0
    sharpen: float = 0.0
    rotate_180: bool = False
    curve_radius_mm: float = 80.0
    curve_angle_deg: float = 0.0
    curve_direction: str = "out"
    taper: float = 1.0
    hole_mm: float = 0.0
    mesh_precision: int = 4
    max_triangles: int = 6000000
    standing: bool = False
    zip_compress: bool = True
    zip_level: int = 6
    title: str = field(default_factory=lambda: T('透光浮雕'))
    author: str = ""
    light_intensity: float = 1.0
    preview_quality: str = "medium"

    # -- 工具方法 ----------------------------------------------------------------
    def copy(self, **changes: Any) -> "Params":
        return replace(self, **changes)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def label(self, key: str) -> str:
        """返回人类可读的取值文本, 用于"一键匹配"结果说明。"""
        spec = SPEC_BY_KEY[key]
        value = getattr(self, key)
        if spec["kind"] == "choice":
            for val, text in spec["choices"]:
                if val == value:
                    return T(text)
        if spec["kind"] == "bool":
            return T('开') if value else T('关')
        unit = spec.get("unit", "")
        if spec["kind"] == "int":
            return f"{int(value)}{unit}"
        return f"{float(value):g}{unit}"


def default_params() -> Params:
    return Params()


DEFAULT_PARAMS = default_params()


def reset_params() -> Params:
    """还原所有设置(顶部按钮使用)。"""
    return default_params()


def apply_overrides(params: Params, overrides: dict[str, Any]) -> Params:
    """按需覆盖若干参数, 值会被转换成对应的类型并裁剪到合法区间。"""
    changes: dict[str, Any] = {}
    for key, raw in overrides.items():
        if key not in SPEC_BY_KEY:
            raise KeyError(T('未知参数: {0}').format(key))
        changes[key] = _coerce(SPEC_BY_KEY[key], raw)
    return params.copy(**changes)


def _coerce(spec: dict[str, Any], raw: Any) -> Any:
    kind = spec["kind"]
    if kind == "bool":
        if isinstance(raw, str):
            return raw.strip().lower() in ("1", "true", "yes", "on", "开", "是")
        return bool(raw)
    if kind == "choice":
        valid = [c[0] for c in spec["choices"]]
        if raw not in valid:
            raise ValueError(T('{0} 只能是 {1} 之一, 收到 {2!r}').format(spec['key'], valid, raw))
        return raw
    if kind == "str":
        return str(raw)
    if kind == "int":
        value = int(round(float(raw)))
    else:
        value = float(raw)
    lo, hi = spec.get("min"), spec.get("max")
    if lo is not None:
        value = max(lo, value)
    if hi is not None:
        value = min(hi, value)
    return value


def validate_params(params: Params) -> list[str]:
    """返回参数问题列表(供界面提示; 空列表 = 没问题)。生成前会做一次自动修正。"""
    issues: list[str] = []
    if params.min_thickness > params.max_thickness:
        issues.append(T('最薄处厚度大于最厚处厚度, 已自动交换。'))
    if params.output_mode == "circular":
        radius = params.width_mm / 2.0
        if params.hole_mm >= params.width_mm:
            issues.append(T('中心孔直径必须小于圆盘直径, 已忽略中心孔。'))
        elif params.hole_mm / 2.0 > radius * 0.9:
            issues.append(T('中心孔过大(超过半径的 90%), 已限制到安全值。'))
    if params.output_mode == "curved" and params.curve_angle_deg > 170:
        issues.append(T('曲面张角超过 170°, 已限制。'))
    if params.px_per_mm * max(params.width_mm, params.height_mm) > 2400:
        issues.append(T('细节密度过高, 已按最大三角面数限制采样。'))
    if params.border_mm > 0 and params.output_mode in ("circular", "cylinder"):
        issues.append(T('圆形/环形灯罩模式下「平面边框」不生效(它们没有直边可加边框)。'))
    if params.output_mode == "curved" and params.curve_angle_deg <= 0:
        angle = math.degrees(params.width_mm / max(1e-6, params.curve_radius_mm))
        if angle > 170:
            issues.append(T('宽度 {0:g}mm 配半径 {1:g}mm 需要 {2:.0f}° 张角(超过 170° 上限), 已自动增大半径。').format(params.width_mm, params.curve_radius_mm, angle))
    if params.max_thickness - params.min_thickness < 0.05:
        issues.append(T('厚度区间几乎为零, 浮雕将不可见, 建议拉开到 1mm 以上。'))
    return issues


def normalize_params(params: Params) -> Params:
    """把参数调整到"一定能算"的状态(静默修正, 不报错)。

    第一道防线: 把所有数值参数夹到规格表范围内。这样即使有人绕过界面/命令行,
    直接 `Params(width_mm=-5)` 构造参数, 也不会算出翻转的网格或非法 3MF。
    """
    changes: dict[str, Any] = {}
    for spec in PARAM_SPECS:
        if spec["kind"] not in ("float", "int"):
            continue
        key = spec["key"]
        value = getattr(params, key)
        try:
            clamped = min(max(float(value), float(spec["min"])), float(spec["max"]))
        except (TypeError, ValueError):
            clamped = float(spec["default"])
        if spec["kind"] == "int":
            clamped = int(round(clamped))
        else:
            clamped = float(clamped)
        if clamped != value:
            changes[key] = clamped

    if params.min_thickness > params.max_thickness:
        changes["min_thickness"], changes["max_thickness"] = params.max_thickness, params.min_thickness

    if params.output_mode == "circular":
        max_hole = max(0.0, params.width_mm * 0.9)
        if params.hole_mm > max_hole:
            changes["hole_mm"] = round(max_hole, 2)
    else:
        changes.setdefault("hole_mm", params.hole_mm)

    if params.curve_angle_deg > 170.0:
        changes["curve_angle_deg"] = 170.0

    p = params.copy(**changes) if changes else params
    return p


def mode_choices() -> list[tuple[str, str]]:
    return list(SPEC_BY_KEY["output_mode"]["choices"])


# --------------------------------------------------------------------------------------
# 尺寸自适应 / 等比缩放(顶部滑条)
# --------------------------------------------------------------------------------------
# 目的: 导入图片时自动把模型尺寸调成和原图一样的比例, 这样「完整适应」不裁切也不留白,
# 「裁剪填满」也不会裁掉画面; 顶部滑条再在保持这个比例的前提下整体放大 / 缩小。
SIZE_KEYS = ("width_mm", "height_mm")


def size_limits() -> tuple[float, float]:
    """模型长边的可调范围(mm), 与参数表保持一致。"""
    spec = SPEC_BY_KEY["width_mm"]
    return float(spec["min"]), float(spec["max"])


def aspect_of(width: float, height: float) -> float:
    """宽 ÷ 高; 非法输入(0/负/非数)退化为 1.0。"""
    try:
        w, h = float(width), float(height)
    except (TypeError, ValueError):
        return 1.0
    if not (math.isfinite(w) and math.isfinite(h)) or w <= 0.0 or h <= 0.0:
        return 1.0
    return w / h


def long_edge(width_mm: float, height_mm: float) -> float:
    """长边长度(mm) —— 滑条就以它作为刻度。"""
    return max(float(width_mm), float(height_mm))


def _round_pair(w: float, h: float, lo: float, hi: float) -> tuple[float, float]:
    return (round(min(hi, max(lo, w)), 1), round(min(hi, max(lo, h)), 1))


def fit_size_to_aspect(aspect: float, long_mm: float = 100.0, mode: str = "flat",
                       min_mm: float | None = None,
                       max_mm: float | None = None) -> tuple[float, float]:
    """按长宽比给出"既不裁切也不留白"的模型尺寸(长边 = long_mm)。

    返回 (宽, 高), 单位 mm。圆形(圆盘)只有直径一个自由度, 直接取正方形。
    短边如果被下限夹住, 比例会有轻微偏差 —— 这是刻意的: 宁可比例差一点,
    也不要生成一个打不出来(或超出打印床)的模型。
    """
    lo, hi = size_limits()
    lo = lo if min_mm is None else float(min_mm)
    hi = hi if max_mm is None else float(max_mm)
    long_mm = min(hi, max(lo, float(long_mm)))
    if mode == "circular":
        return round(long_mm, 1), round(long_mm, 1)
    try:
        a = float(aspect)
    except (TypeError, ValueError):
        a = 1.0
    if not math.isfinite(a) or a <= 0.0:
        a = 1.0
    if a >= 1.0:
        return _round_pair(long_mm, long_mm / a, lo, hi)
    return _round_pair(long_mm * a, long_mm, lo, hi)


def auto_fit_size(image_w: float, image_h: float, params: Params) -> tuple[float, float]:
    """导入图片时调用: 保持原图比例, 长边沿用当前设置(不改变用户已选的整体大小)。"""
    long_mm = long_edge(params.width_mm, params.height_mm)
    return fit_size_to_aspect(aspect_of(image_w, image_h), long_mm, params.output_mode)


def scaled_size(base_w: float, base_h: float, long_mm: float, mode: str = "flat",
                min_mm: float | None = None,
                max_mm: float | None = None) -> tuple[float, float]:
    """顶部滑条: 把「基准尺寸」(最初的比例)等比缩放到长边 = long_mm。"""
    lo, hi = size_limits()
    lo = lo if min_mm is None else float(min_mm)
    hi = hi if max_mm is None else float(max_mm)
    target = min(hi, max(lo, float(long_mm)))
    if mode == "circular":
        return round(target, 1), round(target, 1)
    base_long = max(abs(float(base_w)), abs(float(base_h)), 1e-6)
    k = target / base_long
    return _round_pair(float(base_w) * k, float(base_h) * k, lo, hi)


def aspect_mismatch(image_w: float, image_h: float,
                    width_mm: float, height_mm: float) -> float:
    """图片比例与模型比例的差异(0 = 完全一致, 0.25 = 有 25% 会被裁掉/留白)。

    只对「完整适应」和「裁剪填满」有意义(拉伸模式不裁也不要留白)。
    """
    a_img = aspect_of(image_w, image_h)
    a_model = aspect_of(width_mm, height_mm)
    hi = max(a_img, a_model)
    if hi <= 0:
        return 0.0
    return max(0.0, 1.0 - min(a_img, a_model) / hi)


# --------------------------------------------------------------------------------------
# 选区(局部放大): 只拿图片的一小块去做浮雕
# --------------------------------------------------------------------------------------
# 选区用 4 个 0~1 的归一化数表示 —— (x, y, 宽, 高), **原点在左上角**(和用户在界面上
# 看到的画面一致)。内部亮度数组是 y 轴向上的, 转换全部交给 crop_box_px, 只写一次,
# 免得每个调用方各翻一次导致上下颠倒。
CROP_KEYS = ("crop_x", "crop_y", "crop_w", "crop_h")
FULL_CROP: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
MIN_CROP = 0.02      # 选区最小边长(占图片的比例), 防止拖成一条线
MIN_CROP_PX = 8      # 选区最小像素数, 太小的图片也能保证网格至少一格


def normalize_crop(crop) -> tuple[float, float, float, float]:
    """把任意输入整理成合法的 (x, y, 宽, 高); 非法输入退化为整张图。"""
    if crop is None:
        return FULL_CROP
    try:
        x, y, w, h = (float(v) for v in crop)
    except (TypeError, ValueError):
        return FULL_CROP
    for v in (x, y, w, h):
        if not math.isfinite(v):
            return FULL_CROP
    w = min(1.0, max(MIN_CROP, w))
    h = min(1.0, max(MIN_CROP, h))
    x = min(1.0 - w, max(0.0, x))
    y = min(1.0 - h, max(0.0, y))
    return (round(x, 4), round(y, 4), round(w, 4), round(h, 4))


def crop_is_full(crop) -> bool:
    """选区是否就是整张图(此时完全走老流程, 不做任何裁剪)。"""
    x, y, w, h = normalize_crop(crop)
    return x <= 1e-6 and y <= 1e-6 and w >= 1.0 - 1e-6 and h >= 1.0 - 1e-6


def crop_size_px(img_w: float, img_h: float, crop) -> tuple[int, int]:
    """选区的像素尺寸(宽, 高), 至少 MIN_CROP_PX 且不超过原图。"""
    _x, _y, w, h = normalize_crop(crop)
    big_w = max(1, int(round(float(img_w))))
    big_h = max(1, int(round(float(img_h))))
    cw = min(big_w, max(min(MIN_CROP_PX, big_w), int(round(w * big_w))))
    ch = min(big_h, max(min(MIN_CROP_PX, big_h), int(round(h * big_h))))
    return cw, ch


def crop_rect_px(img_w: float, img_h: float, crop) -> tuple[int, int, int, int]:
    """选区在**界面坐标**下的像素矩形 (x, y, 宽, 高) —— y 从图片顶部往下数。

    画选区框、显示"选了多少像素"用它; 真正切数组用 crop_box_px(那是 y 轴向上的)。
    """
    x, y, _w, _h = normalize_crop(crop)
    cw, ch = crop_size_px(img_w, img_h, crop)
    big_w = max(1, int(round(float(img_w))))
    big_h = max(1, int(round(float(img_h))))
    x0 = max(0, min(big_w - cw, int(round(x * big_w))))
    top = max(0, min(big_h - ch, int(round(y * big_h))))
    return x0, top, cw, ch


def crop_box_px(img_w: float, img_h: float, crop) -> tuple[int, int, int, int]:
    """选区的数组切片 (x0, y0, x1, y1) —— **y 轴向上**(第 0 行 = 图片最下面一行)。

    调用方直接用 `arr[y0:y1, x0:x1]` 即可, 不需要关心上下翻转。
    """
    x0, top, cw, ch = crop_rect_px(img_w, img_h, crop)
    big_h = max(1, int(round(float(img_h))))
    x1 = x0 + cw
    y1 = big_h - top                     # 数组坐标: 靠近底部的那一行
    y0 = y1 - ch
    return x0, y0, x1, y1


def crop_aspect(img_w: float, img_h: float, crop) -> float:
    """选区自身的宽高比(用来把模型尺寸自动匹配到选中的那一块)。"""
    x0, y0, x1, y1 = crop_box_px(img_w, img_h, crop)
    return aspect_of(x1 - x0, y1 - y0)


def parse_crop(text) -> tuple[float, float, float, float] | None:
    """解析命令行 / 配置里的选区文本: "x,y,w,h"。

    支持 0~1 的比例(0.1,0.2,0.5,0.5)也支持百分比(10%,20%,50%,50%);
    空字符串返回 None(表示不裁剪)。
    """
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    parts = [p for p in re.split(r"[,\s;]+", raw) if p]
    if len(parts) != 4:
        raise ValueError(T('选区需要 4 个数 (x,y,宽,高), 收到 {0!r}').format(text))
    vals: list[float] = []
    for part in parts:
        pct = part.endswith("%")
        try:
            v = float(part[:-1] if pct else part)
        except ValueError as exc:
            raise ValueError(T('选区数值无法解析: {0!r}').format(part)) from exc
        vals.append(v / 100.0 if pct else v)
    return normalize_crop(vals)


def describe_crop(crop, img_w: float = 0, img_h: float = 0) -> str:
    """选区的中文说明(状态栏/命令行共用)。"""
    if crop_is_full(crop):
        return T('整张图')
    x, y, w, h = normalize_crop(crop)
    text = (T('选区 宽 {0:.0f}% × 高 {1:.0f}% (左上 {2:.0f}%, {3:.0f}%) · 放大 {4:.1f}× 宽 / {5:.1f}× 高').format(w * 100, h * 100, x * 100, y * 100, 1.0 / w, 1.0 / h))
    if img_w and img_h:
        cw, ch = crop_size_px(img_w, img_h, crop)
        aspect = crop_aspect(img_w, img_h, crop)
        text += T(' · {0}×{1}px · 比例 {2:.2f}:1').format(cw, ch, aspect)
    return text


# --------------------------------------------------------------------------------------
# 一键匹配最佳设置
# --------------------------------------------------------------------------------------
def best_fit_params(stats: dict[str, Any], base: Params | None = None) -> tuple[Params, list[str]]:
    """根据图片统计特征给出一套"最稳"的参数, 返回 (参数, 中文原因列表)。

    思路(面向真实打印成功率, 而不是花哨):
      * 分辨率: 让采样网格尽量吃满原图细节, 但不超上限;
      * 厚度: 大尺寸板子加厚保证强度, 低对比度图片拉大厚度区间;
      * 伽马: 按平均亮度补偿, 让中间调落在 0.5 附近, 避免整体偏灰/偏黑;
      * 模式: 正方形图 -> 圆形; 宽幅图 -> 曲面(抗变形); 其余 -> 平面;
      * 亮度: 明显过曝/欠曝时自动补偿。
    """
    p = (base or default_params()).copy()
    reasons: list[str] = []

    w = float(stats.get("width", 0) or 0)
    h = float(stats.get("height", 0) or 0)
    aspect = float(stats.get("aspect", (w / h) if h else 1.0) or 1.0)
    mean = float(stats.get("mean", 0.5) or 0.5)
    std = float(stats.get("std", 0.25) or 0.25)
    detail = float(stats.get("detail", 0.05) or 0.05)

    # 1) 尺寸: 保持当前尺寸; 圆盘强制正方形
    changes: dict[str, Any] = {}

    # 2) 输出模式
    if abs(aspect - 1.0) <= 0.06:
        mode = "circular"
        reasons.append(T('图片接近正方形 → 使用【圆形】圆盘, 适合灯罩/摆件。'))
    elif aspect >= 1.5:
        mode = "curved"
        reasons.append(T('图片为宽幅 → 使用【曲面】, 弧面更抗翘曲、也更贴合灯罩。'))
    else:
        mode = "flat"
        reasons.append(T('图片比例适中 → 使用【平面】, 打印最稳、背面可直接贴灯板。'))
    changes["output_mode"] = mode

    if mode == "circular":
        diameter = max(p.width_mm, p.height_mm)
        changes["width_mm"] = diameter
        changes["height_mm"] = diameter
        changes["hole_mm"] = 0.0
    elif mode == "curved":
        radius = round(max(p.width_mm, p.height_mm) / 2.2, 1)
        changes["curve_radius_mm"] = min(500.0, max(15.0, radius))
        changes["curve_angle_deg"] = 0.0
        changes["curve_direction"] = "out"
        reasons.append(T('曲面半径按宽度自动取 {0}mm(约 100° 左右张角)。').format(changes['curve_radius_mm']))

    # 3) 细节密度: 尽量保留原图信息, 但控制在可打印且文件不爆炸的范围
    long_mm = max(changes.get("width_mm", p.width_mm), changes.get("height_mm", p.height_mm))
    long_px = max(w, h)
    if long_px > 0 and long_mm > 0:
        ppm = min(10.0, max(1.0, long_px / long_mm))
    else:
        ppm = 4.0
    # 采样点总数受最大三角面数约束: 每个采样方格正反两面共 4 个三角形
    max_tris = float(getattr(p, "max_triangles", 600000) or 600000)
    samples_per_side = max(32.0, math.sqrt(max_tris / 4.0))
    ppm = min(ppm, samples_per_side / max(1.0, long_mm))
    changes["px_per_mm"] = round(max(0.75, min(10.0, ppm)) * 4) / 4  # 对齐到 0.25
    reasons.append(T('细节密度 {0} 像素/mm, 兼顾原图细节与文件体积。').format(changes['px_per_mm']))

    # 4) 厚度: 尺寸越大越厚; 对比度越低区间越大
    min_t = 0.6 + long_mm / 400.0
    span = 2.4
    if std < 0.12:
        span = 3.0
        min_t = max(0.5, min_t - 0.1)
        reasons.append(T('图片对比度偏低 → 拉大厚度区间, 让层次更明显。'))
    elif std > 0.32:
        span = 2.0
        reasons.append(T('图片对比度很高 → 收窄厚度区间, 避免极端处差过大。'))
    min_t = round(min(1.2, max(0.6, min_t)), 2)
    changes["min_thickness"] = min_t
    changes["max_thickness"] = round(min(5.0, min_t + span), 2)
    reasons.append(
        T('厚度区间 {0}~{1}mm(尺寸越大越厚, 保证强度)。').format(changes['min_thickness'], changes['max_thickness'])
    )

    # 5) 伽马补偿中间调
    if 0.05 < mean < 0.95:
        gamma = math.log(0.5) / math.log(min(0.98, max(0.02, mean)))
        gamma = max(0.7, min(1.6, gamma))
    else:
        gamma = 1.0
    changes["gamma"] = round(gamma, 2)
    if abs(gamma - 1.0) > 0.05:
        reasons.append(T('平均亮度 {0:.2f} → 伽马补偿为 {1}, 中间调回到 0.5。').format(mean, changes['gamma']))

    # 6) 过曝/欠曝补偿
    if mean > 0.72:
        changes["brightness"] = -12.0
        reasons.append(T('画面偏亮 → 亮度 -12, 避免整体过薄。'))
    elif mean < 0.28:
        changes["brightness"] = 12.0
        reasons.append(T('画面偏暗 → 亮度 +12, 避免整体过厚。'))
    else:
        changes["brightness"] = 0.0

    # 7) 噪点/细节
    if detail > 0.14:
        changes["blur_px"] = 0.6
        changes["sharpen"] = 0.0
        reasons.append(T('画面噪点较多 → 轻微平滑 (0.6) 去噪。'))
    elif detail < 0.03:
        changes["sharpen"] = 0.6
        changes["blur_px"] = 0.0
        reasons.append(T('画面偏软/细节少 → 锐化 0.6 提升清晰度。'))
    else:
        changes["blur_px"] = 0.0
        changes["sharpen"] = 0.3
        reasons.append(T('细节适中 → 锐化 0.3 提升浮雕边缘清晰度。'))

    # 8) 其他
    changes["contrast"] = 0.0
    changes["border_mm"] = 2.0 if mode != "circular" else 0.0
    changes["fit_mode"] = "cover"
    reasons.append(T('图片适配设为「裁剪填满」, 避免留白处出现刺眼的亮边。'))
    changes["invert"] = False
    changes["zip_compress"] = True
    changes["zip_level"] = 6
    changes["curve_angle_deg"] = changes.get("curve_angle_deg", 0.0)
    if changes["border_mm"]:
        reasons.append(T('自动加 2mm 平面边框, 保护最薄的边缘。'))

    p = p.copy(**changes)
    return normalize_params(p), reasons
