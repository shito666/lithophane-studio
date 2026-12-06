"""跨语言交叉验证: 用 Python 实现去校验网页版(JavaScript)生成的 3MF。

这是最有力的证据 —— 两个完全独立的实现(JS 打包 / Python 解析+几何校验)
如果对同一批文件得出一致结论, 说明 3MF 不是"自己写自己验"。

用法:
    python web/tests/cross_check.py            # 校验已有文件
    python web/tests/cross_check.py --build    # 先跑 node 测试生成文件再校验
"""

from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from lithophane import threemf  # noqa: E402

ART = os.path.join(ROOT, "debug", "artifacts")
NODE = os.environ.get("NODE_BIN", "node")


def build_with_node() -> int:
    script = os.path.join(ROOT, "web", "tests", "test_core.js")
    print(f"运行 node {script} …")
    proc = subprocess.run([NODE, script], cwd=ROOT)
    return proc.returncode


def main() -> int:
    if "--build" in sys.argv or not os.path.exists(os.path.join(ART, "web_flat.3mf")):
        code = build_with_node()
        if code != 0:
            print("Node 测试失败, 无法交叉验证")
            return code

    files = sorted(f for f in os.listdir(ART) if f.startswith("web_") and f.endswith(".3mf"))
    if not files:
        print("没有找到 web_*.3mf, 请先运行 node web/tests/test_core.js")
        return 2

    failed = 0
    for name in files:
        path = os.path.join(ART, name)
        rep = threemf.validate_3mf(path)
        status = "OK  " if rep["ok"] else "FAIL"
        info = rep["info"]
        print(f"[{status}] {name:<18} {info.get('bytes', 0) / 1024:8.1f} KB  "
              f"verts={info.get('verts')}  tris={info.get('tris')}  "
              f"size={info.get('size')}  volume={info.get('volume_mm3')} mm³")
        for issue in rep["issues"]:
            failed += 1
            print(f"        [!] {issue}")

    print("\n" + ("跨语言交叉验证全部通过 ✅" if failed == 0 else f"发现 {failed} 个问题 ❌"))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
