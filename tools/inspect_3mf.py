"""解剖一个已有 3MF, 看它是怎么做出来的(顶点密度/厚度范围/曲面还是平面/是否封闭)。

用法:  python tools/inspect_3mf.py 某个文件.3mf
"""

from __future__ import annotations

import os
import re
import sys
import time
import zipfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lithophane import geometry  # noqa: E402


def main(path: str) -> int:
    t0 = time.time()
    print(f"文件: {path}")
    print(f"大小: {os.path.getsize(path) / 1048576:.2f} MB")
    with zipfile.ZipFile(path) as zf:
        print("包内部件:")
        for info in zf.infolist():
            print(f"   {info.filename:<40} {info.file_size / 1048576:8.2f} MB -> "
                  f"{info.compress_size / 1048576:6.2f} MB")
        model_names = [n for n in zf.namelist() if n.endswith(".model")]
        text = zf.read(model_names[0]).decode("utf-8", errors="replace")
        others = [n for n in zf.namelist()
                  if n not in ("[Content_Types].xml", "_rels/.rels") and not n.endswith(".model")]
        for name in others[:6]:
            head = zf.read(name)[:400].decode("utf-8", errors="replace")
            print(f"\n--- {name} (前 400 字节) ---\n{head}")

    head_end = text.find("<vertices>")
    print("\n--- 文件头 ---")
    print(text[:head_end][:900])

    n_v = text.count("<vertex ")
    n_t = text.count("<triangle ")
    print(f"\n顶点 {n_v:,}  三角形 {n_t:,}")

    # 快速提取数值
    vs = text.find("<vertices>") + len("<vertices>")
    ve = text.find("</vertices>")
    ts = text.find("<triangles>") + len("<triangles>")
    te = text.find("</triangles>")
    verts = np.asarray(re.findall(r'-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?', text[vs:ve]),
                       dtype=np.float64).reshape(-1, 3)
    tris = np.asarray(re.findall(r'\d+', text[ts:te].replace("v1=\"", " ").replace("v2=\"", " ")
                                 .replace("v3=\"", " ").replace("<triangle", " ")
                                 .replace("\"/>", " ")),
                      dtype=np.int64).reshape(-1, 3)
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    print(f"包围盒: {hi[0]-lo[0]:.2f} × {hi[1]-lo[1]:.2f} × {hi[2]-lo[2]:.2f} mm  "
          f"(z: {lo[2]:.3f} ~ {hi[2]:.3f})")

    mesh = geometry.Mesh(verts, tris, {})
    t1 = time.time()
    issues = geometry.mesh_issues(mesh)
    print(f"网格自检({time.time()-t1:.1f}s): {'OK 封闭流形/法线朝外' if not issues else issues}")
    print(f"有向体积: {mesh.volume():.1f} mm³")

    # 结构判断: 顶点数 vs 三角形数, 推测是矩形网格还是圆盘
    ratio = n_t / n_v
    print(f"\n三角形/顶点 = {ratio:.3f}  (矩形网格≈2, 圆盘≈2)")
    # 每层 z 的分布
    zs = np.unique(np.round(verts[:, 2], 4))
    print(f"唯一 z 值个数: {zs.size}  (约等于 2 说明就是 背面平面 + 正面浮雕)")
    if zs.size >= 2:
        print(f"z 范围: {zs.min():.3f} ~ {zs.max():.3f}  最薄的 5 个值: {zs[:5]}")
    print(f"耗时 {time.time()-t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
