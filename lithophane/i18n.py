"""中英双语支持(界面 / 命令行文案)。

用法::

    from lithophane.i18n import T
    T("平面")                                  # 当前语言是 en 时 -> "Flat", zh 时原样返回
    T("已载入 {0}").format(name)                # 带占位符的模板

语言来源优先级:
    1. 显式 ``set_language("en")``;
    2. 环境变量 ``LITHO_LANG``(只认 ``zh`` / ``en``);
    3. 默认 ``zh``。

设计要点:
    * 中文模式 ``T()`` 是**恒等函数**, 所以不翻译任何东西时行为和原来完全一致;
    * 英文表放在同目录的 ``i18n_en.json``(UTF-8, ``{"中文原文": "English"}``),
      加载失败也不能让程序崩 —— 退回中文即可;
    * ``T()`` 会记录所有被请求过的原文, ``missing_keys()`` 用来在测试里断言"没有漏翻"。
"""

from __future__ import annotations

import json
import os

__all__ = [
    "T",
    "set_language",
    "current_language",
    "resolve_language",
    "normalize_language",
    "missing_keys",
    "used_keys",
    "load_translations",
    "SUPPORTED_LANGUAGES",
    "DEFAULT_LANGUAGE",
]

SUPPORTED_LANGUAGES = ("zh", "en")
DEFAULT_LANGUAGE = "zh"
ENV_VAR = "LITHO_LANG"
TRANSLATION_FILE = "i18n_en.json"

#: 显式设置的语言; None = 还没显式设置过(此时看环境变量/默认值)
_explicit_language: str | None = None
#: 英文表(中文原文 -> English); 加载失败就是空表
_translations: dict[str, str] = {}
_translations_loaded = False
#: 被 T() 请求过的原文, 供 missing_keys() 使用
_used_keys: set[str] = set()


def normalize_language(value) -> str | None:
    """把任意输入整理成 ``"zh"`` / ``"en"``; 不认识的返回 None。"""
    if not isinstance(value, str):
        return None
    lang = value.strip().lower()
    return lang if lang in SUPPORTED_LANGUAGES else None


def current_language() -> str:
    """当前生效的语言: 显式设置 > 环境变量 > 默认 zh。"""
    if _explicit_language is not None:
        return _explicit_language
    return normalize_language(os.environ.get(ENV_VAR)) or DEFAULT_LANGUAGE


def resolve_language(explicit=None) -> str:
    """不改变状态, 只按优先级算一下"如果现在启动会用哪种语言"。"""
    lang = normalize_language(explicit)
    if lang is not None:
        return lang
    return normalize_language(os.environ.get(ENV_VAR)) or DEFAULT_LANGUAGE


def set_language(language) -> str:
    """显式设置语言(只接受 ``zh`` / ``en``), 返回生效后的语言。"""
    global _explicit_language
    lang = normalize_language(language)
    if lang is None:
        raise ValueError(
            f"unsupported language: {language!r} (expected one of {SUPPORTED_LANGUAGES})")
    _explicit_language = lang
    return lang


def load_translations() -> dict[str, str]:
    """加载英文表(惰性、只加载一次; 失败时静默退回空表)。"""
    global _translations, _translations_loaded
    if _translations_loaded:
        return _translations
    _translations_loaded = True
    try:
        from importlib import resources

        data = resources.files(__package__).joinpath(TRANSLATION_FILE).read_text(
            encoding="utf-8")
        parsed = json.loads(data)
        if isinstance(parsed, dict):
            _translations = {str(k): str(v) for k, v in parsed.items()
                             if isinstance(k, str) and isinstance(v, str)}
    except Exception:  # noqa: BLE001 - 翻译表坏了也不能影响程序启动
        _translations = {}
    return _translations


def T(text):
    """把中文原文翻译成当前语言; 非字符串原样返回, 未知原文也原样返回。"""
    if not isinstance(text, str):
        return text
    _used_keys.add(text)
    if current_language() == "zh":
        return text
    return load_translations().get(text, text)


def used_keys() -> set[str]:
    """所有被 T() 请求过的原文(不含显式传入的 keys)。"""
    return set(_used_keys)


def missing_keys(keys=None) -> set[str]:
    """还没有英文翻译的原文集合; 空集合 = 没有漏翻。

    ``keys`` 不传时用运行时记录到的原文; 传一个可迭代对象时以它为准
    (测试可以静态扫描源码拿到全部 T(...) 的键, 不依赖具体执行到了哪个分支)。
    """
    translations = load_translations()
    target = set(_used_keys) if keys is None else {str(k) for k in keys}
    return {k for k in target if k not in translations}
