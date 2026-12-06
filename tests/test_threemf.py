"""3MF 写入与校验测试(含故意损坏文件的负向测试)。"""

from __future__ import annotations

import os
import unittest
import zipfile

import numpy as np

from lithophane import geometry, threemf
from lithophane.params import default_params
from tests import _helpers


def _small_mesh(mode: str = "flat"):
    p = default_params().copy(output_mode=mode, width_mm=30, height_mm=20, px_per_mm=1.0)
    plan = geometry.plan_grid(p)
    if mode == "circular":
        tex = np.random.default_rng(1).random((plan.texture_side, plan.texture_side))
    else:
        tex = np.random.default_rng(1).random((plan.rows, plan.cols))
    return geometry.build_mesh(plan, tex.astype(np.float32), p), p


class TestWrite(unittest.TestCase):
    def setUp(self):
        self.mesh, self.params = _small_mesh()
        self.path = _helpers.artifact_path("test_write.3mf")

    def test_write_and_validate(self):
        rep = threemf.write_3mf(self.path, self.mesh, title="测试浮雕", author="测试者",
                                precision=4, compress=True, level=6)
        self.assertTrue(os.path.exists(self.path))
        self.assertEqual(rep["tris"], self.mesh.n_tris)
        self.assertEqual(rep["verts"], self.mesh.n_verts)
        self.assertGreater(rep["bytes"], 0)

        val = threemf.validate_3mf(self.path)
        self.assertTrue(val["ok"], val["issues"])
        self.assertEqual(val["info"]["tris"], self.mesh.n_tris)
        self.assertEqual(val["info"]["verts"], self.mesh.n_verts)
        self.assertEqual(val["info"]["unit"], "millimeter")

    def test_zip_structure(self):
        threemf.write_3mf(self.path, self.mesh)
        with zipfile.ZipFile(self.path) as zf:
            names = zf.namelist()
            self.assertEqual(names[0], "[Content_Types].xml")
            self.assertIn("3D/3dmodel.model", names)
            self.assertIn("_rels/.rels", names)
            self.assertIsNone(zf.testzip(), "ZIP CRC 校验应通过")
            self.assertIn("3dmanufacturing", zf.read("_rels/.rels").decode())

    def test_uncompressed_bigger(self):
        p1 = _helpers.artifact_path("cmp_on.3mf")
        p2 = _helpers.artifact_path("cmp_off.3mf")
        r1 = threemf.write_3mf(p1, self.mesh, compress=True, level=9)
        r2 = threemf.write_3mf(p2, self.mesh, compress=False)
        self.assertLess(r1["bytes"], r2["bytes"])

    def test_precision_applied(self):
        import re
        threemf.write_3mf(self.path, self.mesh, precision=2)
        with zipfile.ZipFile(self.path) as zf:
            text = zf.read("3D/3dmodel.model").decode()
        match = re.search(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', text)
        self.assertIsNotNone(match)
        for value in match.groups():
            decimals = value.split(".")[-1] if "." in value else ""
            self.assertLessEqual(len(decimals), 2, f"{value} 小数位过多")

    def test_control_chars_in_title_are_stripped(self):
        """标题里混进控制字符(比如从命令行传入)不能让 3MF 变成非法 XML。"""
        path = _helpers.artifact_path("control_chars.3mf")
        bad_title = "标题\x00\x01\x08带\x0b控制\x1f字符"
        threemf.write_3mf(path, self.mesh, title=bad_title, author="a\x02b")
        rep = threemf.validate_3mf(path, deep=False)
        self.assertTrue(rep["ok"], rep["issues"])
        with zipfile.ZipFile(path) as zf:
            text = zf.read("3D/3dmodel.model").decode()
        self.assertIn("标题", text)
        for ch in ("\x00", "\x01", "\x08", "\x0b", "\x1f", "\x02"):
            self.assertNotIn(ch, text)

    def test_xml_safe(self):
        self.assertEqual(threemf.xml_safe("a\x00b\tc\nd"), "ab\tc\nd")
        self.assertEqual(threemf.xml_safe("正常中文"), "正常中文")

    def test_special_chars_escaped(self):
        path = _helpers.artifact_path("escape.3mf")
        threemf.write_3mf(path, self.mesh, title="A&B <浮雕> \"引号\"", author="x>y")
        rep = threemf.validate_3mf(path, deep=False)
        self.assertTrue(rep["ok"], rep["issues"])
        with zipfile.ZipFile(path) as zf:
            text = zf.read("3D/3dmodel.model").decode()
        self.assertIn("A&amp;B", text)

    def test_circular_and_curved_roundtrip(self):
        for mode in ("curved", "circular"):
            mesh, _ = _small_mesh(mode)
            path = _helpers.artifact_path(f"rt_{mode}.3mf")
            threemf.write_3mf(path, mesh)
            val = threemf.validate_3mf(path)
            self.assertTrue(val["ok"], f"{mode}: {val['issues']}")
            self.assertGreater(val["info"]["volume_mm3"], 0)

    def test_no_negative_precision(self):
        threemf.write_3mf(self.path, self.mesh, precision=99)   # 会被夹到 6
        self.assertTrue(threemf.validate_3mf(self.path, deep=False)["ok"])


class TestValidateFailures(unittest.TestCase):
    """校验器必须能识别各种坏文件(否则自检没有意义)。"""

    def setUp(self):
        self.mesh, _ = _small_mesh()
        self.good = _helpers.artifact_path("good.3mf")
        threemf.write_3mf(self.good, self.mesh)

    def _rebuild(self, out_path: str, repl: dict[str, bytes] | None = None,
                 drop: tuple[str, ...] = ()) -> str:
        with zipfile.ZipFile(self.good) as zf:
            parts = {n: zf.read(n) for n in zf.namelist()}
        for key, value in (repl or {}).items():
            parts[key] = value
        for key in drop:
            parts.pop(key, None)
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in parts.items():
                zf.writestr(name, data)
        return out_path

    def test_missing_file(self):
        rep = threemf.validate_3mf(_helpers.artifact_path("not_here.3mf"))
        self.assertFalse(rep["ok"])

    def test_not_a_zip(self):
        path = _helpers.artifact_path("broken.3mf")
        with open(path, "wb") as fh:
            fh.write(b"this is not a zip")
        self.assertFalse(threemf.validate_3mf(path)["ok"])

    def test_missing_model_part(self):
        path = self._rebuild(_helpers.artifact_path("no_model.3mf"), drop=("3D/3dmodel.model",))
        rep = threemf.validate_3mf(path)
        self.assertFalse(rep["ok"])
        self.assertTrue(any("3dmodel.model" in i for i in rep["issues"]))

    def test_missing_rels(self):
        path = self._rebuild(_helpers.artifact_path("no_rels.3mf"), drop=("_rels/.rels",))
        self.assertFalse(threemf.validate_3mf(path)["ok"])

    def test_bad_xml(self):
        path = self._rebuild(_helpers.artifact_path("bad_xml.3mf"),
                             repl={"3D/3dmodel.model": b"<model><unclosed>"})
        self.assertFalse(threemf.validate_3mf(path)["ok"])

    def test_bad_index(self):
        with zipfile.ZipFile(self.good) as zf:
            text = zf.read("3D/3dmodel.model").decode()
        text = text.replace('v1="0"', 'v1="99999999"', 1)
        path = self._rebuild(_helpers.artifact_path("bad_index.3mf"),
                             repl={"3D/3dmodel.model": text.encode()})
        rep = threemf.validate_3mf(path)
        self.assertFalse(rep["ok"])

    def test_non_manifold_detected(self):
        with zipfile.ZipFile(self.good) as zf:
            text = zf.read("3D/3dmodel.model").decode()
        start = text.find("<triangles>") + len("<triangles>")
        end = text.find("</triangles>")
        block = text[start:end]
        trimmed = block.split("<triangle", 3)
        new_block = "<triangle".join(trimmed[:3]) + "</triangles>"
        text2 = text[:start] + new_block + text[end + len("</triangles>"):]
        path = self._rebuild(_helpers.artifact_path("open_mesh.3mf"),
                             repl={"3D/3dmodel.model": text2.encode()})
        rep = threemf.validate_3mf(path)
        self.assertFalse(rep["ok"], "缺面的网格必须被判定为不封闭")

    def test_negative_z_detected(self):
        with zipfile.ZipFile(self.good) as zf:
            text = zf.read("3D/3dmodel.model").decode()
        path = self._rebuild(_helpers.artifact_path("negz.3mf"),
                             repl={"3D/3dmodel.model": text.replace('z="0.0000"',
                                                                    'z="-5.0000"').encode()})
        rep = threemf.validate_3mf(path)
        self.assertFalse(rep["ok"])


class TestModelXml(unittest.TestCase):
    def test_vertex_and_triangle_counts(self):
        mesh, _ = _small_mesh()
        xml = threemf.build_model_xml(mesh, title="t")
        self.assertEqual(xml.count("<vertex "), mesh.n_verts)
        self.assertEqual(xml.count("<triangle "), mesh.n_tris)
        self.assertIn('unit="millimeter"', xml)
        self.assertIn("<build>", xml)
        self.assertTrue(xml.startswith("<?xml"))

    def test_precision_zero_clamped(self):
        mesh, _ = _small_mesh()
        xml = threemf.build_model_xml(mesh, precision=0)
        self.assertIn("</model>", xml)


if __name__ == "__main__":
    unittest.main()
