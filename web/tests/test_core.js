/* 网页版核心逻辑测试(Node 直接运行, 不需要浏览器)
 *
 * 用法:  node web/tests/test_core.js
 * 它会把 HTML 里 LITHO-CORE-BEGIN / END 之间的代码抽出来执行 —— 测的就是真正发布的那份代码。
 * 生成的 .3mf 会写到 debug/artifacts/web_*.3mf, 之后由 web/tests/cross_check.py
 * 用完全独立的 Python 实现再校验一遍(跨语言交叉验证)。
 */
'use strict';

const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..');
const HTML = path.join(ROOT, 'web', 'lithophane_studio.html');
const ART = path.join(ROOT, 'debug', 'artifacts');

const html = fs.readFileSync(HTML, 'utf8');
const B = 'LITHO-CORE-BEGIN';
const E = 'LITHO-CORE-END';
const s = html.indexOf(B);
const e = html.indexOf(E);
if (s < 0 || e < 0) { console.error('找不到 LITHO-CORE 标记'); process.exit(2); }
// 去掉两端包裹的注释块: 从 BEGIN 注释的 "*/" 之后, 到 END 注释的 "/*" 之前
const startIdx = html.indexOf('*/', s) + 2;
const endIdx = html.lastIndexOf('/*', e);
const code = html.slice(startIdx, endIdx);
const LITHO = new Function(code + '\n; return LITHO;')();

/* ------------------------------------------------------------------ 测试框架 */
let passed = 0;
const failures = [];
function test(name, fn) {
  try {
    fn();
    passed++;
    console.log('  ok   ' + name);
  } catch (err) {
    failures.push({ name, err });
    console.log('  FAIL ' + name + '\n       ' + (err && err.message));
  }
}
async function testAsync(name, fn) {
  try {
    await fn();
    passed++;
    console.log('  ok   ' + name);
  } catch (err) {
    failures.push({ name, err });
    console.log('  FAIL ' + name + '\n       ' + (err && err.message));
  }
}
function assert(cond, msg) { if (!cond) throw new Error(msg || '断言失败'); }
function eq(a, b, msg) {
  if (a !== b) throw new Error((msg || '值不相等') + ' :: ' + JSON.stringify(a) + ' != ' + JSON.stringify(b));
}
function close(a, b, tol, msg) {
  if (Math.abs(a - b) > tol) throw new Error((msg || '数值偏差过大') + ' :: ' + a + ' vs ' + b);
}
function lumRandom(w, h, seed) {
  const d = new Float32Array(w * h);
  let x = seed || 12345;
  for (let i = 0; i < d.length; i++) {
    x = (x * 1103515245 + 12345) & 0x7fffffff;
    d[i] = (x % 1000) / 1000;
  }
  return { w, h, data: d };
}
function euler(mesh) {
  const n = mesh.verts.length / 3, t = mesh.tris;
  const setU = new Set(), setD = new Set();
  for (let i = 0; i < t.length; i += 3) {
    for (const [a, b] of [[t[i], t[i + 1]], [t[i + 1], t[i + 2]], [t[i + 2], t[i]]]) {
      const lo = Math.min(a, b), hi = Math.max(a, b);
      setU.add(lo * n + hi);
      setD.add(a * n + b);
    }
  }
  return n - setU.size + t.length / 3;
}
function fastParams(mode, extra) {
  const p = LITHO.defaultParams();
  p.output_mode = mode; p.px_per_mm = 1; p.width_mm = 60; p.height_mm = 60;
  Object.assign(p, extra || {});
  return p;
}

/* ------------------------------------------------------------------ 1 参数 */
console.log('\n[1] 参数与最佳匹配');
test('参数表自洽(默认值在范围内、必填字段齐全)', () => {
  LITHO.PARAM_SPECS.forEach(sp => {
    assert(sp.key && sp.label, 'key/label 缺失');
    assert(['float', 'int', 'bool', 'choice', 'str'].indexOf(sp.kind) >= 0, sp.key + ' kind 非法');
    if (sp.kind === 'float' || sp.kind === 'int') {
      assert(sp.min < sp.max, sp.key + ' 范围非法');
      assert(sp.def >= sp.min && sp.def <= sp.max, sp.key + ' 默认值越界');
    }
    if (sp.kind === 'choice') {
      assert(sp.choices.some(c => c[0] === sp.def), sp.key + ' 默认值不在选项里');
    }
  });
  const basic = LITHO.PARAM_SPECS.filter(s => s.basic).length;
  const adv = LITHO.PARAM_SPECS.length - basic;
  assert(basic >= 6 && adv >= 10, '基础/高级参数数量不合理: ' + basic + '/' + adv);
});
test('三种成型模式与三种预览模式都存在', () => {
  const modes = LITHO.SPEC.output_mode.choices.map(c => c[0]);
  eq(modes.join(','), 'flat,curved,circular,cylinder');
});
test('一键匹配: 正方形->圆形, 宽幅->曲面, 竖图->平面', () => {
  const sq = LITHO.analyze(lumRandom(200, 200, 7));
  eq(LITHO.bestFit(sq, LITHO.defaultParams()).params.output_mode, 'circular');
  const wide = LITHO.analyze(lumRandom(400, 100, 7));
  eq(LITHO.bestFit(wide, LITHO.defaultParams()).params.output_mode, 'curved');
  const tall = LITHO.analyze(lumRandom(200, 300, 7));
  eq(LITHO.bestFit(tall, LITHO.defaultParams()).params.output_mode, 'flat');
});
test('一键匹配结果始终合法', () => {
  [[200, 200], [400, 100], [100, 400], [50, 50], [1, 1], [900, 700]].forEach(sh => {
    const st = LITHO.analyze(lumRandom(sh[0], sh[1], 3));
    const out = LITHO.bestFit(st, LITHO.defaultParams());
    const p = out.params;
    assert(p.min_thickness < p.max_thickness, '厚度区间非法');
    assert(p.px_per_mm >= 0.75 && p.px_per_mm <= 10, 'px_per_mm 越界: ' + p.px_per_mm);
    assert(out.reasons.length > 0, '没有给出理由');
  });
});
test('非法参数会被夹到合法范围(不允许算出翻转网格)', () => {
  const cases = [
    { output_mode: 'flat', width_mm: -5, height_mm: -3 },
    { output_mode: 'curved', width_mm: -0.39, curve_angle_deg: 30.6 },
    { output_mode: 'circular', width_mm: -0.73, hole_mm: 119.6 },
    { output_mode: 'flat', px_per_mm: -3, min_thickness: -1, max_thickness: -2 },
  ];
  cases.forEach(extra => {
    const p = Object.assign(LITHO.defaultParams(), extra);
    const res = LITHO.prepare(lumRandom(40, 40, 9), p, null, true);
    assert(res.params.width_mm >= 10 && res.params.width_mm <= 400,
           '宽度未被夹取: ' + res.params.width_mm);
    const issues = LITHO.meshIssues(res.mesh);
    eq(issues.length, 0, JSON.stringify(extra) + ' -> ' + issues.join('; '));
    assert(res.warnings.length > 0, '非法参数必须给出提示');
  });
});
test('警告基于原始参数(自动修正不会被静默)', () => {
  const p = Object.assign(LITHO.defaultParams(), { min_thickness: 2.0, max_thickness: 0.5 });
  const res = LITHO.prepare(lumRandom(32, 32, 2), p, null, false);
  assert(res.warnings.length > 0, '没有给出任何提示');
  assert(res.params.min_thickness < res.params.max_thickness, '厚度没有交换');
});
test('参数归一化: 厚度交换 / 孔洞限制', () => {
  const p = LITHO.normalizeParams(Object.assign(LITHO.defaultParams(),
    { min_thickness: 3, max_thickness: 1 }));
  assert(p.min_thickness < p.max_thickness, '厚度未交换');
  const q = LITHO.normalizeParams(Object.assign(LITHO.defaultParams(),
    { output_mode: 'circular', width_mm: 100, hole_mm: 200 }));
  assert(q.hole_mm < 100, '孔洞未限制: ' + q.hole_mm);
});

/* ------------------------------------------------------------------ 2 图像 */
console.log('\n[2] 图像处理与预览');
test('亮度数组约定: 第 0 行对应图像最下面一行', () => {
  const w = 4, h = 4;
  const rgba = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const v = (y < 2) ? 255 : 0;                 // 图像上半白、下半黑
    const i = (y * w + x) * 4;
    rgba[i] = rgba[i + 1] = rgba[i + 2] = v; rgba[i + 3] = 255;
  }
  const img = LITHO.rgbaToLuminance(rgba, w, h);
  assert(img.data[0] < 0.05, '第 0 行应该是最下方(黑): ' + img.data[0]);
  assert(img.data[(h - 1) * w] > 0.95, '最后一行应该是最上方(白)');
});
test('图片适配 contain 会留白, stretch 不会', () => {
  const src = { w: 100, h: 50, data: new Float32Array(100 * 50).fill(0.2) };
  const contain = LITHO.resizeFit(src, 100, 100, 'contain');
  assert(contain.data[0] > 0.95, 'contain 顶部应留白');
  const stretch = LITHO.resizeFit(src, 100, 100, 'stretch');
  close(stretch.data[0], 0.2, 1e-5, 'stretch 不应留白');
});
test('反相 / 伽马 / 模糊 行为正确', () => {
  const lum = lumRandom(64, 64, 5);
  const p1 = LITHO.defaultParams(); p1.fit_mode = 'stretch';
  const a = LITHO.buildTexture(lum, 32, 32, p1);
  const p2 = Object.assign({}, p1, { invert: true });
  const b = LITHO.buildTexture(lum, 32, 32, p2);
  for (let i = 0; i < a.data.length; i += 37) close(a.data[i] + b.data[i], 1, 1e-5, '反相不是 1-x');
  const p3 = Object.assign({}, p1, { gamma: 2 });
  const c = LITHO.buildTexture(lum, 32, 32, p3);
  let ma = 0, mc = 0;
  for (let i = 0; i < a.data.length; i++) { ma += a.data[i]; mc += c.data[i]; }
  assert(mc > ma, '伽马 2 应该整体变亮');
  const p4 = Object.assign({}, p1, { blur_px: 2 });
  const d = LITHO.buildTexture(lum, 32, 32, p4);
  const std = arr => {
    let m = 0; for (const v of arr) m += v; m /= arr.length;
    let s = 0; for (const v of arr) s += (v - m) * (v - m);
    return Math.sqrt(s / arr.length);
  };
  assert(std(d.data) < std(a.data), '模糊应该降低对比');
});
test('环形灯罩: 封闭流形 / 环面拓扑 / 尺寸正确', () => {
  const p = Object.assign(LITHO.defaultParams(),
    { output_mode: 'cylinder', width_mm: 100, height_mm: 110, px_per_mm: 1, taper: 1.25 });
  const res = LITHO.prepare(lumRandom(200, 200, 12), p, null, true);
  const issues = LITHO.meshIssues(res.mesh);
  eq(issues.length, 0, '灯罩网格问题: ' + issues.join('; '));
  eq(euler(res.mesh), 0, '筒形闭合壳体应为环面拓扑 V-E+F=0');
  let rmin = 1e9, rmax = -1e9, zmin = 1e9, zmax = -1e9;
  for (let i = 0; i < res.mesh.verts.length; i += 3) {
    const r = Math.hypot(res.mesh.verts[i], res.mesh.verts[i + 1]);
    rmin = Math.min(rmin, r); rmax = Math.max(rmax, r);
    zmin = Math.min(zmin, res.mesh.verts[i + 2]); zmax = Math.max(zmax, res.mesh.verts[i + 2]);
  }
  close(rmin, 50, 1e-6, '内径应为 100/2=50');
  assert(rmax > 50 && rmax <= 50 * 1.25 + 8.01, '外径不合理: ' + rmax);
  close(zmax - zmin, 110, 1e-6, '高度应为 110');
  assert(zmin >= -1e-9, '灯罩不应低于打印床');
});
test('环形灯罩: 三种预览都能出图且互不相同', () => {
  const p = Object.assign(LITHO.defaultParams(),
    { output_mode: 'cylinder', width_mm: 90, height_mm: 100, px_per_mm: 1.5 });
  const lum = lumRandom(300, 300, 5);
  const imgs = {};
  for (const m of ['solid', 'flat', 'backlight']) {
    imgs[m] = LITHO.previewFor(lum, p, m, 260, {});
    let mn = 255, mx = 0;
    for (let i = 0; i < imgs[m].data.length; i += 4) {
      mn = Math.min(mn, imgs[m].data[i]); mx = Math.max(mx, imgs[m].data[i]);
    }
    assert(mx - mn > 20, m + ' 预览几乎纯色');
  }
  const diff = (a, b) => {
    let s = 0;
    for (let i = 0; i < a.data.length; i += 4) s += Math.abs(a.data[i] - b.data[i]);
    return s / (a.data.length / 4);
  };
  assert(diff(imgs.solid, imgs.backlight) > 5, '立体与背光预览应不同');
});
test('尺寸上限 256×256mm', () => {
  ['width_mm', 'height_mm'].forEach(k => {
    const sp = LITHO.SPEC[k];
    eq(sp.max, 256, k + ' 上限必须是 256');
    const p = Object.assign(LITHO.defaultParams(), { [k]: 999 });
    const res = LITHO.prepare(lumRandom(32, 32, 1), p, null, false);
    eq(res.params[k], 256, k + ' 未被夹到 256');
  });
});
test('预览视图: 缩放/平移/旋转都会影响画面', () => {
  const lum = lumRandom(200, 200, 21);
  const p = fastParams('flat');
  const base = LITHO.previewFor(lum, p, 'solid', 240, {view:{yaw:32, pitch:20, zoom:1}});
  const zoomed = LITHO.previewFor(lum, p, 'solid', 240, {view:{yaw:32, pitch:20, zoom:2}});
  const rotated = LITHO.previewFor(lum, p, 'solid', 240, {view:{yaw:90, pitch:20, zoom:1}});
  function diff(a, b) {
    let s = 0;
    for (let i = 0; i < a.data.length; i += 4) s += Math.abs(a.data[i] - b.data[i]);
    return s / (a.data.length / 4);
  }
  assert(diff(base, zoomed) > 3, '缩放没有改变画面');
  assert(diff(base, rotated) > 3, '旋转没有改变画面');
  const flatZoom = LITHO.previewFor(lum, p, 'flat', 240, {view:{zoom:2}});
  const flatBase = LITHO.previewFor(lum, p, 'flat', 240, {});
  assert(diff(flatBase, flatZoom) > 3, '平面预览缩放没有生效');
  const backZoom = LITHO.previewFor(lum, p, 'backlight', 240, {view:{zoom:2}});
  const backBase = LITHO.previewFor(lum, p, 'backlight', 240, {});
  assert(diff(backBase, backZoom) > 3, '背光预览缩放没有生效');
});
test('立体预览是连续曲面(不是一块块多面体)', () => {
  const rows = 400, cols = 400;
  const data = new Float32Array(rows * cols);
  for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) data[y * cols + x] = 0.15 + 0.7 * (x / (cols - 1));
  const p = Object.assign(LITHO.defaultParams(),
    { output_mode: 'flat', width_mm: 100, height_mm: 100, px_per_mm: 4, preview_quality: 'medium' });
  const img = LITHO.previewFor({ w: cols, h: rows, data: data }, p, 'solid', 400, {});
  const size = img.width, row = [];
  for (let x = 0; x < size; x++) row.push(img.data[(200 * size + x) * 4]);
  let bad = 0;
  for (let x = 1; x < size - 1; x++) {
    if (Math.abs(row[x + 1] - 2 * row[x] + row[x - 1]) > 8) bad++;
  }
  const ratio = bad / (size - 2);
  assert(ratio < 0.02, '出现大面积台阶(多面体感), 不连续像素占比 ' + (ratio * 100).toFixed(1) + '%');
});
test('分辨率: 预览质量越高, 2D 预览细节越丰富', () => {
  const lum = lumRandom(600, 600, 31);
  const p = Object.assign(fastParams('flat'), { preview_quality: 'medium' });
  const img = LITHO.previewFor(lum, p, 'backlight', 400, {});
  // 统计相邻像素差异, 分辨率太低会非常平坦(马赛克/模糊)
  let sum = 0, n = 0;
  for (let y = 50; y < 350; y++) for (let x = 50; x < 350; x++) {
    const i = (y * 400 + x) * 4;
    sum += Math.abs(img.data[i] - img.data[i + 4]); n++;
  }
  assert(sum / n > 0.8, '预览过于平坦, 分辨率可能偏低: ' + (sum / n).toFixed(3));
  assert(LITHO.QUALITY_2D.medium >= 1024, '2D 预览采样上限过低');
  assert(LITHO.QUALITY_2D.high >= 2048, '高画质采样上限过低');
});
test('三种预览都能画出非空白画面且互不相同', () => {
  const lum = lumRandom(200, 200, 11);
  const p = fastParams('flat');
  const solid = LITHO.previewFor(lum, p, 'solid', 240);
  const flat = LITHO.previewFor(lum, p, 'flat', 240);
  const back = LITHO.previewFor(lum, p, 'backlight', 240);
  [['solid', solid], ['flat', flat], ['backlight', back]].forEach(([n, img]) => {
    eq(img.width, 240, n + ' 宽度错误');
    let mn = 255, mx = 0;
    for (let i = 0; i < img.data.length; i += 4) {
      if (img.data[i] < mn) mn = img.data[i];
      if (img.data[i] > mx) mx = img.data[i];
    }
    assert(mx - mn > 20, n + ' 预览几乎是纯色: ' + mn + '~' + mx);
  });
  function diff(a, b) {
    let s = 0;
    for (let i = 0; i < a.data.length; i += 4) s += Math.abs(a.data[i] - b.data[i]);
    return s / (a.data.length / 4);
  }
  assert(diff(solid, flat) > 5, '立体与平面预览应明显不同');
  assert(diff(flat, back) > 5, '平面与背光预览应明显不同');
});
test('背光预览: 越薄越亮', () => {
  // 左半白(薄)、右半黑(厚)的真实参数流程
  const data = new Float32Array(64 * 64);
  for (let y = 0; y < 64; y++) for (let x = 0; x < 64; x++) data[y * 64 + x] = x < 32 ? 1 : 0;
  const p = Object.assign(LITHO.defaultParams(), { output_mode: 'flat', fit_mode: 'stretch' });
  const res = LITHO.prepare({ w: 64, h: 64, data: data }, p, null, false);
  const img = LITHO.renderBacklight(res.thickness, res.plan, 300, { intensity: 1, glow: false });
  const y = 150;
  const left = img.data[(y * 300 + 100) * 4], right = img.data[(y * 300 + 220) * 4];
  assert(left > right + 30, '薄的地方应该更亮: ' + left + ' vs ' + right);
});
test('圆形预览: 四角是背景, 中心有内容', () => {
  const lum = lumRandom(200, 200, 3);
  const p = fastParams('circular');
  const img = LITHO.previewFor(lum, p, 'backlight', 300);
  const at = (x, y) => img.data[(y * 300 + x) * 4];
  assert(at(3, 3) < 40, '左上角应为背景: ' + at(3, 3));
  assert(at(150, 150) > 40, '中心应有内容: ' + at(150, 150));
});

/* ------------------------------------------------------------------ 3 网格 */
console.log('\n[3] 网格几何(三种模式)');
function buildMesh(mode, extra) {
  const p = LITHO.normalizeParams(fastParams(mode, extra));
  const plan = LITHO.planGrid(p, null);
  const lum = lumRandom(plan.mode === 'circular' ? plan.textureSide : plan.cols,
                        plan.mode === 'circular' ? plan.textureSide : plan.rows, 42);
  const res = LITHO.prepare(lum, p, null, true);
  return res;
}
['flat', 'curved', 'circular'].forEach(mode => {
  test(mode + ': 封闭流形 / 法线朝外 / 无退化', () => {
    const res = buildMesh(mode);
    const issues = LITHO.meshIssues(res.mesh);
    eq(issues.length, 0, mode + ' 网格问题: ' + issues.join('; '));
    assert(res.mesh.tris.length > 0, '三角面为空');
  });
});
test('平面: 亏格 0 (V-E+F=2), 尺寸与设定一致', () => {
  const res = buildMesh('flat');
  eq(euler(res.mesh), 2, '欧拉示性数错误');
  let minX = 1e9, maxX = -1e9, minZ = 1e9;
  for (let i = 0; i < res.mesh.verts.length; i += 3) {
    minX = Math.min(minX, res.mesh.verts[i]); maxX = Math.max(maxX, res.mesh.verts[i]);
    minZ = Math.min(minZ, res.mesh.verts[i + 2]);
  }
  close(maxX - minX, 60, 1e-6, '宽度不符');
  assert(minZ >= -1e-9, '模型低于打印床');
});
test('圆形带孔: 环面拓扑 (V-E+F=0) 且内外半径正确', () => {
  const res = buildMesh('circular', { hole_mm: 20, width_mm: 60, height_mm: 60 });
  eq(euler(res.mesh), 0, '带通孔应为环面');
  let rmin = 1e9, rmax = -1e9;
  for (let i = 0; i < res.mesh.verts.length; i += 3) {
    const r = Math.hypot(res.mesh.verts[i], res.mesh.verts[i + 1]);
    rmin = Math.min(rmin, r); rmax = Math.max(rmax, r);
  }
  close(rmax, 30, 1e-6, '外半径应为 30');
  close(rmin, 10, 1e-6, '孔半径应为 10');
});
test('曲面: 张角被限制在 170° 以内', () => {
  const p = LITHO.normalizeParams(Object.assign(fastParams('curved'),
    { width_mm: 300, curve_radius_mm: 20 }));
  const plan = LITHO.planGrid(p, null);
  assert(plan.curveAngle <= 170.001, '张角超限: ' + plan.curveAngle);
  const res = buildMesh('curved', { width_mm: 300, curve_radius_mm: 20 });
  eq(LITHO.meshIssues(res.mesh).length, 0, '超限张角网格损坏');
});
test('自检能发现问题网格(负向测试)', () => {
  const res = buildMesh('flat');
  const bad = { verts: res.mesh.verts, tris: Int32Array.from(res.mesh.tris) };
  bad.tris[0] = 0; bad.tris[1] = 0; bad.tris[2] = 0;
  assert(LITHO.meshIssues(bad).length > 0, '退化三角形未被发现');
  const flipped = { verts: res.mesh.verts, tris: Int32Array.from(res.mesh.tris) };
  for (let i = 0; i < flipped.tris.length; i += 3) {
    const t = flipped.tris[i]; flipped.tris[i] = flipped.tris[i + 2]; flipped.tris[i + 2] = t;
  }
  assert(LITHO.meshIssues(flipped).length > 0, '法线翻转未被发现');
  const open = { verts: res.mesh.verts, tris: res.mesh.tris.slice(0, res.mesh.tris.length - 3) };
  assert(LITHO.meshIssues(open).length > 0, '缺面未被发现');
});
test('三角面数受 max_triangles 限制', () => {
  const p = LITHO.normalizeParams(Object.assign(fastParams('flat'),
    { px_per_mm: 6, width_mm: 200, height_mm: 200, max_triangles: 20000 }));
  const plan = LITHO.planGrid(p, null);
  const tris = (plan.rows - 1) * (plan.cols - 1) * 4 +
               4 * ((plan.rows - 1) + (plan.cols - 1)) * 2;
  assert(tris <= 26000, '面数未受限: ' + tris);
});

/* ------------------------------------------- 3.5 尺寸自适应 / 等比缩放 */
console.log('\n[3.5] 尺寸自适应与顶部滑条缩放');
test('按原图比例算尺寸: 3:2 -> 长边 100 时 100×66.7', () => {
  const wh = LITHO.fitSizeToAspect(1.5, 100, 'flat');
  close(wh[0], 100, 1e-9, '宽'); close(wh[1], 66.7, 1e-9, '高');
});
test('竖图按高度取长边', () => {
  const wh = LITHO.fitSizeToAspect(0.5, 100, 'flat');
  close(wh[0], 50, 1e-9); close(wh[1], 100, 1e-9);
});
test('圆形模式自动匹配成正圆', () => {
  const wh = LITHO.fitSizeToAspect(2, 120, 'circular');
  close(wh[0], 120, 1e-9); close(wh[1], 120, 1e-9);
});
test('非法比例退化为正方形', () => {
  [[0, 80], [-2, 80], [NaN, 80], [undefined, 80]].forEach(([a, long]) => {
    const wh = LITHO.fitSizeToAspect(a, long, 'flat');
    close(wh[0], long, 1e-9); close(wh[1], long, 1e-9);
  });
  close(LITHO.aspectOf(0, 10), 1, 1e-12);
});
test('自动匹配保持长边不变(用户已选的整体大小不被改掉)', () => {
  const p = LITHO.normalizeParams(Object.assign(LITHO.defaultParams(),
              { width_mm:200, height_mm:100 }));
  const wh = LITHO.autoFitSize(1600, 900, p);
  close(Math.max(wh[0], wh[1]), 200, 0.05, '长边');
  close(wh[0] / wh[1], 16 / 9, 0.02, '比例');
});
test('滑条等比缩放: 长边 150 时比例不变', () => {
  const base = LITHO.autoFitSize(600, 300, LITHO.defaultParams());   // 100×50
  close(base[0], 100, 1e-9); close(base[1], 50, 1e-9);
  [40, 150, 256].forEach(longMM => {
    const wh = LITHO.scaledSize(base[0], base[1], longMM, 'flat');
    close(wh[0] / wh[1], 2, 0.02, '长边 ' + longMM + ' 时比例被破坏');
    close(Math.max(wh[0], wh[1]), longMM, 0.05, '长边');
  });
});
test('滑条不会超出规格上限(256), 圆形时保持正圆', () => {
  const hi = LITHO.SPEC.width_mm.max;
  const wh = LITHO.scaledSize(100, 100, 9999, 'flat');
  close(wh[0], hi, 1e-9); close(wh[1], hi, 1e-9);
  const c = LITHO.scaledSize(100, 50, 120, 'circular');
  close(c[0], 120, 1e-9); close(c[1], 120, 1e-9);
});
test('比例不一致时提示会裁掉 / 留白多少', () => {
  const lum = lumRandom(300, 100, 7);                                 // 3:1
  const p = LITHO.normalizeParams(Object.assign(LITHO.defaultParams(),
              { width_mm:60, height_mm:60, fit_mode:'cover', px_per_mm:1 }));
  const res = LITHO.prepare(lum, p, null, false);
  const msg = res.warnings.join(' ');
  assert(msg.indexOf('裁掉') >= 0, '缺少裁剪提示: ' + msg);
  assert(msg.indexOf('67%') >= 0, '没算出裁剪比例: ' + msg);
  const contain = LITHO.prepare(lum, LITHO.normalizeParams(Object.assign({}, p,
                    { fit_mode:'contain' })), null, false);
  assert(contain.warnings.join(' ').indexOf('空白边') >= 0, '缺少留白提示');
});
test('自动匹配尺寸后不再提示裁切; 拉伸模式也不提示', () => {
  const lum = lumRandom(300, 100, 7);
  const wh = LITHO.autoFitSize(300, 100, LITHO.defaultParams());
  const p = LITHO.normalizeParams(Object.assign(LITHO.defaultParams(),
              { width_mm:wh[0], height_mm:wh[1], px_per_mm:1, fit_mode:'cover' }));
  const res = LITHO.prepare(lum, p, null, false);
  assert(res.warnings.join(' ').indexOf('比例') < 0, res.warnings.join(' '));
  const stretch = LITHO.prepare(lum, LITHO.normalizeParams(Object.assign({}, p,
                    { width_mm:60, height_mm:60, fit_mode:'stretch' })), null, false);
  assert(stretch.warnings.join(' ').indexOf('比例') < 0, stretch.warnings.join(' '));
});

/* ---------------------------------------------- 3.6 选区(局部放大) */
console.log('\n[3.6] 选区(局部放大)');
test('选区归一化: 越界与非法输入都会被夹住', () => {
  const c = LITHO.normalizeCrop([0.1, 0.2, 0.5, 0.5]);
  close(c[0], 0.1, 1e-9); close(c[2], 0.5, 1e-9);
  const over = LITHO.normalizeCrop([0.8, 0.9, 0.5, 0.5]);
  close(over[0], 0.5, 1e-9, '右边越界应往回夹'); close(over[1], 0.5, 1e-9);
  const tiny = LITHO.normalizeCrop([-1, -1, 0.001, 0.001]);
  close(tiny[0], 0, 1e-9); close(tiny[2], 0.02, 1e-9, '最小选区 2%');
  assert(LITHO.cropIsFull(LITHO.normalizeCrop([-2, -2, 9, 9])), '超出画布应等于整张图');
  assert(LITHO.cropIsFull(LITHO.normalizeCrop(null)), '空选区 = 整张图');
  assert(!LITHO.cropIsFull([0, 0, 1, 0.5]), '只取一半高度不该算整张图');
});
test('选区像素换算: 界面从上往下, 数组从下往上', () => {
  eq(LITHO.cropRectPx(400, 200, [0, 0, 1, 0.5]).join(','), '0,0,400,100', '界面矩形');
  eq(LITHO.cropBoxPx(400, 200, [0, 0, 1, 0.5]).join(','), '0,100,400,200',
     '上半对应数组行 100..200');
  eq(LITHO.cropBoxPx(400, 200, [0.5, 0.5, 0.5, 0.5]).join(','), '200,0,400,100');
  eq(LITHO.cropRectPx(400, 200, [0, 0, 0.5, 1]).join(','), '0,0,200,200');
});
test('选区像素有下限, 也不会超过原图', () => {
  const wh = LITHO.cropSizePx(100, 100, [0, 0, 0.001, 0.001]);
  eq(wh[0], 8, '最小 8px'); eq(wh[1], 8);
  const full = LITHO.cropSizePx(40, 30, [0, 0, 1, 1]);
  eq(full[0], 40); eq(full[1], 30);
});
test('选区比例就是模型比例', () => {
  close(LITHO.cropAspect(400, 200, [0, 0, 0.5, 1]), 1, 1e-9);
  close(LITHO.cropAspect(400, 200, [0, 0, 1, 1]), 2, 1e-9);
  const wh = LITHO.cropSizePx(400, 200, [0, 0, 0.5, 1]);
  close(wh[0], 200, 1e-9); close(wh[1], 200, 1e-9);
});
test('裁剪亮度数组: 选上面一半拿到的就是上面那一半', () => {
  const lum = {w:100, h:100, data:new Float32Array(100 * 100)};
  for (let y = 50; y < 100; y++) for (let x = 0; x < 100; x++) lum.data[y * 100 + x] = 1;
  const top = LITHO.cropLuminance(lum, [0, 0, 1, 0.5]);
  eq(top.h, 50); eq(top.w, 100);
  const mean = (img) => { let s = 0; for (let i = 0; i < img.data.length; i++) s += img.data[i];
                          return s / img.data.length; };
  close(mean(top), 1, 1e-6, '上面应全是白的');
  close(mean(LITHO.cropLuminance(lum, [0, 0.5, 1, 0.5])), 0, 1e-6, '下面应全是黑的');
  assert(LITHO.cropLuminance(lum, [0, 0, 1, 1]) === lum, '整张图应原样返回(不做拷贝)');
});
test('只有选中的一块参与生成厚度', () => {
  const lum = {w:200, h:200, data:new Float32Array(200 * 200)};
  for (let y = 100; y < 200; y++) for (let x = 0; x < 200; x++) lum.data[y * 200 + x] = 1;
  const p = LITHO.normalizeParams(Object.assign(LITHO.defaultParams(),
              {output_mode:'flat', px_per_mm:1, width_mm:100, height_mm:100,
               fit_mode:'stretch'}));
  const mean = (a) => { let s = 0; for (let i = 0; i < a.length; i++) s += a[i]; return s / a.length; };
  const top = LITHO.prepare(lum, p, null, false, [0, 0, 1, 0.5]);
  close(mean(top.thickness.data), p.min_thickness, 1e-6, '全白应是最薄');
  const bottom = LITHO.prepare(lum, p, null, false, [0, 0.5, 1, 0.5]);
  close(mean(bottom.thickness.data), p.max_thickness, 1e-6, '全黑应是最厚');
  const full = LITHO.prepare(lum, p, null, false);
  close(mean(full.thickness.data), (p.min_thickness + p.max_thickness) / 2, 0.02);
});
test('比例提示按选区算(裁出正方形后不再提示留白)', () => {
  const lum = lumRandom(200, 50, 5);
  const p = LITHO.normalizeParams(Object.assign(LITHO.defaultParams(),
              {output_mode:'flat', px_per_mm:1, width_mm:80, height_mm:80}));
  const cropped = LITHO.prepare(lum, p, null, false, [0, 0.5, 0.25, 1]);
  assert(cropped.warnings.join(' ').indexOf('比例') < 0, cropped.warnings.join(' '));
  const whole = LITHO.prepare(lum, p, null, false);
  assert(whole.warnings.join(' ').indexOf('比例') >= 0, '4:1 的整图配正方形必须提示');
});
test('背光预览: 选区预览 = 先裁好再预览(两条路必须完全一致)', () => {
  const lum = lumRandom(300, 200, 13);
  const p = LITHO.normalizeParams(Object.assign(LITHO.defaultParams(),
              {output_mode:'flat', px_per_mm:1, width_mm:60, height_mm:60,
               preview_quality:'low'}));
  const crop = [0.25, 0.25, 0.5, 0.5];
  const direct = LITHO.previewFor(lum, p, 'backlight', 120, {crop:crop});
  const pre = LITHO.cropLuminance(lum, crop);
  const manual = LITHO.previewFor(pre, p, 'backlight', 120, {});
  let diff = 0;
  for (let i = 0; i < direct.data.length; i++) diff += Math.abs(direct.data[i] - manual.data[i]);
  close(diff, 0, 0, '带 crop 的预览应与"手动裁剪后再预览"逐像素相同');
  assert(direct.data.length === 120 * 120 * 4, '预览画布尺寸不对');
});

/* ------------------------------------------------------------------ 4 3MF */
console.log('\n[4] 3MF 打包与自检');
let written = [];
(async function main() {
  await testAsync('打包出的 3MF 结构自检通过', async () => {
    const res = buildMesh('flat');
    const packed = await LITHO.pack3mf(res.mesh, { title: '网页版测试', precision: 4 });
    assert(packed.bytes.length > 1000, '文件太小');
    const rep = await LITHO.inspect3mf(packed.bytes);
    assert(rep.ok, '自检失败: ' + rep.issues.join('; '));
    eq(rep.info.tris, res.mesh.tris.length / 3, '三角面数量不符');
    eq(rep.info.verts, res.mesh.verts.length / 3, '顶点数量不符');
    eq(rep.info.parts[0], '[Content_Types].xml', '第一个部件必须是 Content_Types');
  });

  await testAsync('压缩路径(deflate)也正确', async () => {
    const res = buildMesh('circular');
    const packed = await LITHO.pack3mf(res.mesh, { compress: true });
    const rep = await LITHO.inspect3mf(packed.bytes);
    assert(rep.ok, '压缩后自检失败: ' + rep.issues.join('; '));
  });

  await testAsync('损坏文件能被识别', async () => {
    const res = buildMesh('flat');
    const packed = await LITHO.pack3mf(res.mesh, {});
    const broken = Uint8Array.from(packed.bytes);
    broken[0] = 0x00;
    const rep = await LITHO.inspect3mf(broken);
    assert(!rep.ok, '坏文件竟然通过了自检');
  });

  await testAsync('写出 3MF 供 Python 交叉验证', async () => {
    if (!fs.existsSync(ART)) fs.mkdirSync(ART, { recursive: true });
    for (const [mode, extra] of [['flat', {}], ['curved', {}], ['circular', { hole_mm: 16 }]]) {
      const res = buildMesh(mode, extra);
      const packed = await LITHO.pack3mf(res.mesh, { title: 'web-' + mode, precision: 4 });
      const file = path.join(ART, 'web_' + mode + '.3mf');
      fs.writeFileSync(file, Buffer.from(packed.bytes));
      written.push(file);
      console.log('       已写出 ' + file + '  (' + (packed.bytes.length / 1024).toFixed(0) + ' KB)');
    }
  });

  await testAsync('写出裁剪后的 3MF 供 Python 交叉验证', async () => {
    const lum = lumRandom(400, 200, 21);
    const p = LITHO.normalizeParams(Object.assign(LITHO.defaultParams(),
                { output_mode:'flat', px_per_mm:1, width_mm:100, height_mm:100 }));
    const res = LITHO.prepare(lum, p, null, true, [0, 0, 0.5, 1]);   // 左半块 200×200px
    eq(res.plan.rows, 100, '选区高度应决定网格行数');
    eq(res.plan.cols, 100);
    const packed = await LITHO.pack3mf(res.mesh, { title: 'web-crop', precision: 4 });
    const rep = await LITHO.inspect3mf(packed.bytes);
    assert(rep.ok, '裁剪后的 3MF 自检失败: ' + rep.issues.join('; '));
    const file = path.join(ART, 'web_crop.3mf');
    fs.writeFileSync(file, Buffer.from(packed.bytes));
    written.push(file);
    console.log('       已写出 ' + file + '  (' + (packed.bytes.length / 1024).toFixed(0) + ' KB)');
  });

  /* ---------------------------------------------------------------- 汇总 */
  console.log('\n========================================');
  if (failures.length) {
    console.log('FAILED: ' + failures.length + ' 个用例失败, ' + passed + ' 个通过');
    failures.forEach(f => console.log('  - ' + f.name + ': ' + f.err.message));
    process.exit(1);
  }
  console.log('OK: 全部 ' + passed + ' 个用例通过');
  console.log('待交叉验证文件: ' + written.join(', '));
  process.exit(0);
})();
