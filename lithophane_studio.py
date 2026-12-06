#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""透光浮雕工作室 · Lithophane Studio —— 统一入口。

常用用法::

    # 图形界面(推荐)
    python lithophane_studio.py

    # 图形界面并预载图片
    python lithophane_studio.py --gui my.jpg

    # 命令行直接出 3MF(可选同时导出三种预览图)
    python lithophane_studio.py my.jpg -o my.3mf --mode curved --preview-dir previews

    # 成型模式: flat(平面) / curved(曲面) / circular(圆形) / cylinder(环形灯罩)
    python lithophane_studio.py my.jpg -o my.3mf --mode cylinder --set height_mm=90

    # 尺寸默认按原图比例自动匹配(既不裁切也不留白); 想自己定就显式指定
    python lithophane_studio.py my.jpg -o my.3mf --set width_mm=120 --set height_mm=80

    # 只要图片的一块区域做浮雕(局部放大): x,y,宽,高 为 0~1 的比例, 原点在左上角
    python lithophane_studio.py my.jpg -o my.3mf --crop 0.25,0.1,0.5,0.6

    # 一键最佳设置 + 自定义参数
    python lithophane_studio.py my.jpg -o my.3mf --best --set min_thickness=0.6 --set px_per_mm=3

    # 自检(跑全部自动化测试)
    python lithophane_studio.py --selftest

    # 校验一个已有 3MF
    python lithophane_studio.py --check my.3mf
"""

from __future__ import annotations

import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lithophane import __version__, pipeline, threemf  # noqa: E402
from lithophane.params import (PARAM_SPECS, SPEC_BY_KEY, apply_overrides,  # noqa: E402
                               auto_fit_size, best_fit_params, crop_size_px,
                               default_params, describe_crop, parse_crop,
                               validate_params)

USAGE_EXAMPLES = __doc__


def _require_deps() -> None:
    missing = []
    try:
        import numpy  # noqa: F401
    except ImportError:
        missing.append("numpy")
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        missing.append("Pillow")
    if missing:
        print("缺少依赖: " + ", ".join(missing))
        print("请先执行:  pip install " + " ".join(missing))
        raise SystemExit(2)


def run_selftest() -> int:
    import unittest
    loader = unittest.TestLoader()
    tests_dir = os.path.join(ROOT, "tests")
    suite = loader.discover(tests_dir, top_level_dir=ROOT)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lithophane_studio.py",
        description="透光浮雕工作室: 图片 → 3MF(平面/曲面/圆形/环形灯罩)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=USAGE_EXAMPLES)
    p.add_argument("image", nargs="?", help="输入图片路径")
    p.add_argument("-o", "--output", help="输出 3MF 路径(给了这个就走命令行模式)")
    p.add_argument("--gui", action="store_true", help="打开图形界面")
    p.add_argument("--mode", choices=["flat", "curved", "circular", "cylinder"],
                   help="成型模式: flat 平面 / curved 曲面 / circular 圆形 / cylinder 环形灯罩")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="覆盖任意参数, 可重复, 例如 --set min_thickness=0.6")
    p.add_argument("--best", action="store_true", help="先做一键最佳匹配")
    p.add_argument("--crop", metavar="X,Y,W,H",
                   help="只保留图片的一块区域做浮雕(0~1 比例, 原点在左上角), "
                        "例如 --crop 0.25,0.1,0.5,0.6; 也可以用百分比 25%%,10%%,50%%,60%%")
    p.add_argument("--preview-dir", help="导出三种预览图到该目录")
    p.add_argument("--preview-size", type=int, default=640, help="预览图边长(像素)")
    p.add_argument("--no-validate", action="store_true", help="跳过 3MF 自检")
    p.add_argument("--list-params", action="store_true", help="列出全部可调参数")
    p.add_argument("--check", metavar="FILE", help="校验一个已有 3MF 文件")
    p.add_argument("--selftest", action="store_true", help="运行全部自动化测试")
    p.add_argument("--version", action="version", version=f"Lithophane Studio {__version__}")
    return p


def print_params() -> None:
    print(f"{'参数':<22}{'类型':<8}{'默认':<12}{'范围/选项'}")
    print("-" * 78)
    for spec in PARAM_SPECS:
        kind = spec["kind"]
        if kind in ("float", "int"):
            rng = f"{spec['min']:g} ~ {spec['max']:g} {spec.get('unit', '')}"
        elif kind == "choice":
            rng = " / ".join(v for v, _t in spec["choices"])
        elif kind == "bool":
            rng = "true / false"
        else:
            rng = "文本"
        tag = "高级" if spec.get("advanced") else "基础"
        print(f"{spec['key']:<22}{kind:<8}{str(spec['default']):<12}{rng}   [{tag}] {spec['label']}")


def main(argv: list[str] | None = None) -> int:
    _require_deps()
    args = build_arg_parser().parse_args(argv)

    if args.selftest:
        return run_selftest()
    if args.list_params:
        print_params()
        return 0
    if args.check:
        rep = threemf.validate_3mf(args.check)
        print(threemf.quick_report(args.check))
        return 0 if rep["ok"] else 1

    overrides: dict[str, str] = {}
    for item in args.set:
        if "=" not in item:
            print(f"--set 参数格式应为 KEY=VALUE, 收到 {item!r}")
            return 2
        key, value = item.split("=", 1)
        overrides[key.strip()] = value.strip()

    # 没有命令行参数(或显式 --gui) -> 图形界面
    cli_requested = any([args.output, overrides, args.mode, args.preview_dir, args.best,
                         args.crop])
    if args.gui or not cli_requested:
        from lithophane.app import run as run_gui
        return run_gui(args.image)

    if not args.image:
        print("命令行模式需要指定输入图片; 或者不带参数直接打开图形界面。")
        return 2

    try:
        crop = parse_crop(args.crop)
    except ValueError as exc:
        print(f"选区参数错误: {exc}")
        return 2

    explicit: dict[str, str] = dict(overrides)
    if args.mode:
        explicit["output_mode"] = args.mode
    try:
        params = apply_overrides(default_params(), explicit) if explicit else default_params()
    except (KeyError, ValueError) as exc:
        print(f"参数错误: {exc}")
        return 2

    from lithophane import image_ops
    t0 = time.time()
    lum = image_ops.load_luminance(args.image)
    print(f"图片: {args.image}  ({lum.shape[1]}×{lum.shape[0]} px)")

    if crop is not None:
        crop_w, crop_h = crop_size_px(lum.shape[1], lum.shape[0], crop)
        print(f"选区: {describe_crop(crop, lum.shape[1], lum.shape[0])}")

    # 没显式指定尺寸时, 按(选区的)比例自动匹配(和界面里的「导入即匹配」一致), 避免裁切/留白
    if not any(k in explicit for k in ("width_mm", "height_mm")):
        src_w, src_h = (crop_size_px(lum.shape[1], lum.shape[0], crop) if crop is not None
                        else (lum.shape[1], lum.shape[0]))
        fit = auto_fit_size(src_w, src_h, params)
        params = params.copy(width_mm=fit[0], height_mm=fit[1])
        print(f"已按{'选区' if crop is not None else '原图'}比例自动匹配尺寸: "
              f"{fit[0]:g}×{fit[1]:g} mm "
              f"(想自己指定就加 --set width_mm=… --set height_mm=…)")

    if args.best:
        stats = image_ops.analyze(image_ops.crop_luminance(lum, crop))
        params, reasons = best_fit_params(stats, base=params)
        if explicit:
            params = apply_overrides(params, explicit)   # 显式指定的参数优先级最高
        print("一键匹配最佳设置:")
        for r in reasons:
            print(f"  · {r}")
        if explicit:
            print(f"  (命令行显式指定的 {', '.join(explicit)} 已保留)")

    for warn in validate_params(params):
        print(f"  ! {warn}")

    out = args.output or os.path.splitext(args.image)[0] + ".3mf"
    summary = pipeline.generate(args.image, params, out_path=out,
                                preview_dir=args.preview_dir,
                                preview_size=args.preview_size, crop=crop)
    st = summary["stats"]
    rep = summary["3mf"]
    print(f"成型模式: {st['mode']}   网格: {st['grid'][0]}×{st['grid'][1]}   "
          f"三角面: {st['tris']:,}   顶点: {st['verts']:,}")
    print(f"外形尺寸: {st['size_x']:.2f} × {st['size_y']:.2f} × {st['size_z']:.2f} mm   "
          f"厚度: {st['thickness_mm'][0]}~{st['thickness_mm'][1]} mm")
    print(f"3MF: {rep['path']}  {rep['bytes'] / 1048576:.2f} MB "
          f"(压缩={rep['compressed']}, 原始 XML {rep['xml_bytes'] / 1048576:.2f} MB)")
    for note in summary["notes"]:
        print(f"  注: {note}")
    for warn in summary["warnings"]:
        print(f"  ! {warn}")

    ok = True
    if not args.no_validate:
        val = threemf.validate_3mf(out)
        ok = val["ok"] and rep["ok"]
        print(f"3MF 自检: {'通过 ✅' if ok else '失败 ❌'}")
        for issue in val["issues"]:
            print(f"  [!] {issue}")

    for mode, path in summary["previews"].items():
        print(f"预览[{mode}]: {path}")

    print(f"耗时 {time.time() - t0:.1f}s")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
