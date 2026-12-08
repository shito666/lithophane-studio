"""用无头 Edge 给网页版拍若干状态的真实界面截图（供视频用）。

做法：复制一份 HTML，在 </body> 前注入脚本，把示例图当作本地文件塞进 file input，
再按需点按钮；用 --virtual-time-budget 让定时器跑完再截图。
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "web", "lithophane_studio.html")
DEMO = os.path.join(ROOT, "examples", "demo_photo.png")
OUT = os.path.join(ROOT, "debug", "artifacts")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

ACTIONS = {
    "hero": "",
    "flat": "document.querySelectorAll('#modes button')[1].click();",
    "advanced": "document.getElementById('btnAdv').click();",
    "backlight": "document.querySelectorAll('#modes button')[2].click();",
    "circular": (
        "var s=document.querySelectorAll('select')[0];"
        "s.value='circular';s.dispatchEvent(new Event('change'));"
        "document.querySelectorAll('#modes button')[2].click();"
    ),
    "cylinder": (
        "var s=document.querySelectorAll('select')[0];"
        "s.value='cylinder';s.dispatchEvent(new Event('change'));"
        "document.querySelectorAll('#modes button')[1].click();"
    ),
    "circular_solid": (
        "var s=document.querySelectorAll('select')[0];"
        "s.value='circular';s.dispatchEvent(new Event('change'));"
        "document.querySelectorAll('#modes button')[0].click();"
    ),
    "curved_solid": (
        "var s=document.querySelectorAll('select')[0];"
        "s.value='curved';s.dispatchEvent(new Event('change'));"
        "document.querySelectorAll('#modes button')[0].click();"
    ),
    "cylinder_solid": (
        "var s=document.querySelectorAll('select')[0];"
        "s.value='cylinder';s.dispatchEvent(new Event('change'));"
        "document.querySelectorAll('#modes button')[0].click();"
    ),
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
    try { __ACTION__ } catch (e) { document.title = 'ERR ' + e.message; }
  }, 400);
})();
</script>
</body>
"""


def build(state: str) -> str:
    with open(APP, "r", encoding="utf-8") as f:
        html = f.read()
    with open(DEMO, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    inject = DRIVER.replace("__B64__", b64).replace("__ACTION__", ACTIONS[state])
    assert html.count("</body>") == 1, html.count("</body>")
    html = html.replace("</body>", inject)
    path = os.path.join(OUT, f"shot_{state}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return path


def shoot(state: str) -> str:
    src = build(state)
    png = os.path.join(OUT, f"ui_{state}.png")
    if os.path.exists(png):
        os.remove(png)
    cmd = [
        EDGE,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--hide-scrollbars",
        "--force-device-scale-factor=2",
        "--window-size=1600,1000",
        "--virtual-time-budget=15000",
        "--screenshot=" + png,
        "file:///" + src.replace("\\", "/"),
    ]
    subprocess.run(cmd, capture_output=True, timeout=180)
    ok = os.path.exists(png)
    print(f"{state:10s} {'OK' if ok else 'FAIL'} {os.path.getsize(png) if ok else 0} bytes")
    return png


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    states = sys.argv[1:] or list(ACTIONS)
    for s in states:
        shoot(s)
