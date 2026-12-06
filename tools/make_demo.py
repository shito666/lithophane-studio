"""生成演示图 + 三种模式的实际成品(3MF + 预览图), 方便肉眼验收。

    python tools/make_demo.py
产出:
    examples/demo_photo.png           演示"照片"(程序生成, 无版权问题)
    examples/preview_<mode>_<预览>.png 各模式的三视图预览
    examples/demo_<mode>.3mf          三种模式的实际 3MF
"""

from __future__ import annotations

import math
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lithophane import image_ops, pipeline, threemf  # noqa: E402
from lithophane.params import default_params  # noqa: E402

EX = os.path.join(ROOT, "examples")


def make_photo(w: int = 900, h: int = 900) -> str:
    """画一张像照片的图: 夕阳天空 + 远山 + 树 + 飞鸟 + 月牙。"""
    os.makedirs(EX, exist_ok=True)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    v = yy / h
    sky = 235 - 150 * v                       # 天空自上而下变暗
    glow = 90 * np.exp(-(((xx - w * 0.68) ** 2 + (yy - h * 0.34) ** 2) / (2 * (w * 0.28) ** 2)))
    img = np.clip(sky + glow, 0, 255).astype(np.uint8)
    pil = Image.fromarray(img, "L")
    d = ImageDraw.Draw(pil)

    # 太阳
    cx, cy, r = w * 0.68, h * 0.34, w * 0.075
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=250)
    # 远山
    pts = [(0, h * 0.62)]
    for i in range(11):
        x = w * i / 10
        pts.append((x, h * 0.62 - 60 * math.sin(i * 1.1) - 30 * math.sin(i * 2.7)))
    pts += [(w, h * 0.62), (w, h), (0, h)]
    d.polygon(pts, fill=120)
    # 近山
    pts2 = [(0, h * 0.78)]
    for i in range(9):
        x = w * i / 8
        pts2.append((x, h * 0.78 - 45 * math.sin(i * 2.1 + 1)))
    pts2 += [(w, h * 0.78), (w, h), (0, h)]
    d.polygon(pts2, fill=70)
    # 水面倒影条纹
    for i in range(18):
        y = h * (0.80 + i * 0.011)
        wgt = 1 - i / 18
        d.line([(w * 0.30, y), (w * (0.30 + 0.42 * wgt), y)], fill=int(160 * wgt) + 30, width=3)
    # 树
    d.rectangle([w * 0.14, h * 0.60, w * 0.175, h * 0.86], fill=25)
    for i, (dy, rr) in enumerate([(0.0, 0.10), (0.06, 0.085), (0.115, 0.065)]):
        d.polygon([(w * 0.157, h * (0.42 + dy)),
                   (w * (0.157 - rr), h * (0.60 + dy * 0.6)),
                   (w * (0.157 + rr), h * (0.60 + dy * 0.6))], fill=15 + i * 8)
    # 飞鸟
    for bx, by, s in [(0.42, 0.20, 16), (0.50, 0.15, 12), (0.58, 0.23, 10)]:
        x, y = w * bx, h * by
        d.line([(x - s, y), (x, y - s * 0.55), (x + s, y)], fill=40, width=3)
        d.line([(x + s, y), (x + 2 * s, y - s * 0.3)], fill=40, width=2)
    # 月牙
    d.ellipse([w * 0.80, h * 0.09, w * 0.90, h * 0.19], fill=230)
    d.ellipse([w * 0.815, h * 0.075, w * 0.915, h * 0.175], fill=200)

    pil = pil.filter(ImageFilter.GaussianBlur(0.7))
    path = os.path.join(EX, "demo_photo.png")
    pil.save(path)
    return path


def main() -> int:
    photo = make_photo()
    lum = image_ops.load_luminance(photo)
    print(f"演示图片: {photo}  ({lum.shape[1]}×{lum.shape[0]})")

    for mode in ("flat", "curved", "circular"):
        p = default_params().copy(output_mode=mode, px_per_mm=2.0, width_mm=100, height_mm=100)
        if mode == "circular":
            p = p.copy(hole_mm=0)
        if mode == "curved":
            p = p.copy(curve_radius_mm=70)
        t0 = time.time()
        res = pipeline.prepare(lum, p, need_mesh=True)
        out = os.path.join(EX, f"demo_{mode}.3mf")
        rep = pipeline.export_3mf(res, out)
        val = threemf.validate_3mf(out)
        print(f"[{mode}] tris={rep['tris']:,}  {rep['bytes'] / 1048576:.2f} MB  "
              f"自检={'OK' if val['ok'] and rep['ok'] else 'FAIL'}  {time.time() - t0:.1f}s")
        for pm in pipeline.PREVIEW_MODES:
            img = pipeline.preview_for(lum, p, pm, size=700)
            img.save(os.path.join(EX, f"preview_{mode}_{pm}.png"))
    print("完成, 见 examples/ 目录")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
