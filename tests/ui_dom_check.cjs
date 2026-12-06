/* 用 jsdom 加载真实 index.html + app.js，对运行中的 Flask/gunicorn 做 UI 接线自测。
 *
 * 前置：服务已在 http://127.0.0.1:8000 运行（如 `docker compose up` 或 gunicorn）。
 * 依赖 jsdom（仅测试用）：`npm install jsdom` 后用 NODE_PATH 指向其 node_modules，
 * 例如：`NODE_PATH=/path/to/node_modules node tests/ui_dom_check.cjs`。
 */
const fs = require('fs');
const path = require('path');

let JSDOM;
try {
  ({ JSDOM } = require('jsdom'));
} catch (e) {
  console.error('缺少 jsdom：请先 `npm install jsdom`，并通过 NODE_PATH 提供 node_modules。');
  process.exit(3);
}

const ROOT = path.resolve(__dirname, '..');
const BASE = process.env.UI_BASE || 'http://127.0.0.1:8000';
const HTML = fs.readFileSync(path.join(ROOT, 'app/templates/index.html'), 'utf8');
const JS = fs.readFileSync(path.join(ROOT, 'app/static/app.js'), 'utf8');

let pass = 0, fail = 0;
function check(name, cond, extra = '') {
  if (cond) { pass++; console.log('  ✅', name); }
  else { fail++; console.log('  ❌', name, extra); }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(fn, timeout = 8000, label = 'condition') {
  const t0 = Date.now();
  let last;
  while (Date.now() - t0 < timeout) {
    try { last = fn(); if (last) return last; } catch (e) { last = e; }
    await sleep(60);
  }
  throw new Error(`等待超时: ${label}; last=${last && last.message ? last.message : last}`);
}

(async () => {
  const dom = new JSDOM(HTML, { url: BASE + '/', pretendToBeVisual: true, runScripts: 'dangerously' });
  const { window } = dom;
  window.Element.prototype.scrollIntoView = () => {};
  window.confirm = () => true;
  window.navigator.clipboard = { writeText: async () => {} };
  window.fetch = (input, init) => {
    const url = typeof input === 'string' ? new URL(input, BASE).href : input.url;
    return globalThis.fetch(url, init);
  };

  // 以真实内联脚本方式执行前端代码（等价于浏览器加载 /static/app.js）
  const scriptEl = window.document.createElement('script');
  scriptEl.textContent = JS;
  window.document.body.appendChild(scriptEl);

  const doc = window.document;
  const $ = (s, r = doc) => r.querySelector(s);
  const $$ = (s, r = doc) => Array.from(r.querySelectorAll(s));

  // 1) 初始加载
  await waitFor(() => $('#startPanel')?.options.length === 5, 8000, 'start panels');
  check('起始面板下拉有 5 个面板且默认 edit', $('#startPanel').value === 'edit');
  const oldCard = $('.version-card[data-version="old"]');
  const newCard = $('.version-card[data-version="new"]');
  check('旧版面板标签 5 个', $$('.panel-tab', oldCard).length === 5);
  check('旧版 edit 绑定行 13 条', $$('.binding-row', oldCard).length === 13,
    String($$('.binding-row', oldCard).length));
  check('新版 edit 绑定行 13 条', $$('.binding-row', newCard).length === 13,
    String($$('.binding-row', newCard).length));
  check('虚拟键盘按键数 = 字母表 21', $$('.key-btn').length === 21,
    String($$('.key-btn').length));
  check('初始 chips 为空提示', /按键串为空/.test($('#sequenceChips').textContent));
  check('保存状态显示已加载示例', /已加载内置示例/.test($('#saveStatus').textContent));

  // 2) 点击搜索 -> gg 结果与自动播放
  $('#btnSearch').click();
  await waitFor(() => /找到最短差异按键串/.test($('#searchBanner').textContent), 8000, 'search banner');
  const bannerText = $('#searchBanner').textContent;
  check('横幅展示答案 gg', /gg/.test(bannerText) && /跳到首句段/.test(bannerText) && /打开术语库面板/.test(bannerText));
  check('chips 出现两个键', $$('#sequenceChips .chip-token').length === 2);
  await waitFor(() => $('#stepCounter').textContent === '0 / 2' || $('#stepCounter').textContent === '1 / 2' || $('#stepCounter').textContent === '2 / 2',
    3000, 'counter');
  $('#btnResetStep').click();
  check('重置后计数器 0 / 2', $('#stepCounter').textContent === '0 / 2', $('#stepCounter').textContent);

  // 3) 逐键下一步
  $('#btnNextStep').click();
  await sleep(50);
  let oldCmd = $('.replay-side[data-version="old"] [data-role="current-command"]').textContent;
  let newCmd = $('.replay-side[data-version="new"] [data-role="current-command"]').textContent;
  check('第1步旧版等待 g', /等待续键/.test(oldCmd) && /g/.test(oldCmd), oldCmd);
  check('第1步新版等待 g', /等待续键/.test(newCmd));
  check('等待徽标显示 g', $('.replay-side[data-version="old"] [data-role="pending"]').textContent.includes('g'));
  check('第1步两侧日志各 1 行',
    $$('.replay-side[data-version="old"] .step-log tbody tr').length === 1
    && $$('.replay-side[data-version="new"] .step-log tbody tr').length === 1);

  $('#btnNextStep').click();
  await sleep(50);
  oldCmd = $('.replay-side[data-version="old"] [data-role="current-command"]').textContent;
  newCmd = $('.replay-side[data-version="new"] [data-role="current-command"]').textContent;
  const oldPanel = $('.replay-side[data-version="old"] [data-role="current-panel"]').textContent;
  const newPanel = $('.replay-side[data-version="new"] [data-role="current-panel"]').textContent;
  check('第2步旧版命令=跳到首句段', oldCmd.includes('跳到首句段'), oldCmd);
  check('第2步新版命令=打开术语库面板', newCmd.includes('打开术语库面板'), newCmd);
  check('旧版后面板仍为译文编辑', oldPanel.includes('译文编辑'), oldPanel);
  check('新版后面板切到术语库', newPanel.includes('术语库'), newPanel);
  check('差异行高亮（两侧各 1 行）',
    $$('.replay-side .step-log tr.row-divergent').length === 2,
    String($$('.replay-side .step-log tr.row-divergent').length));
  check('计数器 2 / 2 且下一步禁用',
    $('#stepCounter').textContent === '2 / 2' && $('#btnNextStep').disabled === true);

  // 进度条拖动回归：input 处理器必须先读取新值，再由 stopPlay/render 回写进度
  const scrub = $('#stepScrub');
  scrub.value = '0';
  scrub.dispatchEvent(new window.Event('input', { bubbles: true }));
  await sleep(40);
  check('拖动进度条回到 0 / 2', $('#stepCounter').textContent === '0 / 2', $('#stepCounter').textContent);
  scrub.value = '2';
  scrub.dispatchEvent(new window.Event('input', { bubbles: true }));
  await sleep(40);
  check('拖动进度条回到 2 / 2', $('#stepCounter').textContent === '2 / 2', $('#stepCounter').textContent);

  // 4) 点击虚拟键盘 x 追加 -> ggx 即时重放并全部揭示
  $('.key-btn[data-key="x"]').click();
  await waitFor(() => $('#stepCounter').textContent === '3 / 3', 8000, 'ggx replay');
  check('点击键位后 chips = 3', $$('#sequenceChips .chip-token').length === 3);
  const oldLogText = $('.replay-side[data-version="old"] .step-log').textContent;
  // ggx 中第 2 键 g 已完成 gg 序列并清空 pending，末步 x 是“作为首键”直接命中单键
  check('ggx 末步 x 按首键单键执行（说明文案正确）', /首键 x 有单键命令，立即执行/.test(oldLogText),
    oldLogText.replace(/\s+/g, ' ').slice(-200));
  const lastOldCmd = $('.replay-side[data-version="old"] [data-role="current-command"]').textContent;
  const lastNewCmd = $('.replay-side[data-version="new"] [data-role="current-command"]').textContent;
  check('ggx 末步旧版执行剪切（edit 面板 x）', lastOldCmd.includes('剪切选中译文'), lastOldCmd);
  check('ggx 末步新版在 term 面板无 x 绑定 -> 无动作', /无动作/.test(lastNewCmd), lastNewCmd);

  // 5) 编辑器交互：改命令 -> dirty；添加/删除行
  const firstCmd = $('.binding-row .cmd-input', oldCard);
  firstCmd.value = 'UI自测临时命令';
  firstCmd.dispatchEvent(new window.Event('input', { bubbles: true }));
  check('编辑后出现未保存状态', /未保存/.test($('#saveStatus').textContent));
  $('[data-action="add-binding"]', oldCard).click();
  check('添加命令后旧版行数 14', $$('.binding-row', oldCard).length === 14);
  $('.binding-row:last-child .del-btn', oldCard).click();
  check('删除后旧版行数回到 13', $$('.binding-row', oldCard).length === 13);

  // 6) 预设序列 g x（重处理演示）
  $('.chip-btn[data-seq="g x"]').click();
  await waitFor(() => $('#stepCounter').textContent === '2 / 2', 6000, 'preset gx');
  $('#btnResetStep').click();
  $('#btnNextStep').click(); $('#btnNextStep').click();
  await sleep(50);
  const gxOld = $('.replay-side[data-version="old"] .step-log').textContent;
  check('预设 gx 第二步为 reprocessed 执行 x', /剪切选中译文/.test(gxOld) && /重新处理/.test(gxOld));

  // 7) 保存 -> 重置（confirm 已桩）-> 恢复示例
  $('#btnSave').click();
  await waitFor(() => /已保存到服务器/.test($('#saveStatus').textContent), 8000, 'save');
  $('#btnReset').click();
  await waitFor(() => /已恢复内置示例数据/.test($('#saveStatus').textContent), 8000, 'reset');
  check('重置后旧版行数恢复 13', $$('.binding-row', oldCard).length === 13);
  check('重置后搜索横幅回到 idle', /尚未搜索/.test($('#searchBanner').textContent));

  console.log(`\nUI DOM 自测结果：${pass} 通过，${fail} 失败`);
  process.exit(fail ? 1 : 0);
})().catch((e) => { console.error('HARNESS ERROR', e); process.exit(2); });
