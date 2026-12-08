"""中英双语(i18n)测试: 翻译表完整性、语言切换、英文界面没有中文残留。"""

from __future__ import annotations

import ast
import os
import re
import unittest

import tkinter as tk

from lithophane import i18n
from lithophane.i18n import T, current_language, missing_keys, set_language

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 所有可能产生界面/命令行文案的源文件(和 tools/i18n_scan.py 保持一致)
SOURCE_FILES = (
    "lithophane/app.py",
    "lithophane/params.py",
    "lithophane/crop_editor.py",
    "lithophane/pipeline.py",
    "lithophane/image_ops.py",
    "lithophane/threemf.py",
    "lithophane/geometry.py",
    "lithophane_studio.py",
)

CJK = re.compile(r"[\u4e00-\u9fff]")

#: 英文界面里允许出现的中文: 无。个别"逻辑字符串"不显示, 也不经过 T()。
_ALLOWED_EN_CJK: set[str] = set()


def collect_translated_keys() -> dict[str, str]:
    """静态扫描源码, 收集所有 ``T("常量")`` 的原文 -> 首次出现的文件。"""
    keys: dict[str, str] = {}
    for rel in SOURCE_FILES:
        path = os.path.join(ROOT, rel)
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        tree = ast.parse(source, filename=rel)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "T" and node.args):
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    keys.setdefault(arg.value, rel)
    return keys


class I18nCoreTest(unittest.TestCase):
    def setUp(self):
        set_language("zh")

    def tearDown(self):
        set_language("zh")

    def test_every_translated_key_has_english(self):
        keys = collect_translated_keys()
        self.assertGreater(len(keys), 200, "静态扫描到的 T() 键太少, 扫描逻辑可能坏了")
        missing = missing_keys(keys.keys())
        self.assertEqual(missing, set(), f"以下文案缺少英文翻译: {sorted(missing)}")

    def test_translation_table_has_no_orphan_keys(self):
        import json
        path = os.path.join(ROOT, "lithophane", "i18n_en.json")
        with open(path, encoding="utf-8") as fh:
            table = json.load(fh)
        keys = collect_translated_keys()
        orphan = set(table) - set(keys)
        self.assertEqual(orphan, set(), f"翻译表里有多余的键: {sorted(orphan)}")

    def test_placeholders_preserved(self):
        """英文模板的占位符必须和中文原文一一对应, 否则 .format() 会炸。"""
        import json
        pattern = re.compile(r"\{(\d+)(?::[^{}]*)?\}")
        path = os.path.join(ROOT, "lithophane", "i18n_en.json")
        with open(path, encoding="utf-8") as fh:
            table = json.load(fh)
        for zh, en in table.items():
            self.assertEqual(sorted(pattern.findall(zh)), sorted(pattern.findall(en)),
                             f"占位符不一致: {zh!r} -> {en!r}")

    def test_english_samples(self):
        set_language("en")
        self.assertEqual(current_language(), "en")
        self.assertEqual(T("平面"), "Flat")
        self.assertEqual(T("曲面"), "Curved")
        self.assertEqual(T("就绪"), "Ready")
        self.assertEqual(T("透光浮雕"), "Lithophane")
        self.assertEqual(T("整张图"), "Full image")
        self.assertEqual(T("3MF 模型"), "3MF model")
        self.assertEqual(T("生成完成"), "Export complete")
        self.assertEqual(T("已载入 {0}").format("a.png"), "已载入 a.png")  # 未知键退回原文
        self.assertEqual(T(""), "")

    def test_zh_is_identity(self):
        samples = ["平面", "就绪", "透光浮雕", "一键匹配最佳设置", "选区（局部放大）"]
        set_language("zh")
        for text in samples:
            self.assertEqual(T(text), text)

    def test_language_resolution_priority(self):
        self.assertEqual(i18n.normalize_language("EN"), "en")
        self.assertIsNone(i18n.normalize_language("fr"))
        self.assertEqual(i18n.resolve_language("en"), "en")
        old = os.environ.get("LITHO_LANG")
        try:
            os.environ["LITHO_LANG"] = "en"
            setattr(i18n, "_explicit_language", None)
            self.assertEqual(current_language(), "en")
            set_language("zh")
            self.assertEqual(current_language(), "zh")   # 显式设置优先于环境变量
            os.environ["LITHO_LANG"] = "zzz"
            setattr(i18n, "_explicit_language", None)
            self.assertEqual(current_language(), "zh")   # 环境变量非法 -> 默认 zh
        finally:
            if old is None:
                os.environ.pop("LITHO_LANG", None)
            else:
                os.environ["LITHO_LANG"] = old
            set_language("zh")


class _FakeBox:
    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []

    def showinfo(self, title, message, **kw):
        self.calls.append(("info", title, message))

    def showwarning(self, title, message, **kw):
        self.calls.append(("warning", title, message))

    def showerror(self, title, message, **kw):
        self.calls.append(("error", title, message))

    def askyesno(self, title, message, **kw):
        return True


def _visible_texts(widget) -> list[str]:
    """收集一个 widget 树里所有会显示出来的文本。"""
    texts: list[str] = []
    try:
        text = widget.cget("text")
    except tk.TclError:
        text = ""
    if text:
        texts.append(str(text))
    try:
        values = widget.cget("values")
    except tk.TclError:
        values = ()
    if values:
        texts.extend(str(v) for v in values)
    try:
        value = widget.get()
    except (tk.TclError, AttributeError, TypeError):
        value = ""
    if isinstance(value, str) and value:
        texts.append(value)
    for child in widget.winfo_children():
        texts.extend(_visible_texts(child))
    return texts


class EnglishGuiTest(unittest.TestCase):
    """英文模式下真实构造主界面, 断言没有中文残留(无显示环境自动 skip)。"""

    @classmethod
    def setUpClass(cls):
        # 故意在模块已被导入(中文常量已求值)之后再切 en, 覆盖双重翻译路径
        set_language("en")
        try:
            cls.root = tk.Tk()
        except tk.TclError as exc:  # pragma: no cover - 无显示环境
            set_language("zh")
            raise unittest.SkipTest(f"没有可用的图形环境: {exc}")
        cls.root.withdraw()
        from lithophane import app as app_module
        cls._app_module = app_module
        cls._orig_box = app_module.messagebox
        cls._box = _FakeBox()
        app_module.messagebox = cls._box
        cls.app = app_module.LithophaneApp(cls.root)
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.root.destroy()
        except tk.TclError:  # pragma: no cover
            pass
        cls._app_module.messagebox = cls._orig_box
        set_language("zh")

    def test_title_is_english(self):
        self.assertEqual(self.root.title(), "Lithophane Studio")

    def test_no_cjk_in_widgets(self):
        texts = [self.root.title()] + _visible_texts(self.app.root)
        leaks = [t for t in texts if CJK.search(t)]
        self.assertEqual(leaks, [], f"英文界面里还有中文: {leaks}")

    def test_english_toolbar_and_params(self):
        texts = _visible_texts(self.app.root)
        self.assertIn("📂  Load image", texts)
        self.assertIn("★  Best settings", texts)
        self.assertIn("🖨  Export 3MF", texts)
        self.assertIn("Overall size", texts)
        self.assertIn("Min thickness", texts)
        self.assertIn("Output mode", texts)
        self.assertIn("Flat", texts)
        self.assertIn("Crop to fill", texts)

    def test_switch_back_to_chinese(self):
        set_language("zh")
        self.assertEqual(T("平面"), "平面")
        # 语言只影响"新建"的默认文案; 已在 en 下构造的 app 不会被改写(符合"启动时选语言"的语义)
        from lithophane.params import default_params
        self.assertEqual(default_params().title, "透光浮雕")


if __name__ == "__main__":
    unittest.main()
