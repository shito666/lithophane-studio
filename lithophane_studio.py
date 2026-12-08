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

from lithophane import __version__  # noqa: E402
from lithophane.i18n import (T, current_language, normalize_language,  # noqa: E402
                             set_language)

#: 英文版 --help 示例(中文模式的示例直接用模块 docstring)
_USAGE_EXAMPLES_EN = """\
common usage:

    # desktop GUI (recommended)
    python lithophane_studio.py

    # GUI with an image preloaded
    python lithophane_studio.py --gui my.jpg

    # export a 3MF directly, optionally with the three preview renders
    python lithophane_studio.py my.jpg -o my.3mf --mode curved --preview-dir previews

    # shape: flat / curved / circular / cylinder (lamp shade)
    python lithophane_studio.py my.jpg -o my.3mf --mode cylinder --set height_mm=90

    # size defaults to the image aspect ratio; set it explicitly to override
    python lithophane_studio.py my.jpg -o my.3mf --set width_mm=120 --set height_mm=80

    # keep only one region of the image (x,y,w,h as 0~1 fractions, origin top-left)
    python lithophane_studio.py my.jpg -o my.3mf --crop 0.25,0.1,0.5,0.6

    # best settings + custom parameters
    python lithophane_studio.py my.jpg -o my.3mf --best --set min_thickness=0.6 --set px_per_mm=3

    # run the whole automated test suite
    python lithophane_studio.py --selftest

    # validate an existing 3MF
    python lithophane_studio.py --check my.3mf
"""


def _prescan_language(argv: list[str] | None = None) -> None:
    """在导入界面/参数模块之前先把语言定下来(module 级的 T() 是导入时求值的)。"""
    items = list(sys.argv[1:] if argv is None else argv)
    for index, item in enumerate(items):
        candidate = None
        if item == "--lang" and index + 1 < len(items):
            candidate = items[index + 1]
        elif item.startswith("--lang="):
            candidate = item.split("=", 1)[1]
        if candidate is None:
            continue
        language = normalize_language(candidate)
        if language is not None:
            set_language(language)
        return


_prescan_language()

from lithophane import pipeline, threemf  # noqa: E402
from lithophane.params import (PARAM_SPECS, SPEC_BY_KEY, apply_overrides,  # noqa: E402
                               auto_fit_size, best_fit_params, crop_size_px,
                               default_params, describe_crop, parse_crop,
                               validate_params)


def _usage_examples() -> str:
    return __doc__ if current_language() == "zh" else _USAGE_EXAMPLES_EN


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
        print(T('缺少依赖: ') + ", ".join(missing))
        print(T('请先执行:  pip install ') + " ".join(missing))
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
        description=T('透光浮雕工作室: 图片 → 3MF(平面/曲面/圆形/环形灯罩)'),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_usage_examples())
    p.add_argument("image", nargs="?", help=T('输入图片路径'))
    p.add_argument("--lang", choices=["zh", "en"], default=None,
                   help=T('界面/输出语言: zh 中文 / en English (默认跟随 LITHO_LANG, 再默认 zh)'))
    p.add_argument("-o", "--output", help=T('输出 3MF 路径(给了这个就走命令行模式)'))
    p.add_argument("--gui", action="store_true", help=T('打开图形界面'))
    p.add_argument("--mode", choices=["flat", "curved", "circular", "cylinder"],
                   help=T('成型模式: flat 平面 / curved 曲面 / circular 圆形 / cylinder 环形灯罩'))
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help=T('覆盖任意参数, 可重复, 例如 --set min_thickness=0.6'))
    p.add_argument("--best", action="store_true", help=T('先做一键最佳匹配'))
    p.add_argument("--crop", metavar="X,Y,W,H",
                   help=T('只保留图片的一块区域做浮雕(0~1 比例, 原点在左上角), 例如 --crop 0.25,0.1,0.5,0.6; 也可以用百分比 25%%,10%%,50%%,60%%'))
    p.add_argument("--preview-dir", help=T('导出三种预览图到该目录'))
    p.add_argument("--preview-size", type=int, default=640, help=T('预览图边长(像素)'))
    p.add_argument("--no-validate", action="store_true", help=T('跳过 3MF 自检'))
    p.add_argument("--list-params", action="store_true", help=T('列出全部可调参数'))
    p.add_argument("--check", metavar="FILE", help=T('校验一个已有 3MF 文件'))
    p.add_argument("--selftest", action="store_true", help=T('运行全部自动化测试'))
    p.add_argument("--version", action="version", version=f"Lithophane Studio {__version__}")
    return p


def print_params() -> None:
    print(T("{0:<22}{1:<8}{2:<12}{3}").format(T('参数'), T('类型'), T('默认'),
                                              T('范围/选项')))
    print("-" * 78)
    for spec in PARAM_SPECS:
        kind = spec["kind"]
        if kind in ("float", "int"):
            rng = f"{spec['min']:g} ~ {spec['max']:g} {T(spec.get('unit', ''))}"
        elif kind == "choice":
            rng = " / ".join(v for v, _t in spec["choices"])
        elif kind == "bool":
            rng = "true / false"
        else:
            rng = T('文本')
        tag = T('高级') if spec.get("advanced") else T('基础')
        print(f"{spec['key']:<22}{kind:<8}{str(T(spec['default'])):<12}{rng}   [{tag}] {T(spec['label'])}")


def main(argv: list[str] | None = None) -> int:
    _prescan_language(argv)
    _require_deps()
    args = build_arg_parser().parse_args(argv)
    if args.lang:
        set_language(args.lang)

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
            print(T('--set 参数格式应为 KEY=VALUE, 收到 {0!r}').format(item))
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
        print(T('命令行模式需要指定输入图片; 或者不带参数直接打开图形界面。'))
        return 2

    try:
        crop = parse_crop(args.crop)
    except ValueError as exc:
        print(T('选区参数错误: {0}').format(exc))
        return 2

    explicit: dict[str, str] = dict(overrides)
    if args.mode:
        explicit["output_mode"] = args.mode
    try:
        params = apply_overrides(default_params(), explicit) if explicit else default_params()
    except (KeyError, ValueError) as exc:
        print(T('参数错误: {0}').format(exc))
        return 2

    from lithophane import image_ops
    t0 = time.time()
    lum = image_ops.load_luminance(args.image)
    print(T('图片: {0}  ({1}×{2} px)').format(args.image, lum.shape[1], lum.shape[0]))

    if crop is not None:
        crop_w, crop_h = crop_size_px(lum.shape[1], lum.shape[0], crop)
        print(T('选区: {0}').format(describe_crop(crop, lum.shape[1], lum.shape[0])))

    # 没显式指定尺寸时, 按(选区的)比例自动匹配(和界面里的「导入即匹配」一致), 避免裁切/留白
    if not any(k in explicit for k in ("width_mm", "height_mm")):
        src_w, src_h = (crop_size_px(lum.shape[1], lum.shape[0], crop) if crop is not None
                        else (lum.shape[1], lum.shape[0]))
        fit = auto_fit_size(src_w, src_h, params)
        params = params.copy(width_mm=fit[0], height_mm=fit[1])
        print(T('已按{0}比例自动匹配尺寸: {1:g}×{2:g} mm (想自己指定就加 --set width_mm=… --set height_mm=…)').format(
            T('选区') if crop is not None else T('原图'), fit[0], fit[1]))

    if args.best:
        stats = image_ops.analyze(image_ops.crop_luminance(lum, crop))
        params, reasons = best_fit_params(stats, base=params)
        if explicit:
            params = apply_overrides(params, explicit)   # 显式指定的参数优先级最高
        print(T('一键匹配最佳设置:'))
        for r in reasons:
            print(f"  · {r}")
        if explicit:
            print(T('  (命令行显式指定的 {0} 已保留)').format(', '.join(explicit)))

    for warn in validate_params(params):
        print(f"  ! {warn}")

    out = args.output or os.path.splitext(args.image)[0] + ".3mf"
    summary = pipeline.generate(args.image, params, out_path=out,
                                preview_dir=args.preview_dir,
                                preview_size=args.preview_size, crop=crop)
    st = summary["stats"]
    rep = summary["3mf"]
    print(T('成型模式: {0}   网格: {1}×{2}   三角面: {3:,}   顶点: {4:,}').format(st['mode'], st['grid'][0], st['grid'][1], st['tris'], st['verts']))
    print(T('外形尺寸: {0:.2f} × {1:.2f} × {2:.2f} mm   厚度: {3}~{4} mm').format(st['size_x'], st['size_y'], st['size_z'], st['thickness_mm'][0], st['thickness_mm'][1]))
    print(T('3MF: {0}  {1:.2f} MB (压缩={2}, 原始 XML {3:.2f} MB)').format(rep['path'], rep['bytes'] / 1048576, rep['compressed'], rep['xml_bytes'] / 1048576))
    for note in summary["notes"]:
        print(T('  注: {0}').format(note))
    for warn in summary["warnings"]:
        print(f"  ! {warn}")

    ok = True
    if not args.no_validate:
        val = threemf.validate_3mf(out)
        ok = val["ok"] and rep["ok"]
        print(T('3MF 自检: {0}').format(T('通过 ✅') if ok else T('失败 ❌')))
        for issue in val["issues"]:
            print(f"  [!] {issue}")

    for mode, path in summary["previews"].items():
        print(T('预览[{0}]: {1}').format(mode, path))

    print(T('耗时 {0:.1f}s').format(time.time() - t0))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
