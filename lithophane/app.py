"""Tkinter 图形界面: 透光浮雕工作室。

界面结构:
    最顶部: 整体尺寸滑条(按原图比例等比缩放, 连动下面的宽/高)
    顶部工具条: 载入图片 | 选区(局部放大) | 还原所有设置 | 一键匹配最佳设置 | 🔴高级选项
    左侧参数区: 基础参数(+ 点击高级按钮后展开的高级参数), 可滚动
    右侧预览区: 立体 / 平面 / 背光 三种预览切换
    底部状态栏: 生成 3MF 按钮 + 进度 + 状态信息

"选区"打开一个独立的窗口: 在图上拖一个框, 只把这一块做成浮雕(等于局部放大);
模型的整体尺寸(顶部滑条)不受影响 —— 拖滑条时依旧按**选区**的比例等比缩放。

所有耗时工作(预览渲染、3MF 生成)都放在工作线程, 通过 queue 回到主线程刷新界面;
任何异常都会写入 debug/errors.jsonl (见 debug/errlog.py)。
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import traceback

import numpy as np
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
try:
    from debug import errlog
except ImportError:  # 极端情况下(目录被移动)也不至于崩
    errlog = None

from . import image_ops, pipeline, threemf
from .crop_editor import CropEditor
from .i18n import T
from .params import (FULL_CROP, PARAM_SPECS, SIZE_KEYS, SPEC_BY_KEY, Params, aspect_of,
                     auto_fit_size, best_fit_params, crop_is_full, crop_size_px,
                     default_params, describe_crop, long_edge, normalize_crop,
                     scaled_size, size_limits, validate_params)
from .preview import DEFAULT_VIEW

# --------------------------------------------------------------------------------------
# 主题
# --------------------------------------------------------------------------------------
BG = "#14161b"
PANEL = "#1d2028"
PANEL_ALT = "#232733"
FG = "#e8eaf0"
MUTED = "#8f96a5"
LINE = "#2f3440"
ACCENT = "#3d8bfd"
RED = "#d32f2f"
RED_DARK = "#a52222"
GREEN = "#2e9e5b"
GREEN_DARK = "#237a45"


def _pick_font(root: tk.Misc) -> str:
    try:
        families = set(tkfont.families(root))
    except tk.TclError:
        return "TkDefaultFont"
    for name in ("Microsoft YaHei UI", "Microsoft YaHei", "微软雅黑", "SimHei",
                 "PingFang SC", "Noto Sans CJK SC", "Segoe UI", "Helvetica"):
        if name in families:
            return name
    return "TkDefaultFont"


class LithophaneApp:
    """主窗口。"""

    PREVIEW_SIZE = 600

    def __init__(self, root: tk.Tk, image_path: str | None = None):
        self.root = root
        self.ui_font = _pick_font(root)
        self.params = default_params()
        self.lum = None                  # numpy 亮度数组(只读共享给工作线程)
        self.image_path: str | None = None
        self.preview_mode = "solid"
        self.advanced_visible = False
        self.busy = False
        # 顶部滑条用的「基准尺寸」= 上一步自动匹配出来的比例(通常就是原图/选区的比例)
        self.base_size: tuple[float, float] = (self.params.width_mm, self.params.height_mm)
        self._size_knob = float(self.params.width_mm)
        # 选区(局部放大): 归一化 (x, y, 宽, 高), 原点左上角; 整张图 = (0,0,1,1)
        self.crop: tuple[float, float, float, float] = FULL_CROP
        self.crop_editor: CropEditor | None = None
        # 预览视角: 左键拖动旋转(立体)/平移(平面·背光), 滚轮缩放, 双击复位
        self.view = dict(DEFAULT_VIEW)
        self._drag: tuple[int, int] | None = None
        self._zoom_job = None
        self._preview_job = None
        self._preview_token = 0
        self._preview_pending = False
        self.queue: queue.Queue = queue.Queue()
        self._last_result = None
        self._last_preview_img = None

        self._nums: dict[str, tk.DoubleVar] = {}
        self._svars: dict[str, tk.StringVar] = {}
        self._bools: dict[str, tk.BooleanVar] = {}
        self._choices: dict[str, tk.StringVar] = {}
        self._texts: dict[str, tk.StringVar] = {}
        self._combos: dict[str, ttk.Combobox] = {}
        self._advanced_rows: list[tk.Widget] = []
        self._row_map: dict[str, tk.Frame] = {}
        self._syncing = False

        self._setup_window()
        self._build_size_bar()
        self._build_topbar()
        self._build_body()
        self._build_statusbar()
        self._refresh_widgets()
        self._update_info(T('载入一张图片开始。支持 JPG / PNG / BMP / WebP / TIFF。'))

        self.root.after(80, self._poll)
        if image_path:
            self.load_image(image_path)

    # ----------------------------------------------------------------------------------
    # 窗口与样式
    # ----------------------------------------------------------------------------------
    def _setup_window(self) -> None:
        self.root.title(T('透光浮雕工作室 · Lithophane Studio'))
        self.root.configure(bg=BG)
        self.root.geometry("1240x920")
        self.root.minsize(1080, 760)
        self.root.report_callback_exception = self._on_tk_exception

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TScale", background=PANEL, troughcolor="#11131a",
                        bordercolor=PANEL, lightcolor=ACCENT, darkcolor=ACCENT)
        style.configure("TCombobox", fieldbackground="#11131a", background=PANEL_ALT,
                        foreground=FG, arrowcolor=FG, bordercolor=LINE,
                        lightcolor="#11131a", darkcolor="#11131a", gripcount=0,
                        selectbackground=ACCENT, selectforeground="#ffffff")
        style.map("TCombobox",
                  fieldbackground=[("readonly", "#11131a"), ("disabled", "#11131a")],
                  foreground=[("readonly", FG), ("disabled", MUTED)],
                  selectbackground=[("readonly", "#11131a")],
                  selectforeground=[("readonly", FG)],
                  background=[("readonly", PANEL_ALT), ("active", PANEL_ALT)],
                  arrowcolor=[("readonly", FG), ("active", FG)])
        self.root.option_add("*TCombobox*Listbox.background", "#11131a")
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        style.configure("TProgressbar", background=ACCENT, troughcolor="#11131a",
                        bordercolor=LINE, lightcolor=ACCENT, darkcolor=ACCENT)
        style.configure("Vertical.TScrollbar", background=PANEL_ALT, troughcolor=BG,
                        bordercolor=BG, arrowcolor=MUTED)

    def _btn(self, parent, text, command, *, bg=PANEL_ALT, fg=FG, width=None,
             font_size=10, bold=False, padx=12, pady=7):
        font = (self.ui_font, font_size, "bold" if bold else "normal")
        btn = tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                        activebackground=ACCENT if bg != RED else RED_DARK,
                        activeforeground="#ffffff", relief="flat", bd=0,
                        padx=padx, pady=pady, font=font, cursor="hand2",
                        highlightthickness=0)
        if width:
            btn.configure(width=width)
        return btn

    # ----------------------------------------------------------------------------------
    # 最顶部的整体尺寸滑条
    # ----------------------------------------------------------------------------------
    def _build_size_bar(self) -> None:
        """最顶上的一条等比缩放滑条: 按原图比例整体放缩, 并连动下面的宽/高。

        滑条刻度 = 模型长边(mm)。拖动它时宽/高会按「基准尺寸」的比例同步变化;
        反过来在下面手动改宽/高, 滑条也会跟着移动。
        """
        bar = tk.Frame(self.root, bg=PANEL_ALT, height=52)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)
        self._size_bar = bar

        tk.Label(bar, text=T('整体尺寸'), bg=PANEL_ALT, fg=FG,
                 font=(self.ui_font, 10, "bold")).pack(side="left", padx=(16, 4))
        tk.Label(bar, text=T('等比缩放'), bg=PANEL_ALT, fg=MUTED,
                 font=(self.ui_font, 8)).pack(side="left", padx=(0, 12))

        lo, hi = size_limits()
        self._size_var = tk.DoubleVar(value=self.params.width_mm)
        self._size_scale = ttk.Scale(bar, from_=lo, to=hi, orient="horizontal",
                                     variable=self._size_var, command=self._on_size_scale)
        self._size_scale.pack(side="left", fill="x", expand=True, padx=(0, 12), pady=14)

        self.lbl_size_value = tk.Label(bar, text="", bg=PANEL_ALT, fg=ACCENT,
                                       font=(self.ui_font, 9, "bold"))
        self.lbl_size_value.pack(side="right", padx=16)

        tk.Frame(self.root, bg=LINE, height=1).pack(side="top", fill="x")

    def _on_size_scale(self, value: str) -> None:
        """顶部滑条被拖动: 按基准比例等比改尺寸(会连动下面的宽/高输入框)。"""
        if getattr(self, "_syncing", False):
            return
        try:
            long_mm = float(value)
        except (TypeError, ValueError):
            return
        # 程序自己 set() 引起的回调(手动改宽/高时同步滑条位置)不是用户操作, 忽略之
        if abs(long_mm - self._size_knob) < 0.05:
            return
        mode = self._choices["output_mode"].get()
        w, h = scaled_size(self.base_size[0], self.base_size[1], long_mm, mode)
        self.params = self.current_params().copy(width_mm=w, height_mm=h)
        # 拖动滑条时每秒会来几十次事件, 只刷新尺寸相关控件(全量刷新会卡)
        prev = getattr(self, "_syncing", False)
        self._syncing = True
        try:
            for key, val in (("width_mm", w), ("height_mm", h)):
                self._nums[key].set(val)
                self._svars[key].set(self._fmt(val))
        finally:
            self._syncing = prev
        self._sync_size_controls()
        self._schedule_preview()

    def _sync_size_controls(self) -> None:
        """尺寸 -> 顶部滑条/文字(反向联动)。"""
        w = float(self.params.width_mm)
        h = float(self.params.height_mm)
        long_mm = long_edge(w, h)
        prev = getattr(self, "_syncing", False)
        self._syncing = True
        try:
            self._size_var.set(long_mm)
        finally:
            self._syncing = prev
        self._size_knob = long_mm

        cur_ratio = aspect_of(w, h)
        base_ratio = aspect_of(self.base_size[0], self.base_size[1])
        matched = abs(cur_ratio - base_ratio) <= 0.01 * max(1.0, base_ratio)
        self.lbl_size_value.configure(
            text=T('长边 {0:g} mm  ·  模型 {1:g} × {2:g} mm  ·  比例 {3:.2f}:1  ·  ').format(long_mm, w, h, cur_ratio)
                 + (T('已按原图比例匹配') if matched else T('手动比例(拖滑条回到原图比例)')))

    # ----------------------------------------------------------------------------------
    # 顶部工具条
    # ----------------------------------------------------------------------------------
    def _build_topbar(self) -> None:
        bar = tk.Frame(self.root, bg=PANEL, height=64)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)

        left = tk.Frame(bar, bg=PANEL)
        left.pack(side="left", padx=(16, 8), fill="y")
        tk.Label(left, text=T('透光浮雕工作室'), bg=PANEL, fg=FG,
                 font=(self.ui_font, 15, "bold")).pack(anchor="w", pady=(10, 0))
        tk.Label(left, text=T('Lithophane Studio · 图片 → 3MF'), bg=PANEL, fg=MUTED,
                 font=(self.ui_font, 8)).pack(anchor="w")

        right = tk.Frame(bar, bg=PANEL)
        right.pack(side="right", padx=16, pady=12)

        self.btn_load = self._btn(right, T('📂  载入图片'), self.load_image, padx=14)
        self.btn_load.pack(side="left", padx=4)

        self.btn_crop = self._btn(right, T('✂  选区（局部放大）'), self.open_crop_editor,
                                  bg="#3a3f4d", padx=14)
        self.btn_crop.pack(side="left", padx=4)

        self.btn_reset = self._btn(right, T('⟲  还原所有设置'), self.reset_all,
                                   bg="#3a3f4d", padx=14)
        self.btn_reset.pack(side="left", padx=4)

        self.btn_best = self._btn(right, T('★  一键匹配最佳设置'), self.auto_best,
                                  bg="#2b6cb0", padx=14, bold=True)
        self.btn_best.pack(side="left", padx=4)

        # 红色高级按钮
        self.btn_advanced = self._btn(right, T('🔴  高级选项 ▾'), self.toggle_advanced,
                                      bg=RED, fg="#ffffff", padx=16, bold=True)
        self.btn_advanced.pack(side="left", padx=(10, 0))

    # ----------------------------------------------------------------------------------
    # 选区(局部放大)
    # ----------------------------------------------------------------------------------
    def _source_image(self) -> Image.Image | None:
        """把内部亮度数组转成"顶部在上"的灰度图, 给选区窗口当底图。

        刻意从 self.lum 转, 而不是重新读文件 —— 这样选区窗口里的画面和真正参与
        计算的像素**完全一致**(同一份数据), 不会出现"框到的地方和实际切的不一样"。
        """
        if self.lum is None:
            return None
        up = np.ascontiguousarray(self.lum, dtype=np.float32)
        arr = np.flipud(np.clip(up, 0.0, 1.0))                     # y 向上 -> 顶部在上
        return Image.fromarray((arr * 255.0 + 0.5).astype(np.uint8), "L")

    def cropped_lum(self):
        """当前选区对应的亮度数组(分析/预览/导出都看这一块)。"""
        if self.lum is None:
            return None
        return image_ops.crop_luminance(self.lum, self.crop)

    def open_crop_editor(self) -> CropEditor | None:
        """打开选区窗口: 在图上拖一块区域, 只把这块做成浮雕。"""
        if self.lum is None:
            messagebox.showinfo(T('还没有图片'), T('请先点「载入图片」选择一张图片。'))
            return None
        if self.crop_editor is not None and self.crop_editor.alive:
            self.crop_editor.win.lift()
            return self.crop_editor
        src = self._source_image()
        if src is None:
            return None
        self.crop_editor = CropEditor(self.root, src, self.crop, self.apply_crop,
                                      font=self.ui_font)
        self._set_status(T('选区窗口已打开: 在图上拖出一个框, 点「确定」只把这块做成浮雕。'))
        return self.crop_editor

    def apply_crop(self, crop) -> None:
        """应用选区: 只保留这一块, 并且按这一块的比例重新匹配模型尺寸。

        关键点: **整体大小(长边)不变** —— 顶部滑条、下面的宽/高输入框全都照旧联动,
        只是比例跟着选区走; 选区越小, 同样的模型尺寸下局部放大倍数越高。
        """
        self.crop = normalize_crop(crop)
        if self.lum is None:
            self._update_crop_button()
            return
        img_h, img_w = self.lum.shape[0], self.lum.shape[1]
        cw, ch = crop_size_px(img_w, img_h, self.crop)
        params = self.current_params()
        self.base_size = auto_fit_size(cw, ch, params)             # 保持当前长边
        self.params = params.copy(width_mm=self.base_size[0], height_mm=self.base_size[1])
        self._refresh_widgets()
        self._update_crop_button()
        self._set_status(T('已应用选区: ') + describe_crop(self.crop, img_w, img_h) +
                         T('  ·  模型尺寸 {0:g}×{1:g} mm').format(self.base_size[0], self.base_size[1]))
        self._schedule_preview()

    def _update_crop_button(self) -> None:
        if crop_is_full(self.crop):
            self.btn_crop.configure(text=T('✂  选区（局部放大）'))
        else:
            x, y, w, h = normalize_crop(self.crop)
            self.btn_crop.configure(text=T('✂  选区 {0:.0f}%×{1:.0f}%').format(w * 100, h * 100))

    # ----------------------------------------------------------------------------------
    # 主体
    # ----------------------------------------------------------------------------------
    def _build_body(self) -> None:
        body = tk.Frame(self.root, bg=BG)
        body.pack(side="top", fill="both", expand=True)

        self._build_params_panel(body)
        self._build_preview_panel(body)

    def _build_params_panel(self, parent) -> None:
        wrap = tk.Frame(parent, bg=BG, width=400)
        wrap.pack(side="left", fill="y", padx=(10, 6), pady=10)
        wrap.pack_propagate(False)

        header = tk.Frame(wrap, bg=BG)
        header.pack(fill="x")
        tk.Label(header, text=T('参数设置'), bg=BG, fg=FG,
                 font=(self.ui_font, 11, "bold")).pack(side="left")
        self.lbl_advanced_state = tk.Label(header, text=T('高级参数已隐藏'), bg=BG, fg=MUTED,
                                           font=(self.ui_font, 8))
        self.lbl_advanced_state.pack(side="right")

        canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0, width=384)
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview,
                               style="Vertical.TScrollbar")
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        inner = tk.Frame(canvas, bg=BG)
        window = canvas.create_window((0, 0), window=inner, anchor="nw")

        def _on_config(_event=None):
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(window, width=canvas.winfo_width())

        inner.bind("<Configure>", _on_config)
        canvas.bind("<Configure>", _on_config)
        self._param_canvas = canvas
        self._param_inner = inner

        def _wheel(event):
            canvas.yview_scroll(int(-event.delta / 120), "units")

        def _bind_wheel(widget):
            widget.bind("<MouseWheel>", _wheel)
            for child in widget.winfo_children():
                _bind_wheel(child)

        canvas.bind("<MouseWheel>", _wheel)
        inner.bind("<MouseWheel>", _wheel)

        # 基础参数
        self._section(inner, T('基础参数'))
        for spec in PARAM_SPECS:
            if not spec.get("advanced"):
                self._make_row(inner, spec, advanced=False)

        # 高级参数(默认不 pack)
        self.adv_header = tk.Frame(inner, bg=BG)
        tk.Frame(self.adv_header, bg=RED, height=2).pack(fill="x", pady=(14, 6))
        tk.Label(self.adv_header, text=T('🔴 高级参数'), bg=BG, fg=RED,
                 font=(self.ui_font, 10, "bold")).pack(anchor="w")
        tk.Label(self.adv_header, text=T('改动这些参数会直接影响打印效果与文件体积'),
                 bg=BG, fg=MUTED, font=(self.ui_font, 8)).pack(anchor="w")
        self._advanced_rows.append(self.adv_header)

        for spec in PARAM_SPECS:
            if spec.get("advanced"):
                row = self._make_row(inner, spec, advanced=True)
                self._advanced_rows.append(row)

        _bind_wheel(inner)

    def _section(self, parent, title: str) -> tk.Frame:
        frame = tk.Frame(parent, bg=BG)
        frame.pack(fill="x", pady=(8, 4))
        tk.Label(frame, text=title, bg=BG, fg=ACCENT,
                 font=(self.ui_font, 10, "bold")).pack(anchor="w")
        tk.Frame(frame, bg=LINE, height=1).pack(fill="x", pady=(4, 0))
        return frame

    # -- 单行参数控件 ---------------------------------------------------------------
    def _make_row(self, parent, spec: dict, advanced: bool) -> tk.Frame:
        key = spec["key"]
        kind = spec["kind"]
        row = tk.Frame(parent, bg=BG)
        self._row_map[key] = row
        if not advanced:
            row.pack(fill="x", pady=(6, 0))   # 高级参数先不显示, 等点红色按钮再 pack

        label = tk.Label(row, text=T(spec["label"]), bg=BG, fg=FG,
                         font=(self.ui_font, 9), anchor="w")
        label.pack(anchor="w")

        hint = self._hint_text(spec)
        if hint:
            tk.Label(row, text=hint, bg=BG, fg=MUTED, font=(self.ui_font, 8),
                     anchor="w", justify="left", wraplength=366).pack(anchor="w")

        line = tk.Frame(row, bg=BG)
        line.pack(fill="x", pady=(2, 0))

        if kind in ("float", "int"):
            var = tk.DoubleVar(value=float(getattr(self.params, key)))
            svar = tk.StringVar(value=self._fmt(getattr(self.params, key)))
            self._nums[key] = var
            self._svars[key] = svar
            span = float(spec["max"]) - float(spec["min"])
            if span <= 1200:
                scale = ttk.Scale(line, from_=float(spec["min"]), to=float(spec["max"]),
                                  orient="horizontal", variable=var,
                                  command=lambda v, k=key: self._on_scale(k, v))
                scale.pack(side="left", fill="x", expand=True, padx=(0, 6))
            entry = tk.Entry(line, textvariable=svar, width=8, bg="#11131a", fg=FG,
                             insertbackground=FG, relief="flat", justify="center",
                             font=(self.ui_font, 9), highlightthickness=1,
                             highlightbackground=LINE, highlightcolor=ACCENT)
            entry.pack(side="right")
            entry.bind("<Return>", lambda e, k=key: self._on_entry(k))
            entry.bind("<FocusOut>", lambda e, k=key: self._on_entry(k))
        elif kind == "bool":
            bvar = tk.BooleanVar(value=bool(getattr(self.params, key)))
            self._bools[key] = bvar
            chk = tk.Checkbutton(line, text=T('开启'), variable=bvar, bg=BG, fg=FG,
                                 activebackground=BG, activeforeground=FG,
                                 selectcolor="#11131a", font=(self.ui_font, 9),
                                 command=lambda k=key: self._on_change(k))
            chk.pack(side="left")
        elif kind == "choice":
            cvar = tk.StringVar(value=getattr(self.params, key))
            self._choices[key] = cvar
            labels = [T(text) for _v, text in spec["choices"]]
            combo = ttk.Combobox(line, values=labels, state="readonly",
                                 font=(self.ui_font, 9), width=22)
            combo.current([v for v, _t in spec["choices"]].index(cvar.get()))
            combo.pack(side="left", fill="x", expand=True)
            combo.bind("<<ComboboxSelected>>",
                       lambda e, k=key: self._on_choice(k))
            self._combos[key] = combo
        else:  # str
            tvar = tk.StringVar(value=str(getattr(self.params, key)))
            self._texts[key] = tvar
            entry = tk.Entry(line, textvariable=tvar, bg="#11131a", fg=FG,
                             insertbackground=FG, relief="flat",
                             font=(self.ui_font, 9), highlightthickness=1,
                             highlightbackground=LINE, highlightcolor=ACCENT)
            entry.pack(side="left", fill="x", expand=True)
            entry.bind("<Return>", lambda e, k=key: self._on_change(k))
            entry.bind("<FocusOut>", lambda e, k=key: self._on_change(k))
        return row

    def _hint_text(self, spec: dict) -> str:
        kind = spec["kind"]
        unit = T(spec.get("unit", ""))
        if kind in ("float", "int"):
            lo, hi = spec["min"], spec["max"]
            rng = T('可调范围 {0:g} ~ {1:g} {2}').format(lo, hi, unit).strip()
        elif kind == "choice":
            rng = " / ".join(T(text) for _v, text in spec["choices"])
        else:
            rng = T(spec.get("help", ""))
        help_text = T(spec.get("help", ""))
        if help_text and kind in ("float", "int"):
            return f"{rng} · {help_text}"
        return rng

    # ----------------------------------------------------------------------------------
    # 预览区
    # ----------------------------------------------------------------------------------
    def _build_preview_panel(self, parent) -> None:
        wrap = tk.Frame(parent, bg=BG)
        wrap.pack(side="left", fill="both", expand=True, padx=(6, 12), pady=10)

        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")

        tk.Label(head, text=T('预览模式'), bg=BG, fg=FG,
                 font=(self.ui_font, 10, "bold")).pack(side="left", padx=(0, 8))

        self.mode_buttons: dict[str, tk.Button] = {}
        labels = [("solid", T('🧊 立体')), ("flat", T('▦ 平面')), ("backlight", T('💡 背光'))]
        for mode, text in labels:
            btn = self._btn(head, text, lambda m=mode: self.set_preview_mode(m),
                            bg=PANEL_ALT, padx=14, pady=5)
            btn.pack(side="left", padx=3)
            self.mode_buttons[mode] = btn

        self.lbl_hint = tk.Label(head, text=T('左键拖动旋转 · 滚轮缩放 · 双击复位'),
                                 bg=BG, fg=MUTED, font=(self.ui_font, 8))
        self.lbl_hint.pack(side="left", padx=(6, 0))
        self.lbl_preview_status = tk.Label(head, text="", bg=BG, fg=MUTED,
                                           font=(self.ui_font, 8))
        self.lbl_preview_status.pack(side="right")

        holder = tk.Frame(wrap, bg="#0b0c10", highlightthickness=1,
                          highlightbackground=LINE)
        holder.pack(fill="both", expand=True, pady=(8, 6))
        self.preview_label = tk.Label(holder, bg="#0b0c10", fg=MUTED,
                                      text=T('预览区\n\n载入图片后这里会显示效果'),
                                      font=(self.ui_font, 11))
        self.preview_label.pack(fill="both", expand=True, padx=4, pady=4)
        # 预览交互: 左键拖动 / 滚轮缩放 / 双击复位
        self.preview_label.bind("<ButtonPress-1>", self._on_view_down)
        self.preview_label.bind("<B1-Motion>", self._on_view_drag)
        self.preview_label.bind("<ButtonRelease-1>", self._on_view_up)
        self.preview_label.bind("<Double-Button-1>", lambda e: self.reset_view())
        self.preview_label.bind("<MouseWheel>", self._on_view_wheel)

        info = tk.Frame(wrap, bg=BG)
        info.pack(fill="x")
        self.lbl_info = tk.Label(info, text="", bg=BG, fg=MUTED, justify="left",
                                 anchor="w", font=(self.ui_font, 9))
        self.lbl_info.pack(side="left", fill="x", expand=True)

        btns = tk.Frame(info, bg=BG)
        btns.pack(side="right")
        self._btn(btns, T('保存预览图'), self.save_preview, bg=PANEL_ALT,
                  padx=10, pady=4).pack(side="right")
        self._btn(btns, T('⟲ 重置视角'), self.reset_view, bg=PANEL_ALT,
                  padx=10, pady=4).pack(side="right", padx=(0, 6))

    # ----------------------------------------------------------------------------------
    # 底部
    # ----------------------------------------------------------------------------------
    def _build_statusbar(self) -> None:
        bar = tk.Frame(self.root, bg=PANEL, height=64)
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)

        self.btn_generate = self._btn(bar, T('🖨  生成 3MF 文件'), self.generate_3mf,
                                      bg=GREEN, fg="#ffffff", padx=20, pady=8,
                                      font_size=11, bold=True)
        self.btn_generate.pack(side="left", padx=16, pady=12)

        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=160)
        self.progress.pack(side="left", padx=(0, 12))

        self.lbl_status = tk.Label(bar, text=T('就绪'), bg=PANEL, fg=FG, anchor="w",
                                   font=(self.ui_font, 9))
        self.lbl_status.pack(side="left", fill="x", expand=True)

    # ----------------------------------------------------------------------------------
    # 参数 -> 控件同步
    # ----------------------------------------------------------------------------------
    @staticmethod
    def _fmt(value) -> str:
        try:
            if isinstance(value, int) or float(value).is_integer():
                return f"{int(round(float(value)))}"
        except (TypeError, ValueError):
            return str(value)
        return f"{float(value):.4g}"

    def current_params(self) -> Params:
        kw = {}
        for spec in PARAM_SPECS:
            key, kind = spec["key"], spec["kind"]
            if kind == "bool":
                kw[key] = bool(self._bools[key].get())
            elif kind == "choice":
                kw[key] = self._choices[key].get()
            elif kind == "str":
                kw[key] = self._texts[key].get()
            elif kind == "int":
                kw[key] = int(round(float(self._nums[key].get())))
            else:
                kw[key] = float(self._nums[key].get())
        return Params(**kw)

    def _refresh_widgets(self) -> None:
        """把 self.params 写回所有控件。"""
        self._syncing = True
        try:
            for spec in PARAM_SPECS:
                key, kind = spec["key"], spec["kind"]
                value = getattr(self.params, key)
                if kind in ("float", "int"):
                    self._nums[key].set(float(value))
                    self._svars[key].set(self._fmt(value))
                elif kind == "bool":
                    self._bools[key].set(bool(value))
                elif kind == "choice":
                    self._choices[key].set(value)
                    combo = self._combos[key]
                    combo.current([v for v, _t in spec["choices"]].index(value))
                else:
                    self._texts[key].set(str(value))
            self._sync_size_controls()
            self._update_crop_button()
            self._apply_visibility()
        finally:
            self._syncing = False

    def _apply_visibility(self) -> None:
        """根据模式/高级开关显示或隐藏相关参数行。"""
        mode = self._choices["output_mode"].get()
        # 只与当前模式相关的参数置灰(而不是隐藏, 便于对照)
        curve_keys = ("curve_radius_mm", "curve_angle_deg", "curve_direction")
        for key in curve_keys:
            self._set_row_state(key, enabled=(mode == "curved"))
        self._set_row_state("hole_mm", enabled=(mode == "circular"))
        # 圆形模式下高度由直径决定, 置灰避免误解
        self._set_row_state("height_mm", enabled=(mode != "circular"))
        if not self.advanced_visible:
            self.lbl_advanced_state.configure(text=T('高级参数已隐藏'))
        else:
            self.lbl_advanced_state.configure(text=T('高级参数已展开'))

    def _set_row_state(self, key: str, enabled: bool) -> None:
        row = getattr(self, "_row_map", {}).get(key)
        if row is None:
            return
        color = FG if enabled else "#5a606d"
        for child in self._walk(row):
            if isinstance(child, ttk.Combobox):
                state = "readonly" if enabled else "disabled"
            else:
                state = "normal" if enabled else "disabled"
            try:
                child.configure(state=state)
            except tk.TclError:
                pass
            if isinstance(child, (tk.Label, tk.Checkbutton)):
                try:
                    child.configure(fg=color if enabled else "#5a606d")
                except tk.TclError:
                    pass

    def _walk(self, widget):
        yield widget
        for child in widget.winfo_children():
            yield from self._walk(child)

    # -- 控件事件 ------------------------------------------------------------------
    def _on_scale(self, key: str, value: str) -> None:
        if getattr(self, "_syncing", False):
            return
        spec = SPEC_BY_KEY[key]
        try:
            v = float(value)
        except ValueError:
            return
        if spec["kind"] == "int":
            v = round(v)
            self._nums[key].set(v)
        self._svars[key].set(self._fmt(v))
        self._on_change(key)

    def _on_entry(self, key: str) -> None:
        if getattr(self, "_syncing", False):
            return
        spec = SPEC_BY_KEY[key]
        raw = self._svars[key].get().strip()
        try:
            v = float(raw)
        except ValueError:
            self._svars[key].set(self._fmt(self._nums[key].get()))
            return
        v = max(float(spec["min"]), min(float(spec["max"]), v))
        if spec["kind"] == "int":
            v = round(v)
        self._nums[key].set(v)
        self._svars[key].set(self._fmt(v))
        self._on_change(key)

    def _on_choice(self, key: str) -> None:
        if getattr(self, "_syncing", False):
            return
        spec = SPEC_BY_KEY[key]
        combo = self._combos[key]
        index = combo.current()
        if index < 0:
            return
        self._choices[key].set(spec["choices"][index][0])
        self._on_change(key)

    def _on_change(self, key: str) -> None:
        if getattr(self, "_syncing", False):
            return
        self.params = self.current_params()
        # 圆盘(圆形)只有直径一个自由度: 一切到圆形就把尺寸收成正方形, 免得两者对不上
        if key == "output_mode" and self.params.output_mode == "circular":
            side = long_edge(self.params.width_mm, self.params.height_mm)
            self.params = self.params.copy(width_mm=side, height_mm=side)
            self._refresh_widgets()
            self._schedule_preview()
            return
        self._apply_visibility()
        self._sync_size_controls()
        self._schedule_preview()

    # ----------------------------------------------------------------------------------
    # 三个顶部动作
    # ----------------------------------------------------------------------------------
    def reset_all(self) -> None:
        """还原所有设置(含预览视角与选区)。"""
        self.params = default_params()
        self.view = dict(DEFAULT_VIEW)
        self.crop = FULL_CROP
        self._update_crop_button()
        # 有图片时, 尺寸回到"按原图比例自动匹配"的状态, 而不是硬邦邦的正方形
        if self.lum is not None:
            self.base_size = auto_fit_size(self.lum.shape[1], self.lum.shape[0], self.params)
            self.params = self.params.copy(width_mm=self.base_size[0],
                                           height_mm=self.base_size[1], fit_mode="contain")
            note = (T('尺寸已按原图比例重置为 {0:g}×{1:g} mm。').format(self.base_size[0], self.base_size[1]))
        else:
            self.base_size = (self.params.width_mm, self.params.height_mm)
            note = ""
        self._refresh_widgets()
        self._set_status(T('已还原所有设置为默认值。') + note)
        self._schedule_preview()

    def auto_best(self) -> None:
        """一键匹配最佳设置。"""
        if self.lum is None:
            messagebox.showinfo(T('还没有图片'), T('请先点「载入图片」选择一张图片。'))
            return
        from . import image_ops
        # 有选区时按选中的那一块来判断(否则会被画面外的内容带偏)
        stats = image_ops.analyze(image_ops.crop_luminance(self.lum, self.crop))
        new_params, reasons = best_fit_params(stats, base=self.current_params())
        self.params = new_params
        if not crop_is_full(self.crop):
            reasons.insert(0, T('已按选区(局部)统计画面特征, 而不是整张图。'))
        self._refresh_widgets()
        self._schedule_preview()
        self._set_status(T('已应用最佳设置。'))
        messagebox.showinfo(
            T('一键匹配最佳设置'),
            T('已根据这张图片自动配置:\n\n') + "\n".join(f"· {r}" for r in reasons) +
            T('\n\n图片: {0}×{1}px, 平均亮度 {2:.2f}, 对比度 {3:.2f}').format(stats['width'], stats['height'], stats['mean'], stats['std']))

    def toggle_advanced(self) -> None:
        """红色高级按钮: 展开 / 收起高级参数。"""
        self.advanced_visible = not self.advanced_visible
        if self.advanced_visible:
            for row in self._advanced_rows:
                row.pack(fill="x")
            self.btn_advanced.configure(text=T('🔴  高级选项 ▴'))
            self._set_status(T('高级参数已展开, 可调曲面半径、中心孔、精度、压缩等。'))
        else:
            for row in self._advanced_rows:
                row.pack_forget()
            self.btn_advanced.configure(text=T('🔴  高级选项 ▾'))
            self._set_status(T('高级参数已收起。'))
        self._apply_visibility()
        self.root.after(20, lambda: self._param_canvas.configure(
            scrollregion=self._param_canvas.bbox("all")))

    # ----------------------------------------------------------------------------------
    # 图片
    # ----------------------------------------------------------------------------------
    def load_image(self, path: str | None = None) -> None:
        if path is None:
            path = filedialog.askopenfilename(
                title=T('选择图片'),
                filetypes=[(T('图片'), "*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff *.gif"),
                           (T('所有文件'), "*.*")])
            if not path:
                return
        from . import image_ops
        try:
            lum = image_ops.load_luminance(path)
        except Exception as exc:  # noqa: BLE001
            self._log_error("gui.load_image", exc)
            messagebox.showerror(T('打开失败'), T('无法读取这张图片:\n{0}').format(exc))
            return
        if lum.size == 0 or lum.shape[0] < 2 or lum.shape[1] < 2:
            messagebox.showerror(T('图片太小'), T('图片尺寸过小, 无法生成浮雕。'))
            return
        self.lum = lum
        self.image_path = os.path.abspath(path)
        self.crop = FULL_CROP           # 换图片 = 选区回到整张图
        if self.crop_editor is not None and self.crop_editor.alive:
            self.crop_editor.close()    # 旧图上的选区框对新图没有意义
        # 导入图片时自动匹配尺寸: 模型比例 = 原图比例, 这样「完整适应」既不裁切也不留白
        params = self.current_params()
        self.base_size = auto_fit_size(lum.shape[1], lum.shape[0], params)
        self.params = params.copy(width_mm=self.base_size[0], height_mm=self.base_size[1],
                                  fit_mode="contain")
        self._refresh_widgets()
        self._update_crop_button()
        self._set_status(T('已载入: {0}  ({1}×{2})  ·  已按原图比例自动匹配尺寸 {3:g}×{4:g} mm  ·  需要局部放大就点「✂ 选区」').format(os.path.basename(path), lum.shape[1], lum.shape[0], self.base_size[0], self.base_size[1]))
        self._schedule_preview()

    def save_preview(self) -> None:
        if self._last_preview_img is None:
            messagebox.showinfo(T('暂无预览'), T('先生成预览再保存。'))
            return
        path = filedialog.asksaveasfilename(
            title=T('保存预览图'), defaultextension=".png",
            initialfile=f"preview_{self.preview_mode}.png",
            filetypes=[(T('PNG 图片'), "*.png")])
        if not path:
            return
        self._last_preview_img.save(path)
        self._set_status(T('预览图已保存: {0}').format(path))

    def set_preview_mode(self, mode: str) -> None:
        self.preview_mode = mode
        for m, btn in self.mode_buttons.items():
            btn.configure(bg=ACCENT if m == mode else PANEL_ALT)
        self.view["panX"] = 0.0
        self.view["panY"] = 0.0
        self.lbl_hint.configure(text=T('左键拖动旋转 · 滚轮缩放 · 双击复位')
                                if mode == "solid" else
                                T('左键拖动平移 · 滚轮缩放 · 双击复位'))
        self._schedule_preview(immediate=True)

    # -- 预览视角交互 ------------------------------------------------------------
    def reset_view(self) -> None:
        self.view = dict(DEFAULT_VIEW)
        if self.lum is not None:
            self._start_preview()

    def _on_view_down(self, event) -> None:
        if self.lum is None:
            return
        self._drag = (event.x, event.y)

    def _on_view_drag(self, event) -> None:
        if self.lum is None or self._drag is None:
            return
        dx = event.x - self._drag[0]
        dy = event.y - self._drag[1]
        self._drag = (event.x, event.y)
        if self.preview_mode == "solid":
            self.view["yaw"] = float(self.view.get("yaw", 24.0)) + dx * 0.45
            self.view["pitch"] = max(-89.0, min(89.0,
                                                float(self.view.get("pitch", 14.0)) - dy * 0.45))
        else:
            self.view["panX"] = float(self.view.get("panX", 0.0)) + dx
            self.view["panY"] = float(self.view.get("panY", 0.0)) + dy
        self._start_preview(fast=True)

    def _on_view_up(self, event=None) -> None:
        if self._drag is None:
            return
        self._drag = None
        if self.lum is not None:
            self._start_preview()

    def _on_view_wheel(self, event) -> None:
        if self.lum is None:
            return
        factor = 1.1 if getattr(event, "delta", 0) > 0 else 1.0 / 1.1
        zoom = float(self.view.get("zoom", 1.0)) * factor
        self.view["zoom"] = max(0.25, min(12.0, zoom))
        self._start_preview(fast=True)
        if self._zoom_job is not None:
            try:
                self.root.after_cancel(self._zoom_job)
            except (tk.TclError, ValueError):
                pass
        self._zoom_job = self.root.after(180, lambda: self._start_preview())

    # ----------------------------------------------------------------------------------
    # 预览调度(去抖 + 工作线程)
    # ----------------------------------------------------------------------------------
    def _schedule_preview(self, immediate: bool = False) -> None:
        if self._preview_job is not None:
            try:
                self.root.after_cancel(self._preview_job)
            except (tk.TclError, ValueError):
                pass
            self._preview_job = None
        delay = 0 if immediate else 220
        self._preview_job = self.root.after(delay, self._start_preview)

    def _start_preview(self, fast: bool = False) -> None:
        self._preview_job = None
        if self.lum is None:
            return
        if self._preview_pending:
            self._schedule_preview()
            return
        self._preview_pending = True
        self._preview_token += 1
        token = self._preview_token
        params = self.current_params()
        mode = self.preview_mode
        lum = self.lum
        crop = self.crop                 # 预览只看选中的这一块
        view = dict(self.view)
        self.lbl_preview_status.configure(text=T('渲染中…'))
        threading.Thread(target=self._preview_worker,
                         args=(token, lum, params, mode, view, fast, crop),
                         daemon=True).start()

    def _preview_worker(self, token: int, lum, params, mode: str, view: dict,
                        fast: bool = False, crop=None) -> None:
        try:
            t0 = time.time()
            img = pipeline.preview_for(lum, params, mode, size=self.PREVIEW_SIZE,
                                       view=view, fast=fast, crop=crop)
            self.queue.put(("preview", token, img, (time.time() - t0) * 1000.0, params, mode))
        except Exception as exc:  # noqa: BLE001
            self._log_error("gui.preview_worker", exc)
            self.queue.put(("preview_error", token, str(exc)))

    # ----------------------------------------------------------------------------------
    # 生成 3MF
    # ----------------------------------------------------------------------------------
    def generate_3mf(self) -> None:
        if self.lum is None:
            messagebox.showinfo(T('还没有图片'), T('请先点「载入图片」选择一张图片。'))
            return
        if self.busy:
            return
        base = "lithophane"
        if self.image_path:
            base = os.path.splitext(os.path.basename(self.image_path))[0] + "_lithophane"
        path = filedialog.asksaveasfilename(
            title=T('保存 3MF'), defaultextension=".3mf", initialfile=base + ".3mf",
            filetypes=[(T('3MF 模型'), "*.3mf")])
        if not path:
            return
        self._set_busy(True, T('正在生成 3MF …'))
        params = self.current_params()
        lum = self.lum
        crop = self.crop
        threading.Thread(target=self._export_worker, args=(path, lum, params, crop),
                         daemon=True).start()

    def _export_worker(self, path: str, lum, params, crop=None) -> None:
        try:
            t0 = time.time()
            result = pipeline.prepare(lum, params, need_mesh=True, crop=crop)
            rep = pipeline.export_3mf(result, path)
            # 几百万面的模型逐三角形深度自检要两分多钟; 网格封闭性/法线朝向在 export_3mf 里已查过
            val = threemf.validate_3mf(path, deep=result.mesh.n_tris <= 1500000)
            self.queue.put(("export_done", path, rep, val, result, time.time() - t0))
        except Exception as exc:  # noqa: BLE001
            self._log_error("gui.export_worker", exc)
            self.queue.put(("export_error", str(exc), traceback.format_exc()))

    # ----------------------------------------------------------------------------------
    # 队列轮询
    # ----------------------------------------------------------------------------------
    def _poll(self) -> None:
        try:
            while True:
                msg = self.queue.get_nowait()
                self._handle(msg)
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _handle(self, msg) -> None:
        kind = msg[0]
        if kind == "preview":
            _, token, img, ms, params, mode = msg
            if token != self._preview_token:
                return          # 过期结果: 丢弃, 保持 pending 让新任务继续
            self._preview_pending = False
            self._last_preview_img = img
            photo = ImageTk.PhotoImage(img)
            self._photo = photo
            self.preview_label.configure(image=photo, text="")
            self.lbl_preview_status.configure(text=f"{ms:.0f} ms")
            self._update_info_for(params, mode)
        elif kind == "preview_error":
            if msg[1] == self._preview_token:
                self._preview_pending = False
                self.lbl_preview_status.configure(text=T('预览失败'))
                self._update_info(T('预览失败: {0}').format(msg[2]))
        elif kind == "export_done":
            _, path, rep, val, result, secs = msg
            self._last_result = result
            self._set_busy(False, "")
            self._update_info_from_result(result)
            size_mb = rep["bytes"] / 1048576.0
            if val["ok"] and rep["ok"]:
                self._set_status(T('✅ 已生成 {0}  {1:.2f} MB / {2:,} 三角面 / {3:.1f}s').format(os.path.basename(path), size_mb, rep['tris'], secs))
                notes = list(result.warnings)
                extra = (T('\n\n提示:\n') + "\n".join(f"· {w}" for w in notes)) if notes else ""
                messagebox.showinfo(
                    T('生成完成'),
                    T('文件已保存:\n{0}\n\n体积: {1:.2f} MB (原始 XML {2:.2f} MB)\n三角面: {3:,}\n顶点: {4:,}\n耗时: {5:.1f}s\n3MF 结构自检: 通过 ✅{6}').format(path, size_mb, rep['xml_bytes'] / 1048576.0, rep['tris'], rep['verts'], secs, extra))
            else:
                issues = list(val["issues"]) + list(rep.get("issues", []))
                self._set_status(T('⚠️ 生成完成, 但自检发现问题, 详见 debug/errors.jsonl'))
                messagebox.showwarning(T('自检发现问题'), "\n".join(issues[:10]))
        elif kind == "export_error":
            self._set_busy(False, "")
            self._set_status(T('❌ 生成失败, 详情见 debug/errors.jsonl'))
            messagebox.showerror(T('生成失败'), msg[1])

    # ----------------------------------------------------------------------------------
    # 杂项
    # ----------------------------------------------------------------------------------
    def _update_info_for(self, params: Params, mode: str) -> None:
        if self.lum is None:
            return
        label = T(pipeline.PREVIEW_LABELS.get(mode, mode))
        mode_text = T(dict(SPEC_BY_KEY["output_mode"]["choices"]).get(params.output_mode,
                                                                     params.output_mode))
        crop_text = ("" if crop_is_full(self.crop) else
                     "   |   " + describe_crop(self.crop, self.lum.shape[1], self.lum.shape[0]))
        self._update_info(
            T('预览: {0}   |   成型: {1}   |   尺寸: {2:g}×{3:g} mm   |   厚度: {4:g}~{5:g} mm   |   细节: {6:g} px/mm{7}').format(label, mode_text, params.width_mm, params.height_mm, params.min_thickness, params.max_thickness, params.px_per_mm, crop_text))

    def _update_info_from_result(self, result) -> None:
        st = result.stats()
        if result.warnings:
            self._set_status(T('提示: ') + T('；').join(result.warnings))
        self._update_info(
            T('成型: {0}  |  网格: {1}×{2}  |  三角面: {3:,}  |  外形: {4:.1f}×{5:.1f}×{6:.1f} mm  |  厚度: {7}~{8} mm').format(st['mode'], st['grid'][0], st['grid'][1], st['tris'], st['size_x'], st['size_y'], st['size_z'], st['thickness_mm'][0], st['thickness_mm'][1]))

    def _update_info(self, text: str) -> None:
        self.lbl_info.configure(text=text)

    def _set_status(self, text: str) -> None:
        self.lbl_status.configure(text=text)
        self.root.update_idletasks()

    def _set_busy(self, busy: bool, text: str) -> None:
        self.busy = busy
        if busy:
            self.progress.start(12)
            self.btn_generate.configure(state="disabled", bg="#255c37")
            self._set_status(text)
        else:
            self.progress.stop()
            self.btn_generate.configure(state="normal", bg=GREEN)
            self.root.update_idletasks()

    def _log_error(self, context: str, exc: BaseException) -> None:
        if errlog is not None:
            errlog.log_error(context, exc)

    def _on_tk_exception(self, exc_type, exc_value, exc_tb) -> None:
        """Tk 回调异常兜底: 写入错误日志并提示, 不让界面直接崩掉。"""
        detail = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        if errlog is not None:
            errlog.log_error("tk.callback", exc_value, note="Tkinter 回调异常")
        self._set_status(T('❌ 界面异常: {0} (已记录到 debug/errors.jsonl)').format(exc_value))
        try:
            messagebox.showerror(T('程序内部错误'),
                                 T('{0}\n\n已记录到 debug/errors.jsonl, 可据此排查。').format(exc_value))
        except tk.TclError:
            pass


def run(image_path: str | None = None) -> int:
    root = tk.Tk()
    app = LithophaneApp(root, image_path=image_path)
    root.mainloop()
    return 0
