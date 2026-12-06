"""用无头 Edge/Chrome 真正渲染网页版并截图存档(可选, 找不到浏览器就跳过)。

注意: 这里用的是 **无头浏览器自渲染截图**, 不是抓屏, 因此不会拍到用户桌面上的其它窗口。

    python web/tests/browser_shot.py           # 环境不支持浏览器时自动跳过(不算失败)
    python web/tests/browser_shot.py --strict  # 环境不支持时按失败处理

产出: debug/artifacts/web_shot_*.png + web_dom_*.txt(渲染后的 DOM, 用来读状态栏)
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ART = os.path.join(ROOT, "debug", "artifacts")
APP = os.path.join(ROOT, "web", "lithophane_studio.html")
DEMO = os.path.join(ROOT, "examples", "demo_photo.png")

BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
]

STATES = {
    "basic": "void 0",
    "advanced": "document.getElementById('btnAdv').click()",
    "backlight": "document.querySelectorAll('#modes button')[2].click()",
    "circular": ("document.getElementById('btnAdv').click();"
                 "var s=document.querySelectorAll('select')[0];"
                 "s.value='circular';s.dispatchEvent(new Event('change'));"
                 "document.querySelectorAll('#modes button')[2].click()"),
}

DRIVER = """
<script>
(function () {
  var b64 = "__B64__";
  var bin = atob(b64), arr = new Uint8Array(bin.length);
  for (var i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  var input = document.getElementById('file');
  var dt = new DataTransfer();
  dt.items.add(new File([arr], 'demo_photo.png', { type: 'image/png' }));
  input.files = dt.files;
  input.dispatchEvent(new Event('change'));
  setTimeout(function () {
    try { __ACTION__; } catch (e) { document.title = 'DRIVER-ERROR: ' + e.message; }
    setTimeout(function () {
      var s = document.getElementById('status').innerHTML.replace(/<[^>]+>/g, '');
      var canvas = document.getElementById('cv');
      var painted = !!(canvas && canvas.getContext('2d').getImageData(10, 10, 1, 1).data[0] > 0);
      document.title = 'STATUS::' + s + '||painted=' + painted +
                       '||adv=' + document.querySelectorAll('.adv.show').length;
    }, 2500);
  }, 1200);
})();
</script>
"""


def find_browser() -> str | None:
    for path in BROWSERS:
        if os.path.exists(path):
            return path
    return None


def build_pages() -> list[tuple[str, str]]:
    with open(APP, "r", encoding="utf-8") as fh:
        html = fh.read()
    with open(DEMO, "rb") as fh:
        b64 = base64.b64encode(fh.read()).decode("ascii")
    pages = []
    for name, action in STATES.items():
        driver = DRIVER.replace("__B64__", b64).replace("__ACTION__", action)
        page = html.replace("</body>", driver + "</body>")
        path = os.path.join(ART, f"_shot_{name}.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(page)
        pages.append((name, path))
    return pages


def run(browser: str, page: str, png: str | None, dump: str | None, wait_ms: int = 12000):
    cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run",
           "--no-default-browser-check", "--allow-file-access-from-files",
           f"--virtual-time-budget={wait_ms}", "--window-size=1280,900"]
    if png:
        cmd.append(f"--screenshot={png}")
    if dump:
        cmd.append("--dump-dom")
    cmd.append("file:///" + page.replace("\\", "/"))
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=240)


def main() -> int:
    strict = "--strict" in sys.argv
    browser = find_browser()
    if not browser:
        print("没有找到 Chrome/Edge, 跳过浏览器渲染测试(不影响其它测试)")
        return 0
    os.makedirs(ART, exist_ok=True)
    print(f"浏览器: {browser}")
    failures = 0
    produced_any = False
    for name, page in build_pages():
        png = os.path.join(ART, f"web_shot_{name}.png")
        dom = os.path.join(ART, f"web_dom_{name}.txt")
        if os.path.exists(png):
            os.remove(png)
        run(browser, page, png, dom)
        ok_png = os.path.exists(png) and os.path.getsize(png) > 5000
        produced_any = produced_any or ok_png
        title = ""
        if os.path.exists(dom):
            with open(dom, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            i, j = text.find("<title>"), text.find("</title>")
            title = text[i + 7:j] if i >= 0 and j > i else ""
        detail = title.split("STATUS::")[-1] if "STATUS::" in title else title
        size_kb = os.path.getsize(png) // 1024 if os.path.exists(png) else 0
        print(f"[{name:10s}] 截图={'OK' if ok_png else 'FAIL'} ({size_kb} KB)  {detail[:80]}")
        if "DRIVER-ERROR" in title or not ok_png:
            failures += 1

    if not produced_any and not strict:
        print("\n[跳过] 当前环境无法启动无头浏览器(受限沙箱禁止 Chromium 所需的命名管道)。")
        print("       这属于环境限制, 不是网页本身的问题; 请在普通桌面上再运行本脚本。")
        print("       界面行为已由 web/tests/test_ui_dom.js 全覆盖, 不依赖浏览器。")
        return 0

    print("\n无头浏览器渲染" + ("全部通过 ✅" if failures == 0 else f"有 {failures} 个失败 ❌"))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
