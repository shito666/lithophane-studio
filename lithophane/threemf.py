"""3MF (3D Manufacturing Format) 写入与严格校验。

3MF 本质是一个 OPC 包(ZIP), 最少需要三个部件::

    [Content_Types].xml
    _rels/.rels
    3D/3dmodel.model

本模块只依赖标准库(zipfile / xml), 生成的包可以被 Bambu Studio、OrcaSlicer、
PrusaSlicer、Cura(装 3MF 插件)、Windows 3D 查看器等直接打开。
"""

from __future__ import annotations

import datetime as _dt
import io
import os
import re
import zipfile
from xml.sax.saxutils import escape

import numpy as np

from . import __version__
from .geometry import Mesh
from .i18n import T

__all__ = ["build_model_xml", "write_3mf", "validate_3mf", "xml_safe",
           "CONTENT_TYPES", "RELS"]

MODEL_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
    "</Types>"
)
RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
    "</Relationships>"
)


# --------------------------------------------------------------------------------------
# 写入
# --------------------------------------------------------------------------------------
# XML 1.0 不允许的字符(控制字符、孤立代理对等)。标题里混进这些字符会让整个 3MF 打不开,
# 所以写盘前必须清掉。
_XML_BAD_CHARS = re.compile(
    "[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def xml_safe(text) -> str:
    """清洗成 XML 合法的文本(非法字符直接删除)。"""
    return _XML_BAD_CHARS.sub("", str(text))


def _vertex_block(v: np.ndarray, precision: int) -> str:
    buf = io.StringIO()
    n = v.shape[0]
    step = 20000
    for start in range(0, n, step):
        chunk = v[start:start + step]
        buf.write("\n".join(
            f'<vertex x="{a:.{precision}f}" y="{b:.{precision}f}" z="{c:.{precision}f}"/>'
            for a, b, c in chunk
        ))
        if start + step < n:
            buf.write("\n")
    return buf.getvalue()


def _triangle_block(t: np.ndarray) -> str:
    buf = io.StringIO()
    n = t.shape[0]
    step = 40000
    for start in range(0, n, step):
        chunk = t[start:start + step]
        buf.write("\n".join(
            f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in chunk
        ))
        if start + step < n:
            buf.write("\n")
    return buf.getvalue()


def build_model_xml(mesh: Mesh, *, title: str = T('透光浮雕'), author: str = "",
                    precision: int = 4, description: str = "",
                    object_id: int = 1) -> str:
    """生成 3D/3dmodel.model 内容。"""
    precision = int(min(6, max(2, precision)))
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    tris = np.asarray(mesh.triangles, dtype=np.int64)

    if not description:
        lo, hi = mesh.bounds()
        description = (f"Lithophane {mesh.meta.get('mode', 'flat')} "
                       f"{hi[0] - lo[0]:.1f}x{hi[1] - lo[1]:.1f}x{hi[2] - lo[2]:.1f} mm, "
                       f"{mesh.n_tris} triangles")

    metas = [
        ("Application", f"Lithophane Studio {__version__}"),
        ("Title", title or "Lithophane"),
        ("Designer", author or ""),
        ("Description", description),
        ("CreationDate", _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")),
        ("LicenseTerms", ""),
    ]
    meta_xml = "".join(
        f'<metadata name="{escape(name)}">{escape(xml_safe(value))}</metadata>'
        for name, value in metas if str(value) != ""
    )

    head = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{MODEL_NS}">'
        f"{meta_xml}<resources>"
        f'<object id="{object_id}" type="model"><mesh><vertices>'
    )
    tail = (
        "</vertices><triangles>" + _triangle_block(tris) +
        "</triangles></mesh></object></resources>"
        f'<build><item objectid="{object_id}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/></build>'
        "</model>"
    )
    return head + _vertex_block(verts, precision) + tail


def write_3mf(path: str, mesh: Mesh, *, title: str = T('透光浮雕'), author: str = "",
              precision: int = 4, compress: bool = True, level: int = 6,
              description: str = "") -> dict:
    """写出 3MF 文件, 返回报告 dict。"""
    xml = build_model_xml(mesh, title=title, author=author, precision=precision,
                          description=description)
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)

    mode = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    kwargs = {"compression": mode}
    if compress:
        kwargs["compresslevel"] = int(min(9, max(0, level)))

    with zipfile.ZipFile(path, "w", **kwargs) as zf:
        # OPC 要求 [Content_Types].xml 是包内第一个部件
        zf.writestr("[Content_Types].xml", CONTENT_TYPES.encode("utf-8"))
        zf.writestr("_rels/.rels", RELS.encode("utf-8"))
        zf.writestr("3D/3dmodel.model", xml.encode("utf-8"))

    return {
        "path": os.path.abspath(path),
        "bytes": os.path.getsize(path),
        "xml_bytes": len(xml.encode("utf-8")),
        "verts": mesh.n_verts,
        "tris": mesh.n_tris,
        "compressed": bool(compress),
    }


# --------------------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------------------
def _extract_vertices(text: str) -> np.ndarray:
    """从 3dmodel.model 文本里抽取全部 <vertex x= y= z=>。

    直接对文本做分词比用 ElementTree 逐个取属性快 10 倍以上(几十万顶点时差别很大);
    同时保留正则作为兼容其它软件产出的兜底路径。
    """
    import re
    start = text.find("<vertices>")
    end = text.find("</vertices>")
    if start < 0 or end < 0:
        return np.zeros((0, 3), dtype=np.float64)
    block = text[start + len("<vertices>"):end]
    if re.match(r'\s*<vertex\s+x="', block[:200]):
        cleaned = (block.replace("<vertex", " ").replace('x="', " ")
                   .replace('" y="', " ").replace('" z="', " ").replace('"/>', " "))
        try:
            arr = np.asarray(cleaned.split(), dtype=np.float64)
            if arr.size % 3 == 0:
                return arr.reshape(-1, 3)
        except ValueError:
            pass
    nums = re.findall(r'-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?', block)
    arr = np.asarray(nums, dtype=np.float64)
    if arr.size == 0 or arr.size % 3 != 0:
        return np.zeros((0, 3), dtype=np.float64)
    return arr.reshape(-1, 3)


def _extract_triangles(text: str) -> np.ndarray:
    import re
    start = text.find("<triangles>")
    end = text.find("</triangles>")
    if start < 0 or end < 0:
        return np.zeros((0, 3), dtype=np.int64)
    block = text[start + len("<triangles>"):end]
    if re.match(r'\s*<triangle\s+v1="', block[:200]):
        cleaned = (block.replace("<triangle", " ").replace('v1="', " ")
                   .replace('" v2="', " ").replace('" v3="', " ").replace('"/>', " "))
        try:
            arr = np.asarray(cleaned.split(), dtype=np.int64)
            if arr.size % 3 == 0:
                return arr.reshape(-1, 3)
        except ValueError:
            pass
    pairs = re.findall(r'v1="(\d+)"\s*v2="(\d+)"\s*v3="(\d+)"', block)
    if not pairs:
        return np.zeros((0, 3), dtype=np.int64)
    return np.asarray(pairs, dtype=np.int64).reshape(-1, 3)


def _parse_xml(data: bytes, part: str, issues: list[str]):
    """解析 XML。优先用 lxml(几十万节点时快 5~10 倍), 没有 lxml 就退回标准库。"""
    try:
        from lxml import etree as LET
        parser = LET.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
        try:
            return LET.fromstring(data, parser=parser)
        except LET.XMLSyntaxError as exc:
            issues.append(T('{0} XML 解析失败: {1}').format(part, exc))
            return None
    except ImportError:
        pass

    import xml.etree.ElementTree as ET

    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:  # pragma: no cover - 只有写坏了才会触发
        issues.append(T('{0} XML 解析失败: {1}').format(part, exc))
        return None


def validate_3mf(path: str, deep: bool = True) -> dict:
    """严格校验 3MF 包结构 + 网格几何。

    返回 {"ok": bool, "issues": [...], "info": {...}}
    """
    issues: list[str] = []
    info: dict = {}
    if not os.path.exists(path):
        return {"ok": False, "issues": [T('文件不存在: {0}').format(path)], "info": info}

    info["bytes"] = os.path.getsize(path)
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        return {"ok": False, "issues": [T('不是合法的 ZIP/3MF: {0}').format(exc)], "info": info}

    with zf:
        names = zf.namelist()
        info["parts"] = names
        # 1) 必备部件
        for required in ("[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"):
            if required not in names:
                issues.append(T('缺少必备部件 {0}').format(required))
        if names and names[0] != "[Content_Types].xml":
            issues.append(T('[Content_Types].xml 不是包内第一个部件(部分切片软件会拒绝)'))
        if issues:
            return {"ok": False, "issues": issues, "info": info}

        # 2) 内容类型与关系
        ct = _parse_xml(zf.read("[Content_Types].xml"), "[Content_Types].xml", issues)
        if ct is not None:
            exts = {e.get("Extension") for e in ct.findall(
                "{http://schemas.openxmlformats.org/package/2006/content-types}Default")}
            for ext in ("rels", "model"):
                if ext not in exts:
                    issues.append(T('[Content_Types].xml 缺少扩展名 {0} 的声明').format(ext))

        rels = _parse_xml(zf.read("_rels/.rels"), "_rels/.rels", issues)
        target = ""
        if rels is not None:
            for rel in rels:
                if (rel.get("Type") or "").endswith("3dmodel"):
                    target = (rel.get("Target") or "").lstrip("/")
        if target != "3D/3dmodel.model":
            issues.append(T('_rels/.rels 未正确指向 3D/3dmodel.model (实际 {0!r})').format(target))

        # 3) 模型
        raw = zf.read("3D/3dmodel.model")
        info["xml_bytes"] = len(raw)
        root = _parse_xml(raw, "3D/3dmodel.model", issues)
        if root is None:
            return {"ok": False, "issues": issues, "info": info}
        if root.tag != f"{{{MODEL_NS}}}model":
            issues.append(T('model 根节点命名空间不正确: {0}').format(root.tag))
        if root.get("unit") not in ("millimeter", "micron", "centimeter", "inch", "foot", "meter"):
            issues.append(T('unit 非法: {0!r}').format(root.get('unit')))
        info["unit"] = root.get("unit")

        resources = root.find(f"{{{MODEL_NS}}}resources")
        if resources is None:
            issues.append(T('缺少 <resources>'))
            return {"ok": False, "issues": issues, "info": info}
        objects = resources.findall(f"{{{MODEL_NS}}}object")
        if not objects:
            issues.append(T('没有 object'))
            return {"ok": False, "issues": issues, "info": info}

        obj = objects[0]
        info["object_id"] = obj.get("id")
        mesh_el = obj.find(f"{{{MODEL_NS}}}mesh")
        if mesh_el is None:
            issues.append(T('object 内缺少 <mesh>'))
            return {"ok": False, "issues": issues, "info": info}

        v_el = mesh_el.find(f"{{{MODEL_NS}}}vertices")
        t_el = mesh_el.find(f"{{{MODEL_NS}}}triangles")
        if v_el is None or t_el is None:
            issues.append(T('mesh 缺少 vertices/triangles'))
            return {"ok": False, "issues": issues, "info": info}

        # 直接对文件字节做快速数值抽取(几十万顶点时用 ElementTree 逐个取属性会慢 10 倍以上),
        # 同时用 len() 与 XML 里的元素个数互相印证, 保证没有解析漏项。
        text = raw.decode("utf-8")
        n_v_el, n_t_el = len(v_el), len(t_el)
        verts = _extract_vertices(text)
        tris = _extract_triangles(text)
        if verts.shape[0] != n_v_el or tris.shape[0] != n_t_el:
            issues.append(T('数值解析与 XML 元素个数不一致: vertices {0}/{1}, triangles {2}/{3}').format(verts.shape[0], n_v_el, tris.shape[0], n_t_el))
            return {"ok": False, "issues": issues, "info": info}
        info["verts"] = int(verts.shape[0])
        info["tris"] = int(tris.shape[0])
        if verts.size == 0 or tris.size == 0:
            issues.append(T('顶点或三角形为空'))
            return {"ok": False, "issues": issues, "info": info}
        if tris.min() < 0 or tris.max() >= verts.shape[0]:
            issues.append(T('三角形索引越界(1-based/0-based 搞反或数据损坏)'))
            return {"ok": False, "issues": issues, "info": info}

        build = root.find(f"{{{MODEL_NS}}}build")
        if build is None or not build.findall(f"{{{MODEL_NS}}}item"):
            issues.append(T('缺少 <build><item/></build>'))
        else:
            item = build.findall(f"{{{MODEL_NS}}}item")[0]
            if item.get("objectid") != obj.get("id"):
                issues.append(T('build/item 的 objectid 与 object 不匹配'))

        if deep:
            from .geometry import Mesh as _Mesh, mesh_issues
            m = _Mesh(verts, tris, {"mode": "3mf"})
            issues.extend(mesh_issues(m, tol=1e-9))
            lo, hi = m.bounds()
            info["size"] = [round(float(hi[i] - lo[i]), 3) for i in range(3)]
            info["volume_mm3"] = round(m.volume(), 3)

    return {"ok": not issues, "issues": issues, "info": info}


def quick_report(path: str) -> str:  # pragma: no cover - 人工查看
    rep = validate_3mf(path)
    lines = [f"{path}: {'OK' if rep['ok'] else 'FAIL'}"]
    for k, v in rep["info"].items():
        lines.append(f"  {k}: {v}")
    for issue in rep["issues"]:
        lines.append(f"  [!] {issue}")
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    import sys

    for p in sys.argv[1:]:
        print(quick_report(p))
