"""打发布包:把仓库里该发的东西压成两个 zip(中文版 / 英文版)。

用法:
    python tools/build_release.py            # 输出到 debug/release/
    python tools/build_release.py --out DIR

两个包内容一致(都含源码、两套启动器、两份网页版),差别只在包根目录的
START_HERE.txt 用哪种语言、推荐哪个入口 —— 这样谁也不会因为下错包而用不了。
"""
from __future__ import annotations

import argparse
import os
import shutil
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION = "1.2.0"

INCLUDE_DIRS = ["lithophane", "web", "tests", "tools", "examples"]
INCLUDE_FILES = [
    "README.md",
    "README.zh-CN.md",
    "LICENSE",
    "requirements.txt",
    "lithophane_studio.py",
    "启动_图形界面.bat",
    "Start_App_EN.bat",
    "运行_全部测试.bat",
    ".gitignore",
]
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", "node_modules", "debug"}
SKIP_SUFFIX = {".pyc", ".pyo", ".zip"}

START_ZH = """透光浮雕工作室 v{ver} — 中文版
=================================

1) 双击  启动_图形界面.bat       打开桌面版(中文界面)
2) 或者双击  lithophane_studio_zh.html   打开网页版(单个 HTML,离线可用,不用装 Python)

想要英文界面?双击 Start_App_EN.bat,或命令行:
    python lithophane_studio.py --lang en

完整说明见 README.zh-CN.md。
"""

START_EN = """Lithophane Studio v{ver} — English build
============================================

1) Double-click  Start_App_EN.bat     to launch the desktop app (English UI)
2) Or double-click  lithophane_studio_en.html   for the single-file web version
   (offline, no Python needed)

Want the Chinese UI? Double-click 启动_图形界面.bat, or run:
    python lithophane_studio.py --lang zh

Full documentation: README.md
"""


def _iter_files():
    for name in INCLUDE_FILES:
        path = os.path.join(ROOT, name)
        if os.path.isfile(path):
            yield name, path
    for top in INCLUDE_DIRS:
        base = os.path.join(ROOT, top)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in sorted(filenames):
                if os.path.splitext(fn)[1].lower() in SKIP_SUFFIX:
                    continue
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, ROOT).replace("\\", "/")
                yield rel, full


def build(out_dir: str) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    files = list(_iter_files())
    print(f"{len(files)} files")
    made = []
    for lang, start in (("zh", START_ZH), ("en", START_EN)):
        name = f"lithophane-studio-v{VERSION}-{lang}.zip"
        path = os.path.join(out_dir, name)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for rel, full in files:
                zf.write(full, f"lithophane-studio-v{VERSION}/{rel}")
            # 网页版在包根目录再放一份,方便直接双击
            for src, dst in (("web/lithophane_studio.html", "lithophane_studio_zh.html"),
                             ("web/lithophane_studio_en.html", "lithophane_studio_en.html")):
                p = os.path.join(ROOT, src)
                if os.path.isfile(p):
                    zf.write(p, f"lithophane-studio-v{VERSION}/{dst}")
            zf.writestr(f"lithophane-studio-v{VERSION}/START_HERE.txt", start.format(ver=VERSION))
        print(f"{name}: {os.path.getsize(path) / 1024:.0f} KB")
        made.append(path)
    return made


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "debug", "release"))
    args = ap.parse_args()
    if os.path.isdir(args.out):
        for fn in os.listdir(args.out):
            if fn.endswith(".zip"):
                os.remove(os.path.join(args.out, fn))
    made = build(args.out)
    for p in made:
        print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
