"""错误存放区(errlog)测试: 保证任何异常都能被记录下来、可读回。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from debug import errlog


class TestErrlog(unittest.TestCase):
    def setUp(self):
        self._orig = errlog.ERRORS_JSONL
        fd, self.tmp = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        os.remove(self.tmp)
        errlog.ERRORS_JSONL = self.tmp

    def tearDown(self):
        errlog.ERRORS_JSONL = self._orig
        if os.path.exists(self.tmp):
            os.remove(self.tmp)

    def test_log_and_read(self):
        try:
            raise ValueError("测试用的异常")
        except ValueError as exc:
            rec = errlog.log_error("unit.test", exc, note="备注")
        self.assertEqual(rec["type"], "ValueError")
        self.assertIn("测试用的异常", rec["message"])
        self.assertEqual(rec["context"], "unit.test")
        self.assertTrue(rec["traceback"])

        records = errlog.read_errors()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["type"], "ValueError")

        with open(self.tmp, "r", encoding="utf-8") as fh:
            line = fh.readline()
        self.assertEqual(json.loads(line)["context"], "unit.test")

    def test_log_string(self):
        errlog.log_error("unit.manual", "手动记录的一条消息")
        recs = errlog.read_errors()
        self.assertEqual(recs[0]["type"], "Manual")
        self.assertIn("手动记录", recs[0]["message"])

    def test_read_missing_file(self):
        self.assertEqual(errlog.read_errors(), [])

    def test_broken_json_line_is_skipped(self):
        with open(self.tmp, "w", encoding="utf-8") as fh:
            fh.write("这不是 json\n")
            fh.write(json.dumps({"ts": "x", "context": "ok", "type": "T", "message": "m"}) + "\n")
        recs = errlog.read_errors()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["context"], "ok")

    def test_clear(self):
        errlog.log_error("a", "1")
        errlog.clear_errors()
        self.assertEqual(errlog.read_errors(), [])

    def test_order_is_newest_first(self):
        errlog.log_error("c1", "first")
        errlog.log_error("c2", "second")
        recs = errlog.read_errors()
        self.assertEqual(recs[0]["context"], "c2")
        self.assertEqual(recs[1]["context"], "c1")

    def test_error_log_md_exists(self):
        path = os.path.join(os.path.dirname(os.path.abspath(errlog.__file__)), "error_log.md")
        self.assertTrue(os.path.exists(path), "错误台账 error_log.md 必须存在")
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("E01", text)
        self.assertIn("根因", text)


if __name__ == "__main__":
    unittest.main()
