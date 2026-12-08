"""英文版单文件网页的构建检查(English single-file build checks).

验证 `web/lithophane_studio_en.html` 是由 `tools/build_web_i18n.py` +
`web/i18n_en.json` 从中文源 `web/lithophane_studio.html` 确定性生成的, 且里
面没有任何中文残留、结构与非英文版一致。

用法 / Usage:
    python web/tests/test_i18n_build.py     # 直接跑(不依赖 pytest), 失败返回 1
    pytest web/tests/test_i18n_build.py     # 也兼容 pytest
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "web", "lithophane_studio.html")
EN = os.path.join(ROOT, "web", "lithophane_studio_en.html")
TABLE = os.path.join(ROOT, "web", "i18n_en.json")
BUILD = os.path.join(ROOT, "tools", "build_web_i18n.py")


def _load_build():
    spec = importlib.util.spec_from_file_location("build_web_i18n", BUILD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read(path: str) -> str:
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _run_build(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-X", "utf8", BUILD, *args],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def _contexts(text: str, matches, width: int = 34) -> str:
    rows = []
    for m in list(matches)[:8]:
        line = text.count("\n", 0, m.start()) + 1
        lo, hi = max(0, m.start() - width), min(len(text), m.end() + width)
        snippet = text[lo:hi].replace("\n", " ")
        rows.append("    line %d: ...%s..." % (line, snippet))
    return "\n".join(rows)


# --------------------------------------------------------------------------- #
#  Build reproducibility
# --------------------------------------------------------------------------- #
def test_source_is_chinese_and_english_build_exists():
    assert os.path.exists(SRC), "missing Chinese source: %s" % SRC
    assert os.path.exists(TABLE), "missing translation table: %s" % TABLE
    assert os.path.exists(BUILD), "missing build script: %s" % BUILD
    assert os.path.exists(EN), "missing generated file: %s (run tools/build_web_i18n.py)" % EN
    src, en = _read(SRC), _read(EN)
    build = _load_build()
    assert len(build.CJK.findall(src)) > 50, "source does not look like the Chinese build"
    assert src != en
    assert abs(len(en) - len(src)) / len(src) < 0.15, "English file is suspiciously different in size"


def test_check_mode_reports_up_to_date():
    proc = _run_build("--check")
    assert proc.returncode == 0, (
        "--check failed (exit %d)\nstdout: %s\nstderr: %s"
        % (proc.returncode, proc.stdout.strip(), proc.stderr.strip())
    )
    assert "up to date" in proc.stdout, "--check did not confirm the file: %r" % proc.stdout


def test_generated_file_is_reproducible_and_idempotent():
    first = _read(EN)
    assert _run_build().returncode == 0, "build failed"
    second = _read(EN)
    assert _sha(first) == _sha(second), (
        "build is not idempotent: %s -> %s" % (_sha(first), _sha(second))
    )
    assert _run_build("--check").returncode == 0, "--check failed after rebuilding"


def test_render_equals_committed_file():
    build = _load_build()
    rendered = build.render(_read(SRC), build.load_table())
    assert rendered == _read(EN), (
        "web/lithophane_studio_en.html is stale relative to the table; "
        "run: python tools/build_web_i18n.py"
    )


def test_generated_file_starts_with_generated_header():
    build = _load_build()
    text = _read(EN)
    assert not text.startswith("\ufeff"), "generated file must not start with a BOM"
    first, _, _ = text.partition("\n")
    assert first == build.HEADER, "unexpected first line: %r" % first


# --------------------------------------------------------------------------- #
#  Translation coverage
# --------------------------------------------------------------------------- #
def test_translation_table_covers_every_unit_exactly_once():
    build = _load_build()
    table = build.load_table()
    units = build.scan(_read(SRC))
    used, missing = set(), []
    for unit in units:
        for key in (unit.kind + ":" + unit.key, unit.key):
            if key in table:
                used.add(key)
                break
        else:
            missing.append("line %d (%s): %r" % (unit.line, unit.kind, unit.key))
    assert not missing, "units without a translation:\n  " + "\n  ".join(missing[:20])
    unused = sorted(set(table) - used)
    assert not unused, "translation table has stale keys:\n  " + "\n  ".join(unused[:20])


def test_translation_values_are_english():
    build = _load_build()
    bad = []
    for key, value in build.load_table().items():
        if not value.strip():
            bad.append("empty translation for %r" % key)
            continue
        m = build.CN_TEXT.search(value)
        if m:
            bad.append("CJK %r in translation of %r -> %r" % (m.group(0), key, value))
    assert not bad, "\n  ".join([""] + bad[:20])


def test_english_file_has_no_chinese_at_all():
    build = _load_build()
    text = _read(EN)
    matches = list(build.CN_TEXT.finditer(text))
    ideographs = [m for m in matches if "\u4e00" <= m.group(0) <= "\u9fff"]
    assert not ideographs, (
        "CJK ideographs left in the English build:\n" + _contexts(text, ideographs)
    )
    assert not matches, (
        "CJK / full-width punctuation left in the English build:\n" + _contexts(text, matches)
    )


# --------------------------------------------------------------------------- #
#  Structure / product vocabulary
# --------------------------------------------------------------------------- #
def test_structure_matches_chinese_source():
    src, en = _read(SRC), _read(EN)
    assert src.count("<script") == en.count("<script") == 1, "both builds must have exactly one <script>"
    for token in ('</script>', '<style', '</style>', 'id="', 'class="', 'function ',
                  'PARAM_SPECS', 'const ', '=>'):
        assert src.count(token) == en.count(token), (
            "structure diverged on %r: %d vs %d" % (token, src.count(token), en.count(token))
        )
    keys_src = re.findall(r"key:\s*'([A-Za-z0-9_]+)'", src)
    keys_en = re.findall(r"key:\s*'([A-Za-z0-9_]+)'", en)
    assert keys_src and keys_src == keys_en, "PARAM_SPECS keys differ between builds"
    assert build_params_count(src) == build_params_count(en)


def build_params_count(text: str) -> int:
    return text.count("label:")


def test_page_language_is_english():
    src, en = _read(SRC), _read(EN)
    assert '<html lang="zh-CN">' in src
    assert '<html lang="en">' in en
    assert "zh-CN" not in en, "Chinese language tag leaked into the English build"


def test_product_vocabulary_is_present():
    en = _read(EN)
    required = [
        "Load image",
        "Region (zoom in)",
        "Reset all",
        "Best settings",
        "Advanced",
        "Generate & download 3MF",
        "Output mode",
        "Width \u00b7 disc diameter",
        "Height",
        "Detail density",
        "Min thickness",
        "Max thickness",
        "Invert (negative)",
        "Fit",
        "Basic parameters",
        "Advanced parameters",
        "Preview:",
    ]
    missing = [phrase for phrase in required if phrase not in en]
    assert not missing, "missing English UI text: %r" % missing


def test_no_chinese_ui_strings_leak_from_source():
    en = _read(EN)
    for phrase in ("载入图片", "高级选项", "输出模式", "最薄处厚度", "一键匹配最佳设置",
                   "还原所有设置", "选区", "生成并下载"):
        assert phrase not in en, "Chinese UI string leaked: %r" % phrase


def test_dynamic_prompts_are_english():
    en = _read(EN)
    assert 'alert(\'Best settings' in en, "best-settings alert is not translated"
    assert "Click" in en and "Load image" in en, "click-to-load hint is missing"
    assert "\\u" not in en.split("<script>", 1)[-1][:2000], "unexpected \\u escapes at script start"
    for phrase in ("loaded", "matched", "zoom in"):
        assert phrase in en, "dynamic status text lacks %r" % phrase


# --------------------------------------------------------------------------- #
#  Runner (works without pytest)
# --------------------------------------------------------------------------- #
TESTS = [
    test_source_is_chinese_and_english_build_exists,
    test_check_mode_reports_up_to_date,
    test_generated_file_is_reproducible_and_idempotent,
    test_render_equals_committed_file,
    test_generated_file_starts_with_generated_header,
    test_translation_table_covers_every_unit_exactly_once,
    test_translation_values_are_english,
    test_english_file_has_no_chinese_at_all,
    test_structure_matches_chinese_source,
    test_page_language_is_english,
    test_product_vocabulary_is_present,
    test_no_chinese_ui_strings_leak_from_source,
    test_dynamic_prompts_are_english,
]


def main() -> int:
    print("English web build checks (web/lithophane_studio_en.html)")
    print("=" * 72)
    failures = []
    for test in TESTS:
        try:
            test()
        except AssertionError as exc:
            failures.append((test.__name__, exc))
            print("[FAIL] %s" % test.__name__)
        except Exception as exc:  # noqa: BLE001 - report, keep running the rest
            failures.append((test.__name__, exc))
            print("[ERROR] %s: %s: %s" % (test.__name__, type(exc).__name__, exc))
        else:
            print("[PASS] %s" % test.__name__)
    print("-" * 72)
    if failures:
        for name, exc in failures:
            print("\n%s:\n  %s" % (name, exc))
        print("\n%d/%d 项失败 ❌" % (len(failures), len(TESTS)))
        return 1
    print("全部通过 ✅  (%d checks)" % len(TESTS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
