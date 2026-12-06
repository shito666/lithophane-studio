/* 网页版界面测试: 用最小 DOM 桩在 Node 里真实执行页面脚本, 模拟点击流程。
 *
 * 覆盖: 参数面板构建 -> 载入图片 -> 预览渲染 -> 还原设置 -> 一键匹配 -> 高级开关 -> 生成下载
 * 用法:  node web/tests/test_ui_dom.js
 */
'use strict';

const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..');
const HTML = path.join(ROOT, 'web', 'lithophane_studio.html');
const html = fs.readFileSync(HTML, 'utf8');

let passed = 0;
const failures = [];
function check(name, cond, extra) {
  if (cond) { passed++; console.log('  ok   ' + name); }
  else { failures.push(name + (extra ? ' :: ' + extra : '')); console.log('  FAIL ' + name + (extra ? ' :: ' + extra : '')); }
}

/* ----------------------------------------------------------------- DOM 桩 */
let idSeq = 0;
const allElements = [];
const byId = new Map();
const alerts = [];
let downloaded = null;

function matchSimple(el, sel) {
  if (sel === 'input,select') return el.tag === 'input' || el.tag === 'select';
  if (sel.startsWith('.')) return (el.className || '').split(/\s+/).indexOf(sel.slice(1)) >= 0;
  if (sel.startsWith('#')) return el.id === sel.slice(1);
  return el.tag === sel;
}
function queryAll(root, sel) {
  const out = [];
  const parts = sel.trim().split(/\s+/);
  const base = parts[0], rest = parts.slice(1);
  const walk = (node) => {
    node.children.forEach(c => { out.push(c); walk(c); });
  };
  if (base === '#modes') {
    const modes = byId.get('modes');
    if (!modes) return out;
    modes.children.forEach(c => {
      if (rest.length === 0 || rest.every(r => matchSimple(c, r))) out.push(c);
    });
    return out;
  }
  const scope = base === '*doc*' ? { children: allElements } : root;
  const pool = base === '*doc*' ? allElements : [];
  if (base === '*doc*') {
    pool.forEach(el => { if (rest.every(r => matchSimple(el, r))) out.push(el); });
    return out;
  }
  walk(root);
  return out.filter(el => rest.every(r => matchSimple(el, r)));
}

class El {
  constructor(tag) {
    this.tag = tag; this.children = []; this.parent = null;
    this.id = ''; this._classSet = new Set(); this.style = {}; this.dataset = {};
    this.textContent = ''; this.innerHTML = ''; this.value = ''; this.checked = false;
    this.type = ''; this.disabled = false; this.selected = false;
    this._handlers = {}; this._uid = ++idSeq;
    this.classList = {
      _set: this._classSet,
      toggle: (c, on) => { if (on === undefined) on = !this._classSet.has(c);
                           if (on) this._classSet.add(c); else this._classSet.delete(c);
                           this.className = Array.from(this._classSet).join(' '); },
      add: (c) => this.classList.toggle(c, true),
      remove: (c) => this.classList.toggle(c, false),
      contains: (c) => this._classSet.has(c)
    };
    allElements.push(this);
  }
  get className() { return Array.from(this._classSet).join(' '); }
  set className(v) {
    this._classSet = new Set(String(v).split(/\s+/).filter(Boolean));
    this.classList._set = this._classSet;
  }
  appendChild(c) { c.parent = this; this.children.push(c); if (c.id) byId.set(c.id, c); return c; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(x => x !== this); }
  addEventListener(type, fn) { (this._handlers[type] = this._handlers[type] || []).push(fn); }
  dispatch(type, ev) { (this._handlers[type] || []).forEach(fn => fn(ev || {})); }
  click() { this.dispatch('click', {}); }
  querySelectorAll(sel) { return queryAll(this, sel); }
  setAttribute(k, v) { if (k === 'id') { this.id = v; byId.set(v, this); } }
  getContext(kind) {
    if (!this._ctx) {
      this._ctx = {
        createImageData: (w, h) => ({ width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }),
        putImageData: function (img) { this._last = img; },
        fillRect() {}, drawImage() {}, beginPath() {}, moveTo() {}, lineTo() {},
        stroke() {}, fillText() {}, clearRect() {}, strokeRect() {}, closePath() {},
        save() {}, restore() {}, rect() {}, clip() {}, setLineDash() {}, arc() {},
        set fillStyle(v) {}, set strokeStyle(v) {},
        set lineWidth(v) {}, set font(v) {}, set globalAlpha(v) {},
        set globalCompositeOperation(v) {},
        getImageData: (x, y, w, h) => {
          const data = new Uint8ClampedArray(w * h * 4);
          for (let yy = 0; yy < h; yy++) for (let xx = 0; xx < w; xx++) {
            const i = (yy * w + xx) * 4;
            const v = Math.round(255 * (xx / Math.max(1, w - 1)) * (yy / Math.max(1, h - 1)));
            data[i] = data[i + 1] = data[i + 2] = v; data[i + 3] = 255;
          }
          return { width: w, height: h, data };
        }
      };
    }
    return this._ctx;
  }
}

/* 把 HTML 里声明的元素(带 id / class / data-mode)搬到桩里, 保证 getElementById 真的能找到 */
const tagRe = /<(\w+)([^>]*?)\bid="([^"]+)"([^>]*)>/g;
let m;
while ((m = tagRe.exec(html)) !== null) {
  const el = new El(m[1]);
  el.id = m[3];
  const cls = /class="([^"]*)"/.exec(m[2] + m[4]);
  if (cls) { el.className = cls[1]; cls[1].split(/\s+/).forEach(c => el.classList._set.add(c)); }
  byId.set(m[3], el);
}
// #modes 里的三个预览按钮
const modes = byId.get('modes');
['solid', 'flat', 'backlight'].forEach((mode, i) => {
  const b = new El('button');
  b.dataset.mode = mode;
  if (i === 0) { b.className = 'active'; b.classList._set.add('active'); }
  modes.appendChild(b);
});
for (const id of ['basic', 'advanced', 'advHead', 'file', 'drop', 'cv', 'canvasWrap', 'bar']) {
  if (!byId.has(id)) {
    const el = new El('div'); el.id = id; byId.set(id, el);
  }
}
byId.get('cv').width = 600; byId.get('cv').height = 600;
byId.get('advHead').classList._set.add('advHead');

const documentStub = {
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  querySelectorAll: (sel) => queryAll({ children: [], tag: 'doc' }, '*doc* ' + sel.replace(/^\./, '.')),
  body: new El('body')
};
// .adv / 全局选择器需要扫描全部已创建元素
documentStub.querySelectorAll = (sel) => {
  if (sel === '.adv') return allElements.filter(e => e.className.split(/\s+/).indexOf('adv') >= 0);
  if (sel === '#modes button') return modes.children;
  return [];
};

/* 浏览器环境桩 */
global.document = documentStub;
global.window = global;
global.alert = (msg) => alerts.push(String(msg));
global.performance = { now: () => Date.now() };
global.URL.createObjectURL = () => 'blob:stub';
global.URL.revokeObjectURL = () => {};
const RealBlob = global.Blob;
global.Blob = function (parts, opts) {
  const blob = new RealBlob(parts, opts);
  if (opts && opts.type === 'model/3mf') {
    const b = Buffer.concat(parts.map(p => Buffer.from(p)));
    downloaded = b;
  }
  return blob;
};
class FakeFileReader {
  readAsDataURL() { setTimeout(() => { this.result = 'data:image/png;base64,AAAA'; this.onload && this.onload(); }, 0); }
}
global.FileReader = FakeFileReader;
let fakeSize = {w:400, h:400};                 // 默认正方形 -> 一键匹配应选圆形
class FakeImage {
  constructor() { this.width = fakeSize.w; this.height = fakeSize.h; }
  set src(v) { setTimeout(() => { this.onload && this.onload(); }, 0); }
}
global.Image = FakeImage;

/* --------------------------------------------------------------- 执行脚本 */
const scriptStart = html.indexOf('<script>') + '<script>'.length;
const scriptEnd = html.lastIndexOf('</script>');
const script = html.slice(scriptStart, scriptEnd);

console.log('\n[1] 页面脚本加载与参数面板');
let loadError = null;
try { new Function(script)(); } catch (e) { loadError = e; }
check('页面脚本无语法/运行错误', !loadError, loadError && loadError.message);

const rows = documentStub.querySelectorAll('.adv');
check('高级参数行已创建但默认隐藏(没有 show 类)',
      rows.length >= 10 && !rows.some(r => r.classList.contains('show')), '行数=' + rows.length);
const basic = byId.get('basic');
check('基础参数已渲染', basic && basic.children.length >= 6, '子元素=' + (basic && basic.children.length));

console.log('\n[2] 顶部按钮行为');
byId.get('btnAdv').click();
const rows2 = documentStub.querySelectorAll('.adv');
check('点红色高级按钮后高级参数显示出来', rows2.length >= 10 && rows2.every(r => r.classList.contains('show')));
check('高级按钮文案变成收起', byId.get('btnAdv').textContent.indexOf('▴') >= 0,
      byId.get('btnAdv').textContent);
byId.get('btnAdv').click();
check('再点一次收起', !documentStub.querySelectorAll('.adv').some(r => r.classList.contains('show')));

console.log('\n[3] 一键匹配(未载入图片时应提示)');
alerts.length = 0;
byId.get('btnBest').click();
check('未载入图片时给出提示', alerts.length === 1 && /载入图片/.test(alerts[0]), alerts[0]);

console.log('\n[4] 载入图片 -> 预览 -> 一键匹配 -> 还原');
function wait(ms) { return new Promise(r => setTimeout(r, ms)); }
(async function () {
  byId.get('file').dispatch('change', { target: { files: [{ name: 'demo.png' }] } });
  await wait(120);
  check('图片载入后隐藏提示并显示画布', byId.get('drop').style.display === 'none');
  check('状态栏显示已载入', /已载入/.test(byId.get('status').innerHTML), byId.get('status').innerHTML);
  await wait(500);
  check('预览已经画到画布上(putImageData 被调用)', !!byId.get('cv')._ctx._last);
  check('预览没有报错', byId.get('pstat').textContent.indexOf('失败') < 0 &&
        byId.get('info').innerHTML.indexOf('失败') < 0,
        byId.get('pstat').textContent + ' | ' + byId.get('info').innerHTML);
  check('预览耗时已显示', /\d+\s*ms/.test(byId.get('pstat').textContent),
        byId.get('pstat').textContent);

  alerts.length = 0;
  byId.get('btnBest').click();
  check('一键匹配给出中文说明', alerts.length === 1 && /·/.test(alerts[0]), (alerts[0] || '').slice(0, 60));
  check('正方形图片应切成圆形', /圆形/.test(alerts[0] || ''), (alerts[0] || '').slice(0, 80));

  byId.get('btnReset').click();
  check('还原所有设置后状态栏有反馈', /还原/.test(byId.get('status').innerHTML));

  console.log('\n[4.5] 导入自动匹配尺寸 + 最顶部等比缩放滑条');
  fakeSize = {w:600, h:300};                    // 2:1 的图片
  byId.get('file').dispatch('change', { target: { files: [{ name: 'wide.png' }] } });
  await wait(200);
  check('导入 2:1 图片后自动匹配成 100×50 mm(不裁切也不留白)',
        /自动匹配尺寸 100×50 mm/.test(byId.get('status').innerHTML),
        byId.get('status').innerHTML);
  check('滑条读数显示长边与比例',
        /长边 100 mm/.test(byId.get('sizeVal').textContent) &&
        /比例 2\.00:1/.test(byId.get('sizeVal').textContent) &&
        /已按原图比例匹配/.test(byId.get('sizeVal').textContent),
        byId.get('sizeVal').textContent);
  check('滑条范围来自参数表(10~256)',
        Number(byId.get('sizeScale').min) === 10 && Number(byId.get('sizeScale').max) === 256,
        byId.get('sizeScale').min + '~' + byId.get('sizeScale').max);

  byId.get('sizeScale').value = 150;
  byId.get('sizeScale').dispatch('input', {});
  await wait(80);
  const wRow = byId.get('row-width_mm').querySelectorAll('input,select');
  const hRow = byId.get('row-height_mm').querySelectorAll('input,select');
  const pick = (row, type) => row.filter(e => e.tag === 'input' && e.type === type)[0];
  const numOf = (row) => Number(pick(row, 'number').value);
  check('拖动滑条后宽/高按原比例等比放大(150×75)',
        numOf(wRow) === 150 && numOf(hRow) === 75,
        numOf(wRow) + '×' + numOf(hRow));
  check('滑条读数同步刷新', /长边 150 mm/.test(byId.get('sizeVal').textContent),
        byId.get('sizeVal').textContent);

  const rangeW = pick(wRow, 'range');           // 下面面板里的宽度滑条
  rangeW.value = 96;
  rangeW.dispatch('input', {});
  await wait(50);
  check('下面手动改宽度后, 顶部滑条跟着回到 96',
        Number(byId.get('sizeScale').value) === 96,
        String(byId.get('sizeScale').value) + ' / 面板值 ' + numOf(wRow));

  console.log('\n[4.6] 选区(局部放大): 在图上拖一块 -> 确定');
  byId.get('btnCrop').click();
  check('点「选区」后遮罩出现', byId.get('cropOverlay').classList.contains('show'));
  const cropCv = byId.get('cropCv');
  const dw2 = cropCv.width, dh2 = cropCv.height;
  check('选区画布按图片比例算好了尺寸(600×300 -> 宽 2 倍)',
        dw2 > 100 && Math.abs(dw2 / dh2 - 2) < 0.05, dw2 + 'x' + dh2);
  // 抓住右下角手柄往里拖 -> 选左边 300×300 像素(正方形) -> 模型比例应变 1:1
  const drag = (type, x, y) => cropCv.dispatch(type, {offsetX:x, offsetY:y, pointerId:1,
                                                      preventDefault(){}});
  drag('pointerdown', dw2, dh2);
  drag('pointermove', Math.round(dw2 / 2), dh2);
  cropCv.dispatch('pointerup', {});
  check('拖动后信息栏显示放大倍数', /放大/.test(byId.get('cropInfo').textContent),
        byId.get('cropInfo').textContent);
  byId.get('cropOk').click();
  await wait(150);
  check('确定后遮罩关闭', !byId.get('cropOverlay').classList.contains('show'));
  check('状态栏显示已应用选区', /已应用选区/.test(byId.get('status').innerHTML),
        byId.get('status').innerHTML.replace(/<[^>]+>/g, ''));
  check('模型尺寸按选区比例变成正方形(长边不变)',
        /长边 \d+(\.\d+)? mm/.test(byId.get('sizeVal').textContent) &&
        /比例 1\.00:1/.test(byId.get('sizeVal').textContent),
        byId.get('sizeVal').textContent);
  check('按钮上显示选区百分比', /选区 \d+%×\d+%/.test(byId.get('btnCrop').textContent),
        byId.get('btnCrop').textContent);
  check('信息栏追加了选区说明', /选区\(局部放大\)/.test(byId.get('info').innerHTML),
        byId.get('info').innerHTML.replace(/<[^>]+>/g, '').slice(0, 90));

  byId.get('btnCrop').click();
  byId.get('cropFull').click();
  check('「整张图（自动铺满）」把选区还原', /选区 = 整张图/.test(byId.get('cropInfo').textContent),
        byId.get('cropInfo').textContent);
  byId.get('cropOk').click();
  await wait(120);
  check('还原后模型恢复原图比例 2.00:1', /比例 2\.00:1/.test(byId.get('sizeVal').textContent),
        byId.get('sizeVal').textContent);

  console.log('\n[5] 生成并下载 3MF');
  alerts.length = 0;
  downloaded = null;
  const genBtn = byId.get('btnGen');
  genBtn.click();
  for (let i = 0; i < 200 && !downloaded; i++) await wait(100);
  check('确实触发了 3MF 下载', !!downloaded && downloaded.length > 2000,
        downloaded ? downloaded.length + ' bytes' : 'null');
  check('自检通过并写入状态栏', /已生成/.test(byId.get('status').innerHTML),
        byId.get('status').innerHTML.replace(/<[^>]+>/g, ''));
  if (downloaded) {
    const out = path.join(ROOT, 'debug', 'artifacts', 'web_ui_generated.3mf');
    fs.mkdirSync(path.dirname(out), { recursive: true });
    fs.writeFileSync(out, downloaded);
    console.log('       已保存界面生成的 3MF: ' + out);
  }
  check('生成过程中按钮被正确禁用/恢复', genBtn.disabled === false);

  console.log('\n========================================');
  if (failures.length) {
    console.log('FAILED: ' + failures.length + ' 项失败, ' + passed + ' 项通过');
    failures.forEach(f => console.log('  - ' + f));
    process.exit(1);
  }
  console.log('OK: 全部 ' + passed + ' 项通过');
  process.exit(0);
})();
