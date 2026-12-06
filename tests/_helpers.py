"""测试用素材生成与公共工具(不参与生产代码)。"""

from __future__ import annotations

import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lithophane import image_ops  # noqa: E402

ART_DIR = os.path.join(ROOT, "debug", "artifacts")


def artifact_path(*parts: str) -> str:
    os.makedirs(ART_DIR, exist_ok=True)
    return os.path.join(ART_DIR, *parts)


def make_test_image(width: int = 600, height: int = 600, kind: str = "mixed") -> str:
    """生成一张测试图片并返回路径(内容: 渐变背景 + 几何图形 + 黑白块)。"""
    img = Image.new("L", (width, height), 255)
    d = ImageDraw.Draw(img)

    # 对角渐变
    yy, xx = np.mgrid[0:height, 0:width]
    if kind == "flat":
        base = np.full((height, width), 200, dtype=np.float32)
    elif kind == "dark":
        base = np.full((height, width), 40, dtype=np.float32)
    else:
        base = 40.0 + 170.0 * (xx / max(1, width - 1)) * (yy / max(1, height - 1)) * 2.0
    base = np.clip(base, 0, 255)
    img = Image.fromarray(base.astype(np.uint8), "L")
    d = ImageDraw.Draw(img)

    if kind == "mixed":
        d.ellipse([width * 0.15, height * 0.15, width * 0.55, height * 0.55], fill=250)
        d.rectangle([width * 0.55, height * 0.55, width * 0.9, height * 0.9], fill=10)
        for i in range(8):
            x = width * (0.08 + i * 0.11)
            d.rectangle([x, height * 0.72, x + width * 0.05, height * 0.95],
                        fill=int(20 + i * 30))
        d.text((width * 0.5, height * 0.1), "LITHO", fill=0)
    elif kind == "flat":
        d.rectangle([width * 0.3, height * 0.3, width * 0.7, height * 0.7], fill=128)
    img = img.filter(ImageFilter.GaussianBlur(0.6))

    path = artifact_path(f"test_{kind}_{width}x{height}.png")
    img.save(path)
    return path


def make_noisy_image(width: int = 320, height: int = 240, seed: int = 7) -> str:
    rng = np.random.default_rng(seed)
    arr = np.clip(rng.normal(128, 40, (height, width)), 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, "L")
    path = artifact_path(f"test_noise_{width}x{height}.png")
    img.save(path)
    return path


def load_lum(path: str) -> np.ndarray:
    return image_ops.load_luminance(path)


def image_to_up_array(img: Image.Image) -> np.ndarray:
    return np.flipud(np.asarray(img.convert("L"), dtype=np.float32) / 255.0)
