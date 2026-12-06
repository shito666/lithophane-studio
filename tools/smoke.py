"""快速冒烟测试: 三种模式各跑一遍全流程, 打印结果, 供开发期快速定位问题。

用法:
    python tools/smoke.py            # 完整(默认参数)
    python tools/smoke.py --fast     # 低分辨率, 秒级返回
"""

from __future__ import annotations

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lithophane import geometry, params as P, pipeline, threemf  # noqa: E402
from tests import _helpers  # noqa: E402


def main() -> int:
    fast = "--fast" in sys.argv
    img = _helpers.make_test_image(480, 480, "mixed")
    lum = _helpers.load_lum(img)
    print(f"测试图片: {img}  亮度 shape={lum.shape} mean={lum.mean():.3f}")

    failures = 0
    for mode in ("flat", "curved", "circular"):
        p = P.default_params().copy(output_mode=mode)
        if fast:
            p = p.copy(px_per_mm=1.0, max_triangles=120000)
        t0 = time.time()
        res = pipeline.prepare(lum, p, need_mesh=True)
        dt = time.time() - t0
        stats = res.stats()
        print(f"\n[{mode}] {dt:.2f}s  grid={stats['grid']} tris={stats.get('tris')} "
              f"verts={stats.get('verts')} thickness={stats['thickness_mm']}")
        for note in res.notes:
            print("   注:", note)
        for warn in res.warnings:
            print("   警告:", warn)
        if res.mesh is not None:
            issues = geometry.mesh_issues(res.mesh)
            if issues:
                failures += 1
                print("   [网格问题]", issues)
            else:
                print("   网格检查: OK (封闭流形/法线朝外/无退化)")

        out = _helpers.artifact_path(f"smoke_{mode}.3mf")
        rep = pipeline.export_3mf(res, out)
        v = threemf.validate_3mf(out)
        print(f"   3MF: {rep['bytes'] / 1024:.0f} KB  tris={rep['tris']}  校验={'OK' if v['ok'] else 'FAIL'}")
        for issue in v["issues"]:
            failures += 1
            print("   [3MF问题]", issue)

        for pm in pipeline.PREVIEW_MODES:
            pv = pipeline.preview_for(lum, p, pm, size=420)
            path = _helpers.artifact_path(f"smoke_{mode}_{pm}.png")
            pv.save(path)
        print("   预览已导出到 debug/artifacts/")

    print("\n结果:", "全部通过" if failures == 0 else f"{failures} 个问题")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
