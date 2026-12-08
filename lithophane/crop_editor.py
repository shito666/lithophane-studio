"""选区编辑器: 在图片上拖一个框, 只把这一块做成浮雕(局部放大)。

单独一个文件的原因: 它要在图片上画框、画八个手柄、锁比例, 和主界面的参数表/预览区
没有关系; 而且把"显示坐标 <-> 归一化选区"的换算集中在一处, 测试可以直接调用
set_rect_px() / confirm() 而不用真的拖鼠标。

坐标约定:
    显示画布坐标 —— 原点左上角, 和用户看到的画面一致;
    归一化选区 —— (x, y, 宽, 高) 都是 0~1 的比例, 同样以左上角为原点。
    由于显示画布是等比缩放的, 显示像素的宽高比 = 原图像素的宽高比,
    所以比例锁定直接在显示坐标里算即可。
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from .i18n import T
from .params import crop_rect_px, describe_crop, normalize_crop

__all__ = ["CropEditor", "RATIOS"]

BG = "#14161b"
PANEL = "#1d2028"
PANEL_ALT = "#232733"
FG = "#e8eaf0"
MUTED = "#8f96a5"
LINE = "#2f3440"
ACCENT = "#3d8bfd"
GREEN = "#2e9e5b"

#: 比例预设: (按钮文字, 宽/高 或 None=自由)
RATIOS: tuple[tuple[str, float | None], ...] = (
    (T('自由'), None), ("1:1", 1.0), ("4:3", 4 / 3), ("3:2", 1.5), ("16:9", 16 / 9),
)


class CropEditor:
    """一个独立的选区窗口(模态感, 但不抢焦点, 免得影响自动测试)。"""

    MAX_W = 760          # 显示画布最大宽度
    MAX_H = 560          # 显示画布最大高度
    MAX_ZOOM = 3.0       # 小图最多放大 3 倍显示, 否则太小没法拖
    HANDLE = 5           # 手柄半边长(像素)
    MIN_DISP_PX = 12     # 选区在屏幕上的最小边长, 防止拖成一条线

    def __init__(self, parent: tk.Misc, image: Image.Image, crop,
                 on_apply, font: str = "TkDefaultFont"):
        self.on_apply = on_apply
        self.font = font
        self.image = image
        self.img_w, self.img_h = image.size
        self.alive = False          # 窗口还没建好, 先别让 set_rect_px 去画
        self.ratio: float | None = None
        self._drag: tuple[str, int, int, list[float]] | None = None

        scale = min(self.MAX_W / self.img_w, self.MAX_H / self.img_h, self.MAX_ZOOM)
        self.disp_w = max(24, int(round(self.img_w * scale)))
        self.disp_h = max(24, int(round(self.img_h * scale)))
        shown = image.resize((self.disp_w, self.disp_h), Image.LANCZOS)
        self.photo = ImageTk.PhotoImage(shown)

        # 当前选区(显示坐标, 左上角原点)
        self.rect: list[float] = [0.0, 0.0, float(self.disp_w), float(self.disp_h)]
        self.set_rect_px(crop_rect_px(self.img_w, self.img_h, crop))

        self.win = tk.Toplevel(parent)
        self.win.title(T('选择浮雕区域 · 局部放大'))
        self.win.configure(bg=BG)
        self.win.protocol("WM_DELETE_WINDOW", self.cancel)
        self._build()
        self.alive = True
        self._redraw()
        self._update_info()

    # ------------------------------------------------------------------ 界面
    def _build(self) -> None:
        head = tk.Frame(self.win, bg=PANEL)
        head.pack(fill="x")
        tk.Label(head, text=T('✂  选择浮雕区域'), bg=PANEL, fg=FG,
                 font=(self.font, 11, "bold")).pack(side="left", padx=(14, 6), pady=8)
        tk.Label(head, text=T('在图上拖出想要的局部 → 只把这一块做成浮雕（其余部分不要）'),
                 bg=PANEL, fg=MUTED, font=(self.font, 8)).pack(side="left")

        bar = tk.Frame(self.win, bg=PANEL_ALT)
        bar.pack(fill="x")
        tk.Label(bar, text=T('比例'), bg=PANEL_ALT, fg=FG,
                 font=(self.font, 9, "bold")).pack(side="left", padx=(14, 6), pady=6)
        self._ratio_buttons: dict[str, tk.Button] = {}
        for text, value in RATIOS:
            disp = T(text)
            btn = tk.Button(bar, text=disp, bg=PANEL_ALT, fg=FG, relief="flat", bd=0,
                            padx=10, pady=3, font=(self.font, 9), cursor="hand2",
                            command=lambda v=value: self.apply_ratio(v))
            btn.pack(side="left", padx=2, pady=5)
            self._ratio_buttons[disp] = btn

        self.canvas = tk.Canvas(self.win, width=self.disp_w, height=self.disp_h,
                                bg="#0b0c10", highlightthickness=1,
                                highlightbackground=LINE, cursor="crosshair")
        self.canvas.pack(padx=14, pady=(10, 6))
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw", tags="img")
        self.canvas.bind("<ButtonPress-1>", self._on_down)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_up)

        self.lbl_crop = tk.Label(self.win, text="", bg=BG, fg=ACCENT,
                                 font=(self.font, 9, "bold"))
        self.lbl_crop.pack(anchor="w", padx=14)
        tk.Label(self.win, text=T('原图 {0}×{1}px · 选区越小, 局部放大倍数越高（浮雕就会越大越清晰）').format(self.img_w, self.img_h),
                 bg=BG, fg=MUTED, font=(self.font, 8)).pack(anchor="w", padx=14, pady=(0, 6))

        foot = tk.Frame(self.win, bg=PANEL)
        foot.pack(fill="x")
        tk.Button(foot, text=T('整张图（自动铺满）'), bg="#3a3f4d", fg=FG, relief="flat",
                  bd=0, padx=12, pady=6, font=(self.font, 9), cursor="hand2",
                  command=self.reset_full).pack(side="left", padx=14, pady=10)
        tk.Button(foot, text=T('确定（用这块区域）'), bg=GREEN, fg="#ffffff", relief="flat",
                  bd=0, padx=16, pady=6, font=(self.font, 9, "bold"), cursor="hand2",
                  command=self.confirm).pack(side="right", padx=(6, 14), pady=10)
        tk.Button(foot, text=T('取消'), bg=PANEL_ALT, fg=FG, relief="flat", bd=0,
                  padx=14, pady=6, font=(self.font, 9), cursor="hand2",
                  command=self.cancel).pack(side="right", pady=10)
        self.win.lift()

    # ------------------------------------------------------------------ 选区
    def set_rect_px(self, rect) -> None:
        """设置选区(显示坐标), 自动夹到画布内并保证最小尺寸。"""
        x0, y0, x1, y1 = (float(v) for v in rect)
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0

        min_px = min(self.MIN_DISP_PX, self.disp_w, self.disp_h)
        if self.ratio:
            # 锁比例: 以请求矩形的中心为准, 取「能放进画布、不超过请求尺寸」的同比例矩形;
            # 先夹中心再定大小, 这样夹边之后比例依然精确成立。
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            w = max(x1 - x0, (y1 - y0) * self.ratio)
            w = max(min_px, min(w, self.disp_w, self.disp_h * self.ratio))
            h = w / self.ratio
            cx = min(self.disp_w - w / 2.0, max(w / 2.0, cx))
            cy = min(self.disp_h - h / 2.0, max(h / 2.0, cy))
            self.rect = [cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0]
        else:
            if x1 - x0 < min_px:
                x1 = x0 + min_px
            if y1 - y0 < min_px:
                y1 = y0 + min_px
            x0 = min(max(0.0, x0), self.disp_w - min_px)
            y0 = min(max(0.0, y0), self.disp_h - min_px)
            x1 = min(self.disp_w, max(x1, x0 + min_px))
            y1 = min(self.disp_h, max(y1, y0 + min_px))
            self.rect = [x0, y0, x1, y1]

        if self.alive:
            self._redraw()
            self._update_info()

    def current_crop(self) -> tuple[float, float, float, float]:
        """当前选区 -> 归一化 (x, y, 宽, 高), 原点左上角。"""
        x0, y0, x1, y1 = self.rect
        return normalize_crop(((x0 / self.disp_w), (y0 / self.disp_h),
                               ((x1 - x0) / self.disp_w), ((y1 - y0) / self.disp_h)))

    def apply_ratio(self, ratio: float | None) -> None:
        self.ratio = ratio
        self._paint_ratios()
        self.set_rect_px(self.rect)

    def _paint_ratios(self) -> None:
        for text, value in RATIOS:
            active = (value == self.ratio)
            self._ratio_buttons[T(text)].configure(bg=ACCENT if active else PANEL_ALT,
                                                   fg="#ffffff" if active else FG)

    def reset_full(self) -> None:
        """整张图(自动铺满): 选区 = 整张图片。"""
        self.ratio = None
        self._paint_ratios()
        self.rect = [0.0, 0.0, float(self.disp_w), float(self.disp_h)]
        self._redraw()
        self._update_info()

    def confirm(self) -> None:
        crop = self.current_crop()
        self.close()
        if self.on_apply is not None:
            self.on_apply(crop)

    def cancel(self) -> None:
        self.close()

    def close(self) -> None:
        self.alive = False
        try:
            self.win.destroy()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ 鼠标
    def _hit(self, x: float, y: float) -> str:
        x0, y0, x1, y1 = self.rect
        mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        r = self.HANDLE + 3
        handles = {"nw": (x0, y0), "n": (mx, y0), "ne": (x1, y0), "e": (x1, my),
                   "se": (x1, y1), "s": (mx, y1), "sw": (x0, y1), "w": (x0, my)}
        for name, (px, py) in handles.items():
            if abs(x - px) <= r and abs(y - py) <= r:
                return name
        if x0 <= x <= x1 and y0 <= y <= y1:
            return "move"
        return "new"

    def _on_down(self, event) -> None:
        self._drag = (self._hit(event.x, event.y), event.x, event.y, list(self.rect))

    def _on_drag(self, event) -> None:
        if self._drag is None:
            return
        mode, sx, sy, start = self._drag
        dx, dy = event.x - sx, event.y - sy
        if mode == "new":
            self.set_rect_px([min(sx, event.x), min(sy, event.y),
                              max(sx, event.x), max(sy, event.y)])
            return
        if mode == "move":
            w, h = start[2] - start[0], start[3] - start[1]
            nx = min(self.disp_w - w, max(0.0, start[0] + dx))
            ny = min(self.disp_h - h, max(0.0, start[1] + dy))
            self.set_rect_px([nx, ny, nx + w, ny + h])
            return
        x0, y0, x1, y1 = start
        if "n" in mode:
            y0 += dy
        if "s" in mode:
            y1 += dy
        if "w" in mode:
            x0 += dx
        if "e" in mode:
            x1 += dx
        self.set_rect_px([x0, y0, x1, y1])

    def _on_up(self, event=None) -> None:
        self._drag = None

    # ------------------------------------------------------------------ 绘制
    def _redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        c.create_image(0, 0, image=self.photo, anchor="nw")
        x0, y0, x1, y1 = self.rect
        dims = ((0, 0, self.disp_w, y0), (0, y1, self.disp_w, self.disp_h - y1),
                (0, y0, x0, y1 - y0), (x1, y0, self.disp_w - x1, y1 - y0))
        for rx, ry, rw, rh in dims:                       # 选区外压暗
            if rw > 0.5 and rh > 0.5:
                c.create_rectangle(rx, ry, rx + rw, ry + rh, fill="#000000",
                                   stipple="gray50", outline="")
        for k in (1, 2):                                  # 三分线
            gx = x0 + (x1 - x0) * k / 3.0
            gy = y0 + (y1 - y0) * k / 3.0
            c.create_line(gx, y0, gx, y1, fill="#ffffff", width=1)
            c.create_line(x0, gy, x1, gy, fill="#ffffff", width=1)
        c.create_rectangle(x0, y0, x1, y1, outline=ACCENT, width=2)
        r = self.HANDLE
        mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        for hx, hy in ((x0, y0), (mx, y0), (x1, y0), (x1, my), (x1, y1), (mx, y1),
                       (x0, y1), (x0, my)):
            c.create_rectangle(hx - r, hy - r, hx + r, hy + r, fill=ACCENT,
                               outline="#ffffff", width=1)

    def _update_info(self) -> None:
        crop = self.current_crop()
        text = describe_crop(crop, self.img_w, self.img_h)
        self.lbl_crop.configure(text=(T('选区 = 整张图（不裁剪）') if text == T('整张图')
                                      else text))
