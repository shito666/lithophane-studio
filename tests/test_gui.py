"""界面测试: 用真实的 Tk 窗口跑一遍所有按钮与预览流程, 并截图存档。

如果当前环境没有图形显示, 会自动跳过(不影响其它测试)。
"""

from __future__ import annotations

import os
import time
import unittest

import tkinter as tk

import numpy as np

from lithophane import pipeline, threemf
from lithophane import app as app_module
from lithophane.app import LithophaneApp
from lithophane.params import SPEC_BY_KEY, crop_is_full, default_params
from lithophane.preview import DEFAULT_VIEW
from tests import _helpers


class _FakeBox:
    """拦截弹窗, 避免测试被阻塞, 同时记录弹窗内容。"""

    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []

    def showinfo(self, title, message, **kw):
        self.calls.append(("info", title, message))

    def showwarning(self, title, message, **kw):
        self.calls.append(("warning", title, message))

    def showerror(self, title, message, **kw):
        self.calls.append(("error", title, message))

    def askyesno(self, title, message, **kw):
        self.calls.append(("ask", title, message))
        return True

    def last(self):
        return self.calls[-1] if self.calls else None


def _pump(root: tk.Tk, seconds: float = 5.0, until=None) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return bool(until is not None and until())


class GuiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as exc:  # pragma: no cover
            raise unittest.SkipTest(f"没有可用的图形环境: {exc}")
        cls.root.withdraw()
        cls.box = _FakeBox()
        app_module.messagebox = cls.box
        cls.app = LithophaneApp(cls.root)
        cls.image = _helpers.make_test_image(240, 240, "mixed")

    @classmethod
    def tearDownClass(cls):
        try:
            cls.root.destroy()
        except tk.TclError:
            pass

    def setUp(self):
        self.box.calls.clear()
        self.app.reset_all()
        if self.app.advanced_visible:
            self.app.toggle_advanced()
        self.app._nums["px_per_mm"].set(1.0)
        self.app._on_change("px_per_mm")
        self.root.update()

    # ------------------------------------------------------------------ 顶部按钮
    def test_top_buttons_exist(self):
        texts = {b: self.app.__dict__[b].cget("text") for b in
                 ("btn_reset", "btn_best", "btn_advanced", "btn_load")}
        self.assertIn("还原所有设置", texts["btn_reset"])
        self.assertIn("一键匹配最佳设置", texts["btn_best"])
        self.assertIn("高级选项", texts["btn_advanced"])

    def test_advanced_button_is_red(self):
        bg = str(self.app.btn_advanced.cget("bg")).lower()
        self.assertIn(bg, ("#d32f2f", "red3", "red"))

    def test_no_duplicate_rows(self):
        """每个参数在界面上只能有一行(防止基础/高级两个循环重复创建)。"""
        from lithophane.params import PARAM_SPECS
        self.assertEqual(len(self.app._row_map), len(PARAM_SPECS))
        basic = sorted(s["key"] for s in PARAM_SPECS if not s.get("advanced"))
        packed = sorted(k for k, row in self.app._row_map.items()
                        if row.winfo_manager() == "pack")
        self.assertEqual(packed, basic, "初始状态下只应显示基础参数")

    def test_advanced_toggle_hides_and_shows(self):
        from lithophane.params import PARAM_SPECS
        self.assertFalse(self.app.advanced_visible)
        self.assertFalse(self.app._advanced_rows[1].winfo_ismapped())
        self.app.toggle_advanced()
        self.root.update()
        self.assertTrue(self.app.advanced_visible)
        self.assertTrue(self.app._advanced_rows[1].winfo_ismapped(),
                        "点击高级按钮后高级参数必须出现")
        self.assertIn("▴", self.app.btn_advanced.cget("text"))
        packed = sorted(k for k, row in self.app._row_map.items()
                        if row.winfo_manager() == "pack")
        self.assertEqual(packed, sorted(s["key"] for s in PARAM_SPECS),
                         "展开后所有参数都应可见")
        self.app.toggle_advanced()
        self.root.update()
        self.assertFalse(self.app._advanced_rows[1].winfo_ismapped())

    def test_reset_all(self):
        self.app._nums["min_thickness"].set(1.7)
        self.app._on_entry("min_thickness")
        self.app._choices["output_mode"].set("circular")
        self.app._on_change("output_mode")
        self.app.reset_all()
        self.root.update()
        p = self.app.current_params()
        self.assertEqual(p.as_dict(), default_params().as_dict())
        self.assertAlmostEqual(self.app._nums["min_thickness"].get(), 0.8, places=6)

    def test_auto_best_without_image(self):
        self.app.lum = None
        self.app.auto_best()
        self.assertIsNotNone(self.box.last())
        self.assertEqual(self.box.last()[0], "info")

    def test_auto_best_with_image(self):
        self.app.load_image(self.image)
        _pump(self.root, 5.0, lambda: self.app.lum is not None)
        self.app.auto_best()
        self.root.update()
        self.assertIsNotNone(self.box.last(), "一键匹配后应弹出说明")
        self.assertEqual(self.box.last()[1], "一键匹配最佳设置")
        self.assertIn("·", self.box.last()[2])
        # 图片是正方形 -> 应该选择圆形
        self.assertEqual(self.app.current_params().output_mode, "circular")
        self.assertEqual(self.app._combos["output_mode"].current(), 2)

    # ------------------------------------------------------------------ 预览
    def test_preview_renders_and_switches(self):
        self.app.load_image(self.image)
        ok = _pump(self.root, 30.0, lambda: self.app._last_preview_img is not None)
        self.assertTrue(ok, "预览线程没有返回结果")
        self.assertEqual(self.app._last_preview_img.size, (LithophaneApp.PREVIEW_SIZE,) * 2)

        first = self.app._last_preview_img.copy()
        self.app.set_preview_mode("backlight")
        ok = _pump(self.root, 30.0,
                   lambda: self.app._last_preview_img is not None
                   and self.app.preview_mode == "backlight"
                   and self.app._last_preview_img.tobytes() != first.tobytes())
        self.assertTrue(ok, "切换预览模式后画面应发生变化")
        self.app.set_preview_mode("solid")
        _pump(self.root, 30.0, lambda: self.app.preview_mode == "solid")

    def test_drag_rotates_and_wheel_zooms(self):
        """立体预览必须能用左键拖动旋转、滚轮缩放(和网页版一致)。"""
        self.app.load_image(self.image)
        _pump(self.root, 30.0, lambda: self.app._last_preview_img is not None)
        self.app.set_preview_mode("solid")
        _pump(self.root, 30.0, lambda: self.app.preview_mode == "solid")

        before = dict(self.app.view)
        self.app._on_view_down(type("E", (), {"x": 100, "y": 100})())
        self.app._on_view_drag(type("E", (), {"x": 160, "y": 130})())
        self.assertNotEqual(self.app.view["yaw"], before["yaw"], "左键拖动没有改变偏航角")
        self.assertNotEqual(self.app.view["pitch"], before["pitch"], "左键拖动没有改变俯仰角")
        self.app._on_view_up()
        _pump(self.root, 30.0, lambda: not self.app._preview_pending)

        zoom_before = self.app.view["zoom"]
        self.app._on_view_wheel(type("E", (), {"delta": 120})())
        self.assertGreater(self.app.view["zoom"], zoom_before, "滚轮没有放大")
        self.app._on_view_wheel(type("E", (), {"delta": -120})())

        # 平面/背光模式下拖动是平移
        self.app.set_preview_mode("backlight")
        _pump(self.root, 30.0, lambda: self.app.preview_mode == "backlight")
        self.app._on_view_down(type("E", (), {"x": 50, "y": 50})())
        self.app._on_view_drag(type("E", (), {"x": 80, "y": 70})())
        self.assertEqual(self.app.view["panX"], 30, "平面预览拖动没有平移")
        self.app._on_view_up()

        self.app.reset_view()
        self.assertEqual(self.app.view["yaw"], DEFAULT_VIEW["yaw"])
        self.assertEqual(self.app.view["zoom"], 1.0)

    def test_preview_changes_with_params(self):
        self.app.load_image(self.image)
        _pump(self.root, 30.0, lambda: self.app._last_preview_img is not None)
        before = self.app._last_preview_img.copy()
        self.app._choices["output_mode"].set("circular")
        self.app._on_change("output_mode")
        ok = _pump(self.root, 40.0,
                   lambda: self.app._last_preview_img is not None
                   and self.app._last_preview_img.tobytes() != before.tobytes())
        self.assertTrue(ok, "切换成型模式后预览应变化")

    def test_save_preview(self):
        self.app.load_image(self.image)
        _pump(self.root, 30.0, lambda: self.app._last_preview_img is not None)
        out = _helpers.artifact_path("gui_preview_saved.png")
        if os.path.exists(out):
            os.remove(out)
        original = app_module.filedialog.asksaveasfilename
        app_module.filedialog.asksaveasfilename = lambda **kw: out
        try:
            self.app.save_preview()
        finally:
            app_module.filedialog.asksaveasfilename = original
        self.assertTrue(os.path.exists(out))

    # ------------------------------------------------------------------ 生成 3MF
    def test_generate_3mf_worker(self):
        self.app.load_image(self.image)
        _pump(self.root, 10.0, lambda: self.app.lum is not None)
        out = _helpers.artifact_path("gui_export.3mf")
        if os.path.exists(out):
            os.remove(out)
        params = self.app.current_params().copy(px_per_mm=1.0)
        self.app._set_busy(True, "testing")
        self.app._export_worker(out, self.app.lum, params)
        ok = _pump(self.root, 60.0, lambda: self.app._last_result is not None)
        self.assertTrue(ok, "导出线程没有返回结果")
        self.assertTrue(os.path.exists(out))
        rep = threemf.validate_3mf(out)
        self.assertTrue(rep["ok"], rep["issues"])
        self.assertEqual(self.box.last()[0], "info")
        self.assertIn("生成完成", self.box.last()[1])
        self.assertFalse(self.app.busy)

    def test_generate_without_image_shows_hint(self):
        self.app.lum = None
        self.app.generate_3mf()
        self.assertEqual(self.box.last()[0], "info")

    # ------------------------------------------------------------------ 错误记录
    def test_tk_exception_is_logged_and_reported(self):
        """界面里任何异常都必须写进 debug/errors.jsonl, 不能静默崩溃。"""
        import tempfile
        from debug import errlog
        fd, tmp = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        os.remove(tmp)
        original = errlog.ERRORS_JSONL
        errlog.ERRORS_JSONL = tmp
        try:
            try:
                raise RuntimeError("界面模拟错误-217")
            except RuntimeError as exc:
                self.app._on_tk_exception(type(exc), exc, exc.__traceback__)
            records = errlog.read_errors()
            self.assertTrue(any("界面模拟错误-217" in r["message"] for r in records),
                            "异常没有写进错误日志")
            self.assertIn("界面异常", self.app.lbl_status.cget("text"))
            self.assertEqual(self.box.last()[0], "error")
        finally:
            errlog.ERRORS_JSONL = original
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_preview_worker_error_is_logged(self):
        """工作线程里的异常同样要落盘, 并让界面显示失败而不是卡住。"""
        import tempfile
        from debug import errlog
        fd, tmp = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        os.remove(tmp)
        original = errlog.ERRORS_JSONL
        errlog.ERRORS_JSONL = tmp
        try:
            while True:                       # 清掉上一个用例可能遗留的消息
                try:
                    self.app.queue.get_nowait()
                except Exception:
                    break
            self.app._preview_token = 5
            self.app._preview_worker(5, np.zeros((8, 8), dtype=np.float32),
                                     self.app.current_params(), "hologram",
                                     dict(DEFAULT_VIEW), False)
            # 之前的用例可能还有预览线程在跑, 所以要一直收到 preview_error 为止
            kinds = []
            deadline = time.time() + 5.0
            while time.time() < deadline and "preview_error" not in kinds:
                try:
                    kinds.append(self.app.queue.get_nowait()[0])
                except Exception:
                    time.sleep(0.02)
            self.assertIn("preview_error", kinds, f"预览线程没有报错: {kinds}")
            records = errlog.read_errors()
            self.assertTrue(records, "预览异常没有落盘")
        finally:
            errlog.ERRORS_JSONL = original
            if os.path.exists(tmp):
                os.remove(tmp)

    # ------------------------------------------------------------------ 选区(局部放大)
    def _half_black_half_white(self):
        """左黑右白: 选右边那一半 -> 整个浮雕都该是最薄(白=透光最多)。"""
        from PIL import Image, ImageDraw
        img = Image.new("L", (200, 100), 0)
        ImageDraw.Draw(img).rectangle([100, 0, 199, 99], fill=255)
        path = _helpers.artifact_path("gui_half.png")
        img.save(path)
        return path

    def test_crop_button_exists(self):
        self.assertIn("选区", self.app.btn_crop.cget("text"))

    def test_crop_editor_applies_region(self):
        """选区流程: 打开窗口 -> 框住右半边 -> 确定 -> 只做这一块, 长边不变。"""
        self.app.load_image(self._half_black_half_white())
        _pump(self.root, 10.0, lambda: self.app.lum is not None)
        before_long = max(self.app.current_params().width_mm,
                          self.app.current_params().height_mm)

        editor = self.app.open_crop_editor()
        self.assertIsNotNone(editor)
        self.root.update()
        dw, dh = editor.disp_w, editor.disp_h
        editor.set_rect_px([dw / 2.0, 0, dw, dh])          # 右半边
        crop = editor.current_crop()
        self.assertAlmostEqual(crop[0], 0.5, places=2)
        self.assertAlmostEqual(crop[2], 0.5, places=2)
        editor.confirm()
        self.root.update()

        self.assertFalse(editor.alive, "确定后选区窗口应关闭")
        self.assertAlmostEqual(self.app.crop[0], 0.5, places=2)
        # 选区是 100×100 -> 模型应为正方形, 长边(整体大小)不变
        p = self.app.current_params()
        self.assertAlmostEqual(p.width_mm, p.height_mm, places=1)
        self.assertAlmostEqual(max(p.width_mm, p.height_mm), before_long, places=1)
        self.assertIn("选区", self.app.btn_crop.cget("text"))

        # 只有右边那一半参与计算 -> 全是白色 -> 厚度全部取最薄值
        res = pipeline.prepare(self.app.lum, p, need_mesh=False, crop=self.app.crop)
        self.assertAlmostEqual(float(res.thickness.mean()), p.min_thickness, places=3)

    def test_crop_keeps_top_slider_working(self):
        """选区之后, 顶部滑条照旧按选区的比例等比缩放。"""
        self.app.load_image(self._half_black_half_white())
        _pump(self.root, 10.0, lambda: self.app.lum is not None)
        self.app.apply_crop((0.0, 0.0, 0.5, 1.0))          # 左半边: 200×100 的图 -> 100×100
        self.root.update()
        self.app._on_size_scale("180")
        self.root.update()
        p = self.app.current_params()
        self.assertAlmostEqual(max(p.width_mm, p.height_mm), 180.0, places=1)
        self.assertAlmostEqual(p.width_mm, p.height_mm, places=1)
        self.assertAlmostEqual(float(self.app._nums["width_mm"].get()), 180.0, places=1)

    def test_crop_ratio_lock_and_full_button(self):
        """比例按钮会锁形状; 「整张图（自动铺满）」把选区还原。"""
        self.app.load_image(self._half_black_half_white())
        _pump(self.root, 10.0, lambda: self.app.lum is not None)
        editor = self.app.open_crop_editor()
        self.root.update()
        editor.apply_ratio(1.0)
        editor.set_rect_px([0, 0, editor.disp_w * 0.6, editor.disp_h * 0.2])
        r = editor.rect
        self.assertAlmostEqual(r[2] - r[0], r[3] - r[1], delta=2.0, msg="比例锁定没生效")
        editor.reset_full()
        self.assertAlmostEqual(editor.rect[2] - editor.rect[0], editor.disp_w, places=3)
        editor.confirm()
        self.root.update()
        self.assertTrue(crop_is_full(self.app.crop), self.app.crop)

    def test_crop_export_uses_region(self):
        """导出的 3MF 必须只包含选中的那一块(尺寸 = 选区比例)。"""
        self.app.load_image(self._half_black_half_white())
        _pump(self.root, 10.0, lambda: self.app.lum is not None)
        self.app.apply_crop((0.0, 0.0, 0.5, 1.0))
        self.root.update()
        out = _helpers.artifact_path("gui_crop_export.3mf")
        if os.path.exists(out):
            os.remove(out)
        params = self.app.current_params().copy(px_per_mm=1.0, width_mm=80, height_mm=80)
        self.app._export_worker(out, self.app.lum, params, self.app.crop)
        ok = _pump(self.root, 60.0, lambda: self.app._last_result is not None)
        self.assertTrue(ok, "导出线程没有返回结果")
        val = threemf.validate_3mf(out)
        self.assertTrue(val["ok"], val["issues"])
        self.assertAlmostEqual(val["info"]["size"][0], 80.0, delta=0.6)
        self.assertAlmostEqual(val["info"]["size"][1], 80.0, delta=0.6)

    def test_reset_all_clears_crop(self):
        self.app.load_image(self._half_black_half_white())
        _pump(self.root, 10.0, lambda: self.app.lum is not None)
        self.app.apply_crop((0.0, 0.0, 0.5, 0.5))
        self.root.update()
        self.assertFalse(crop_is_full(self.app.crop))
        self.app.reset_all()
        self.root.update()
        self.assertTrue(crop_is_full(self.app.crop))

    # ------------------------------------------------------------------ 尺寸
    def test_image_import_auto_matches_size(self):
        """导入图片必须自动匹配尺寸: 比例=原图比例, 不裁切也不留白。"""
        wide = _helpers.make_test_image(400, 200, "flat")
        self.app.load_image(wide)
        _pump(self.root, 10.0, lambda: self.app.lum is not None)
        p = self.app.current_params()
        self.assertAlmostEqual(p.width_mm / p.height_mm, 2.0, places=1)
        self.assertAlmostEqual(max(p.width_mm, p.height_mm), 100.0, places=1)
        self.assertEqual(p.fit_mode, "contain")
        self.assertEqual(self.app.base_size, (100.0, 50.0))
        self.assertIn("自动匹配", self.app.lbl_status.cget("text"))
        # 自动匹配后不该再有"比例不一致"的警告
        res = pipeline.prepare(self.app.lum, p, need_mesh=False)
        self.assertFalse(any("比例" in w for w in res.warnings), res.warnings)

    def test_top_slider_scales_both_sizes(self):
        """最顶部滑条必须按原图比例等比缩放, 并连动下面的宽/高。"""
        wide = _helpers.make_test_image(400, 200, "flat")
        self.app.load_image(wide)
        self.root.update()
        self.app._on_size_scale("160")          # 模拟拖动滑条(长边 160mm)
        self.root.update()
        p = self.app.current_params()
        self.assertAlmostEqual(max(p.width_mm, p.height_mm), 160.0, places=1)
        self.assertAlmostEqual(p.width_mm / p.height_mm, 2.0, places=2)
        # 下面的宽/高输入框也要跟着变
        self.assertAlmostEqual(float(self.app._nums["width_mm"].get()), 160.0, places=1)
        self.assertAlmostEqual(float(self.app._nums["height_mm"].get()), 80.0, places=1)
        # 反向联动: 手动改宽度 -> 滑条位置跟着走
        self.app._svars["width_mm"].set("240")
        self.app._on_entry("width_mm")
        self.root.update()
        self.assertAlmostEqual(float(self.app._size_var.get()), 240.0, places=1)
        self.assertIn("240", self.app.lbl_size_value.cget("text"))

    def test_slider_never_exceeds_spec(self):
        self.app._on_size_scale("99999")
        self.root.update()
        hi = SPEC_BY_KEY["width_mm"]["max"]
        p = self.app.current_params()
        self.assertLessEqual(max(p.width_mm, p.height_mm), hi + 1e-6)

    # ------------------------------------------------------------------ 布局
    def test_layout_geometry(self):
        """界面必须真的被排版出来: 尺寸滑条在最顶, 顶部按钮其次, 参数在左, 预览在右, 生成在底部。

        注意: 这里刻意不使用屏幕截图(那会拍到用户桌面上其它窗口), 改为校验控件几何位置。
        """
        self.root.deiconify()
        self.root.geometry("1240x920+40+40")
        self.app.load_image(self.image)
        self.root.update()
        _pump(self.root, 30.0, lambda: self.app._last_preview_img is not None)
        self.root.update()

        root_x, root_y = self.root.winfo_rootx(), self.root.winfo_rooty()
        # 最顶部: 整体尺寸滑条
        self.assertLessEqual(self.app._size_bar.winfo_rooty() - root_y, 4,
                             "整体尺寸滑条必须位于界面最顶部")
        self.assertGreater(self.app._size_scale.winfo_width(), 150)
        # 顶部工具条(在滑条下面)
        for btn in (self.app.btn_load, self.app.btn_reset, self.app.btn_best,
                    self.app.btn_advanced):
            self.assertGreater(btn.winfo_width(), 70, "按钮宽度异常")
            self.assertGreater(btn.winfo_height(), 20, "按钮高度异常")
            self.assertGreater(btn.winfo_rooty(), self.app._size_bar.winfo_rooty(),
                               "顶部按钮必须在尺寸滑条下方")
            self.assertLess(btn.winfo_rooty() - root_y, 150, "按钮必须在顶部工具条内")
        # 顺序: 载入 -> 还原 -> 一键匹配 -> 高级
        order = [self.app.btn_load.winfo_rootx(), self.app.btn_reset.winfo_rootx(),
                 self.app.btn_best.winfo_rootx(), self.app.btn_advanced.winfo_rootx()]
        self.assertEqual(order, sorted(order), "顶部按钮顺序不对")
        # 参数面板在左, 预览在右
        self.assertLess(self.app._param_canvas.winfo_rootx(), root_x + 460)
        self.assertGreater(self.app.preview_label.winfo_rootx(), root_x + 400)
        self.assertGreater(self.app.preview_label.winfo_width(), 400)
        # 生成按钮在底部
        self.assertGreater(self.app.btn_generate.winfo_rooty(), root_y + 700)
        self.assertGreater(self.app.btn_generate.winfo_width(), 100)
        # 高级参数展开后, 面板内容会变高
        before = self.app._param_inner.winfo_reqheight()
        self.app.toggle_advanced()
        self.root.update()
        after = self.app._param_inner.winfo_reqheight()
        self.assertGreater(after, before, "展开高级参数后参数区应变长")
        self.app.toggle_advanced()
        self.root.withdraw()


if __name__ == "__main__":
    unittest.main()
