"""解剖 Bambu Studio / MakerWorld 导出的 3MF 工程: 看它的网格尺寸、采样间距、厚度区间。

用法: python tools/inspect_bambu.py <文件.3mf>
"""

from __future__ import annotations

import os
import sys
import time
import warnings
import zipfile

import numpy as np

warnings.filterwarnings("ignore")


def _numbers_from(tag_open: bytes, tag_close: bytes, raw: bytes) -> np.ndarray | None:
    a = raw.find(tag_open)
    b = raw.find(tag_close)
    if a < 0 or b < 0:
        return None
    block = raw[a + len(tag_open):b]
    for token in (b'<vertex ', b'<triangle ', b'x="', b'y="', b'z="', b'v1="', b'v2="', b'v3="',
                  b'"/>', b'"'):
        block = block.replace(token, b" ")
    try:
        arr = np.fromstring(block, dtype=np.float64, sep=" ")
    except Exception:
        return None
    return arr


def main(path: str) -> int:
    t0 = time.time()
    print(f"文件: {path}  ({os.path.getsize(path) / 1048576:.1f} MB)")
    with zipfile.ZipFile(path) as zf:
        models = [n for n in zf.namelist() if n.endswith(".model")]
        print("模型部件: " + ", ".join(
            f"{n}({zf.getinfo(n).file_size / 1048576:.1f}MB)" for n in models))
        target = max(models, key=lambda n: zf.getinfo(n).file_size)
        print(f"最大部件: {target}")

        # 小文件: 读打印配置看关键参数
        for cfg in ("Metadata/model_settings.config", "Metadata/project_settings.config",
                    "Metadata/slice_info.config"):
            if cfg in zf.namelist() and zf.getinfo(cfg).file_size < 400000:
                text = zf.read(cfg).decode("utf-8", errors="replace")
                print(f"\n--- {cfg} 摘要 ---")
                for line in text.splitlines():
                    low = line.lower()
                    if any(k in low for k in ("layer_height", "wall_loop", "sparse_infill",
                                              "name=", "size", "scale", "print_settings",
                                              "filament", "nozzle")):
                        print("  " + line.strip()[:170])

        raw = zf.read(target)
    print(f"\n读取 {len(raw) / 1048576:.1f} MB, 用时 {time.time()-t0:.1f}s")

    n_v = raw.count(b"<vertex ")
    n_t = raw.count(b"<triangle ")
    print(f"顶点 {n_v:,}   三角形 {n_t:,}")

    head = raw[:raw.find(b"<vertices>")][:1200].decode("utf-8", errors="replace")
    print("\n--- 模型头 ---")
    print(head[:800])

    t1 = time.time()
    nums = _numbers_from(b"<vertices>", b"</vertices>", raw)
    if nums is None or nums.size % 3:
        print("顶点解析失败")
        return 1
    verts = nums.reshape(-1, 3)
    print(f"\n顶点解析 {time.time()-t1:.1f}s")
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    size = hi - lo
    print(f"包围盒: {size[0]:.2f} × {size[1]:.2f} × {size[2]:.2f} mm")
    print(f"Z: {lo[2]:.4f} ~ {hi[2]:.4f}  (厚度区间 {size[2]:.3f} mm)")

    # 采样间距估计: 假设是规则网格
    side = int(round(np.sqrt(verts.shape[0] / 2)))     # 正反面各一半
    if side > 1:
        print(f"假设正反面各半 -> 单面网格约 {side}×{side}, "
              f"采样间距 ≈ {size[0] / max(1, side - 1):.4f} mm "
              f"(≈{max(1, side - 1) / max(1e-6, size[0]):.1f} 点/mm)")

    zs = np.unique(np.round(verts[:, 2], 3))
    print(f"唯一 Z 值: {zs.size}   最小的几个: {zs[:6]}")
    print(f"总耗时 {time.time()-t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
