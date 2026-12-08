"""图片读取 / 适配 / 亮度调整。

对外约定: 所有返回的亮度数组都是 float32, 取值 0..1, **第 0 行 = 图像最下面一行**。
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageOps

from .i18n import T
from .params import crop_box_px, crop_is_full

__all__ = [
    "open_image",
    "load_luminance",
    "luminance_from_array",
    "crop_luminance",
    "resize_fit",
    "gaussian_blur",
    "sharpen",
    "analyze",
    "build_texture",
]


def open_image(path: str) -> Image.Image:
    """打开图片并自动应用 EXIF 旋转。"""
    img = Image.open(path)
    img.load()
    return ImageOps.exif_transpose(img)


HDR_MODES = ("I;16", "I;16B", "I;16L", "I;16N", "I", "F")


def normalize_to_unit(arr: np.ndarray) -> np.ndarray:
    """按位深把整数/浮点像素换算到 0..1。

    PIL 的 convert("L") 对 16 位是**截断**(取高字节)而不是缩放, 对 32 位浮点更是错的,
    所以高位深图像必须先自己换算, 否则 16 位照片会被压成一片白/一片黑, 模型就成了平板。
    """
    src = np.asarray(arr)
    dtype = src.dtype
    a = src.astype(np.float32)
    hi = float(np.nanmax(a)) if a.size else 0.0
    if hi <= 1.0001:
        return np.clip(a, 0.0, 1.0)                     # 已经是 0..1 的浮点图
    if np.issubdtype(dtype, np.integer):
        full = float(np.iinfo(dtype).max)
        scale = full
        if full > 255 and hi <= 255.5:
            scale = 255.0                               # 16/32 位容器里其实只用了 8 位数据
    else:
        scale = 255.0 if hi <= 255.5 else hi
    return np.clip(a / max(1e-6, scale), 0.0, 1.0)


def _to_luminance_image(img: Image.Image) -> Image.Image:
    """任意模式 -> 灰度图; 透明像素按白色(透光)合成。"""
    if img.mode in HDR_MODES:
        lum = np.round(normalize_to_unit(np.asarray(img)) * 255.0).astype(np.uint8)
        return Image.fromarray(lum, "L")
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        rgba = Image.alpha_composite(bg, rgba)
        return rgba.convert("L")
    return img.convert("L")


def _image_to_up_array(img: Image.Image) -> np.ndarray:
    """PIL 灰度图 -> y 轴向上的 float32 亮度数组。"""
    arr = np.asarray(img, dtype=np.float32) / 255.0
    return np.ascontiguousarray(np.flipud(arr))


MAX_SOURCE_SIDE = 4096


def load_luminance(path: str, max_side: int = MAX_SOURCE_SIDE) -> np.ndarray:
    """从文件读取亮度数组(y 向上, 0..1)。

    超大图(比如 12000×12000 的手机原图)会先等比缩到 max_side 以内 —— 反正模型采样
    最多也就 2400 像素宽, 提前缩小既省内存又更快。模型需要的精度完全不受影响。
    """
    img = open_image(path)
    if max_side and max(img.size) > max_side:
        img = img.copy()
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    return _image_to_up_array(_to_luminance_image(img))


def luminance_from_array(arr: np.ndarray) -> np.ndarray:
    """把外部的 2D/3D 数组(第 0 行在顶部)转成内部约定的亮度数组。"""
    a = np.asarray(arr)
    if a.ndim == 3:
        a = a[..., :3].mean(axis=2)
    if a.ndim != 2:
        raise ValueError(T('期望 2D 图像数组, 实际维度 {0}').format(a.ndim))
    return np.ascontiguousarray(np.flipud(normalize_to_unit(a)))


def crop_luminance(lum: np.ndarray, crop) -> np.ndarray:
    """按归一化选区裁出局部画面(选区原点在左上角, 和界面看到的一致)。

    内部数组是 y 轴向上的, 翻转细节全部在 params.crop_box_px 里处理;
    这里是"局部放大"的第一道关: 选中的那一块会被整块拿去当浮雕, 等于把这块放大。
    """
    a = np.asarray(lum, dtype=np.float32)
    if a.ndim != 2:
        raise ValueError(T('亮度数组必须是 2D, 实际维度 {0}').format(a.ndim))
    if crop is None or crop_is_full(crop):
        return np.ascontiguousarray(a)
    h, w = a.shape[:2]
    x0, y0, x1, y1 = crop_box_px(w, h, crop)
    return np.ascontiguousarray(a[y0:y1, x0:x1])


def _to_pil_f(arr_up: np.ndarray) -> Image.Image:
    """y 向上数组 -> 顶部在上的 PIL 'F'(32 位浮点)图, 可直接高质量缩放。"""
    return Image.fromarray(np.flipud(np.ascontiguousarray(arr_up, dtype=np.float32)), mode="F")


def _from_pil_f(img: Image.Image) -> np.ndarray:
    return np.ascontiguousarray(np.flipud(np.asarray(img, dtype=np.float32)))


def resize_fit(lum: np.ndarray, out_w: int, out_h: int, mode: str = "contain",
               pad_value: float = 1.0) -> np.ndarray:
    """把亮度图缩放/适配到 (out_h, out_w)。

    mode:
        contain  等比缩放完整放入, 空白处用 pad_value(默认白色->最薄)填充
        cover    等比缩放并居中裁剪, 填满整个区域
        stretch  直接拉伸到目标尺寸
    """
    if out_w < 1 or out_h < 1:
        raise ValueError(T('输出尺寸必须 >= 1'))
    src = _to_pil_f(lum)
    sw, sh = src.size
    if mode == "stretch":
        return _from_pil_f(src.resize((out_w, out_h), Image.LANCZOS))

    if mode == "cover":
        scale = max(out_w / sw, out_h / sh)
        nw, nh = max(1, int(round(sw * scale))), max(1, int(round(sh * scale)))
        src = src.resize((nw, nh), Image.LANCZOS)
        left, top = (nw - out_w) // 2, (nh - out_h) // 2
        return _from_pil_f(src.crop((left, top, left + out_w, top + out_h)))

    if mode == "contain":
        scale = min(out_w / sw, out_h / sh)
        nw, nh = max(1, int(round(sw * scale))), max(1, int(round(sh * scale)))
        canvas = Image.new("F", (out_w, out_h), float(pad_value))
        small = src.resize((nw, nh), Image.LANCZOS)
        canvas.paste(small, ((out_w - nw) // 2, (out_h - nh) // 2))
        return _from_pil_f(canvas)

    raise ValueError(T('未知的适配模式: {0!r}').format(mode))


def gaussian_blur(arr: np.ndarray, radius: float) -> np.ndarray:
    """可分离高斯模糊(PIL 的 F 模式滤镜支持有限, 这里自己实现, 便于精确控制)。"""
    if radius is None or radius <= 0.01:
        return arr
    half = max(1, int(np.ceil(radius * 2.5)))
    x = np.arange(-half, half + 1, dtype=np.float32)
    kernel = np.exp(-(x * x) / (2.0 * radius * radius))
    kernel /= kernel.sum()

    pad = np.pad(arr, ((half, half), (0, 0)), mode="edge")
    tmp = np.zeros_like(arr, dtype=np.float32)
    for i, w in enumerate(kernel):
        tmp += w * pad[i:i + arr.shape[0], :]

    pad = np.pad(tmp, ((0, 0), (half, half)), mode="edge")
    out = np.zeros_like(arr, dtype=np.float32)
    for i, w in enumerate(kernel):
        out += w * pad[:, i:i + arr.shape[1]]
    return out


def sharpen(arr: np.ndarray, amount: float) -> np.ndarray:
    """非锐化掩模(amount 0~2)。"""
    if amount <= 0.001:
        return arr
    return arr + amount * (arr - gaussian_blur(arr, 1.0))


def analyze(lum: np.ndarray) -> dict:
    """统计图像特征, 供"一键最佳匹配"使用。"""
    a = np.asarray(lum, dtype=np.float32)
    h, w = a.shape
    mean = float(a.mean())
    std = float(a.std())
    # 高频能量: 与 3x3 均值滤波的差异, 用来判断图片是否需要轻微模糊
    k = 3
    pad = np.pad(a, ((1, 1), (1, 1)), mode="edge")
    box = np.zeros_like(a)
    for dy in range(k):
        for dx in range(k):
            box += pad[dy:dy + h, dx:dx + w]
    box /= k * k
    detail = float(np.abs(a - box).mean())
    # 主色调明暗: 曝光倾向
    bright_ratio = float((a > 0.8).mean())
    dark_ratio = float((a < 0.2).mean())
    return {
        "width": int(w),
        "height": int(h),
        "aspect": float(w / h) if h else 1.0,
        "mean": mean,
        "std": std,
        "detail": detail,
        "bright_ratio": bright_ratio,
        "dark_ratio": dark_ratio,
    }


def build_texture(lum: np.ndarray, out_w: int, out_h: int, *, fit: str = "contain",
                  blur_px: float = 0.0, sharpen_amount: float = 0.0,
                  brightness: float = 0.0, contrast: float = 0.0,
                  gamma: float = 1.0, invert: bool = False,
                  rotate_180: bool = False) -> np.ndarray:
    """生成最终用于浮雕的亮度纹理(y 向上, 0..1, 已包含所有调参)。

    处理顺序: 旋转 -> 适配缩放 -> 模糊 -> 锐化 -> 亮度 -> 对比度 -> 伽马 -> 反相 -> 裁剪。
    """
    tex = np.asarray(lum, dtype=np.float32)
    if rotate_180:
        tex = np.ascontiguousarray(np.flipud(np.fliplr(tex)))

    tex = resize_fit(tex, out_w, out_h, fit)

    if blur_px and blur_px > 0.01:
        tex = gaussian_blur(tex, blur_px)
    if sharpen_amount and sharpen_amount > 0.001:
        tex = sharpen(tex, sharpen_amount)

    if abs(brightness) > 1e-6:
        tex = tex + brightness / 100.0
    if abs(contrast) > 1e-6:
        factor = 1.0 + contrast / 100.0
        tex = (tex - 0.5) * factor + 0.5
    if abs(gamma - 1.0) > 1e-6:
        g = max(0.05, float(gamma))
        tex = np.power(np.clip(tex, 0.0, 1.0), 1.0 / g)
    if invert:
        tex = 1.0 - tex

    return np.clip(tex, 0.0, 1.0).astype(np.float32)


def thickness_from_luminance(tex: np.ndarray, min_t: float, max_t: float,
                             border_px: int = 0, border_value: float | None = None) -> np.ndarray:
    """亮度 -> 厚度(mm)。白=薄(透光多), 黑=厚(透光少)。"""
    lo, hi = float(min_t), float(max_t)
    if hi < lo:
        lo, hi = hi, lo
    thick = lo + (1.0 - np.asarray(tex, dtype=np.float32)) * (hi - lo)
    if border_px > 0:
        b = int(border_px)
        fill = lo if border_value is None else float(border_value)
        h, w = thick.shape
        b = min(b, max(0, min(h, w) // 2))
        if b > 0:
            thick[:b, :] = fill
            thick[-b:, :] = fill
            thick[:, :b] = fill
            thick[:, -b:] = fill
    return thick.astype(np.float32)
