/* 新版快捷键练习页 jsdom 接线自测。
 *
 * 前置：服务已在 http://127.0.0.1:8000 运行。
 * 依赖 jsdom：NODE_PATH=/path/to/node_modules node tests/ui_practice_check.cjs
 */
const fs = require('fs');
const path = require('path');

let JSDOM;
try {
  ({ JSDOM } = require('jsdom'));
} catch (e) {
  console.error('缺少 jsdom：请先 npm install jsdom，并通过 NODE_PATH 提供 node_modules。');
  process.exit(3);
}

const ROOT = path.resolve(__dirname, '..');
const BASE = process.env.UI_BASE || 'http://127.0.0.1:8000';
const HTML = fs.readFileSync(path.join(ROOT, 'app/templates/practice.html'), 'utf8');
const JS = fs.readFileSync(path.join(ROOT, 'app/static/practice.js'), 'utf8');

// Node 环境下 jsdom 不提供 CSS.escape 全局，补一个最小实现（键位均为简单 token）
if (typeof globalThis.CSS === 'undefined') {
  globalThis.CSS = { escape: (s) => String(s).replace(/["\\\[\]]/g, (m) => `\\${m}`) };
}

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
  const dom = new JSDOM(HTML, { url: BASE + '/practice', pretendToBeVisual: true, runScripts: 'dangerously' });
  const { window } = dom;
  window.Element.prototype.scrollIntoView = () => {};
  window.confirm = () => true;
  window.scrollTo = () => {};
  const fetched = [];
  window.fetch = (input, init) => {
    const url = typeof input === 'string' ? new URL(input, BASE).href : input.url;
    fetched.push({ url: url.replace(BASE, ''), method: init?.method || 'GET' });
    return globalThis.fetch(url, init);
  };
  const sessionStore = new Map();
  window.sessionStorage = {
    getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
    setItem: (k, v) => sessionStore.set(k, String(v)),
    removeItem: (k) => sessionStore.delete(k),
    clear: () => sessionStore.clear(),
  };

  const scriptEl = window.document.createElement('script');
  scriptEl.textContent = JS;
  window.document.body.appendChild(scriptEl);

  const doc = window.document;
  const $ = (s, r = doc) => r.querySelector(s);
  const $$ = (s, r = doc) => Array.from(r.querySelectorAll(s));

  // 1) 初始加载：起始面板下拉来自已保存新版
  await waitFor(() => $('#practiceStartPanel')?.options.length === 5, 8000, 'panels');
  check('起始面板下拉 5 个且默认 edit', $('#practiceStartPanel').value === 'edit');
  check('虚拟键盘渲染新版字母表', $$('#practiceKeyboard .key-btn').length >= 15,
    String($$('#practiceKeyboard .key-btn').length));
  check('答题区初始隐藏', $('#practiceCard').classList.contains('hidden'));

  // 2) 生成一组题
  $('#btnStartPractice').click();
  await waitFor(() => !$('#practiceCard').classList.contains('hidden'), 8000, 'practice card');
  const dots = $$('#questionDots .q-dot');
  check('生成 5 个题目圆点', dots.length === 5, String(dots.length));
  check('第 1 题高亮、其余锁定', dots[0].classList.contains('active')
    && dots.slice(1).every((d) => d.disabled));
  check('题面展示命令与应到面板、不展示按键',
    /\S/.test($('#qCommand').textContent) && /\S/.test($('#qTargetPanel').textContent)
    && !/keys/.test($('.question-panel').textContent));
  check('交卷按钮在未答完时禁用', $('#btnHandIn').disabled === true);

  // 3) 每题流程：读取题面 -> 用后端已保存键表找到正确按法 -> 点键位 -> 提交
  //    通过 /api/document 获取正确按法（仅测试侧可见，浏览器 UI 拿不到 keys）
  const docResp = await (await globalThis.fetch(BASE + '/api/document')).json();
  const savedDoc = docResp.document;

  async function currentQuestion() {
    const dotsNow = $$('#questionDots .q-dot');
    return dotsNow.findIndex((d) => d.classList.contains('active'));
  }

  async function answerCurrentCorrectly() {
    const idx = await currentQuestion();
    // 从 DOM 题面读取起始面板与命令
    const startText = $('#qStartPanel').textContent;
    const startPid = (startText.match(/（([^）]+)）/) || [])[1];
    const command = $('#qCommand').textContent.trim();
    const targetText = $('#qTargetPanel').textContent.trim();
    const stay = targetText.includes('不切换');
    const targetPid = stay ? null : (targetText.match(/（([^）]+)）/) || [])[1];
    const binding = savedDoc.new.panels[startPid].bindings.find(
      (b) => b.command === command && (b.target || null) === (targetPid || null));
    if (!binding) throw new Error(`找不到题面对应绑定: ${startPid} ${command} ${targetPid}`);
    // 点键位输入（每题最多两键）
    for (const k of binding.keys) {
      const btn = $(`#practiceKeyboard .key-btn[data-key="${CSS.escape(k)}"]`);
      check(`键位 ${k} 可点击`, !!btn);
      btn.click();
      await sleep(20);
    }
    if (binding.keys.length === 2) {
      check('输入两键后所有键位禁用', $$('#practiceKeyboard .key-btn').every((b) => b.disabled));
    }
    $('#btnSubmitAnswer').click();
    return { idx, binding };
  }

  // 第 1 题答对
  let first = await answerCurrentCorrectly();
  await waitFor(() => /答对/.test($('#answerFeedback').textContent), 6000, 'feedback ok');
  check('答对反馈出现且为 ok 样式',
    /答对/.test($('#answerFeedback').textContent)
    && $('#answerFeedback').classList.contains('fb-ok'));
  await waitFor(() => $$('#questionDots .q-dot')[0].classList.contains('correct'), 4000, 'dot correct');
  check('第 1 题圆点标记为正确', $$('#questionDots .q-dot')[0].classList.contains('correct'));
  // 自动进入下一题
  await waitFor(() => $$('#questionDots .q-dot')[1].classList.contains('active'), 4000, 'advance');
  check('答对后自动进入第 2 题', $$('#questionDots .q-dot')[1].classList.contains('active'));
  check('新一题输入区被清空', /尚未输入/.test($('#answerChips').textContent));

  // 4) 答错流程：故意输入一个错误键 -> 留在原题
  const wrongKey = Object.keys(savedDoc.new.panels).length ? 'x' : 'x';
  const beforeIdx = (await currentQuestion());
  const wrongBtn = $(`#practiceKeyboard .key-btn[data-key="${wrongKey}"]`);
  if (wrongBtn) {
    wrongBtn.click();
    await sleep(20);
    $('#btnSubmitAnswer').click();
    await waitFor(() => /未通过/.test($('#answerFeedback').textContent), 6000, 'feedback bad');
    check('答错反馈提示留在原题',
      /未通过/.test($('#answerFeedback').textContent)
      && $('#answerFeedback').classList.contains('fb-bad'));
    check('答错后仍停在同一题', (await currentQuestion()) === beforeIdx);
    check('答错后输入已清空可重试', /尚未输入/.test($('#answerChips').textContent));
  }

  // 5) 把剩下的题全部答对
  let guard = 0;
  while (guard++ < 10) {
    const activeIdx = await currentQuestion();
    if (activeIdx >= 4) break;
    await answerCurrentCorrectly();
    await waitFor(() => /答对/.test($('#answerFeedback').textContent), 6000, 'fb');
    await sleep(800); // 等待自动推进
  }
  // 最后一题
  await answerCurrentCorrectly();
  await waitFor(() => /答对/.test($('#answerFeedback').textContent), 6000, 'last fb');
  await sleep(100);
  check('全部圆点标记正确', $$('#questionDots .q-dot').every((d) => d.classList.contains('correct')));
  check('全部答完后交卷按钮可用', $('#btnHandIn').disabled === false);

  // 6) 交卷 -> 全通过横幅
  $('#btnHandIn').click();
  await waitFor(() => /练习完成/.test($('#practiceBanner').textContent), 8000, 'completed banner');
  const bannerText = $('#practiceBanner').textContent;
  check('交卷横幅显示全部通过', /5 \/ 5/.test(bannerText) && /全部通过/.test(bannerText), bannerText);
  check('逐题重判清单渲染 5 行', $$('.verdict-table tbody tr').length === 5);
  check('清单全部为通过标签', $$('.verdict-tag.tag-pass').length === 5);
  check('交卷请求打到 /api/practice/submit',
    fetched.some((f) => f.url === '/api/practice/submit' && f.method === 'POST'));

  // 7) 再练一组 -> 清空状态
  $('#btnNewRound').click();
  await sleep(60);
  check('再练一组后答题区隐藏', $('#practiceCard').classList.contains('hidden'));
  check('sessionStorage 已清空', sessionStore.size === 0);

  // 8) 改键后接着练：保存一份改键文档，再出题答题交卷，验证重判采用新保存版
  //    重新拉取当前已保存文档（前序流程可能改过数据），对 edit 第一条命令改名
  const freshDoc = (await (await globalThis.fetch(BASE + '/api/document')).json()).document;
  const changed = JSON.parse(JSON.stringify(freshDoc));
  const editBindings = changed.new.panels.edit.bindings;
  check('edit 面板存在可改名的命令', editBindings.length > 0);
  editBindings[0].command = `${editBindings[0].command}（改键）`;
  const put = await globalThis.fetch(BASE + '/api/document', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ document: changed }),
  });
  check('改键文档保存成功', put.status === 200);

  // 刷新已保存键表
  $('#btnReloadDoc').click();
  await waitFor(() => fetched.some((f) => f.url === '/api/document' && f.method === 'GET'), 4000, 'reload');
  await sleep(100);

  // 出新一组题并全部答对（用改键后的文档找按法）
  savedDoc.new = changed.new; // 让 answerCurrentCorrectly 用改键后的新版反查按法
  $('#btnStartPractice').click();
  await waitFor(() => !$('#practiceCard').classList.contains('hidden'), 6000, 'new card');
  guard = 0;
  while (guard++ < 12) {
    const activeIdx = await currentQuestion();
    if (activeIdx >= 4) break;
    await answerCurrentCorrectly();
    await waitFor(() => /答对/.test($('#answerFeedback').textContent), 6000, 'fb2');
    await sleep(800);
  }
  await answerCurrentCorrectly();
  await waitFor(() => /答对/.test($('#answerFeedback').textContent), 6000, 'last fb2');
  await sleep(100);
  $('#btnHandIn').click();
  await waitFor(() => /练习完成/.test($('#practiceBanner').textContent), 8000, 'completed 2');
  check('改键保存后新一组练习仍可全部通过', /全部通过/.test($('#practiceBanner').textContent));

  // 收尾：恢复内置示例，避免污染共享服务上的其它自测
  await globalThis.fetch(BASE + '/api/document/reset', { method: 'POST' });
  await sleep(100);

  console.log(`\n练习页 UI DOM 自测结果：${pass} 通过，${fail} 失败`);
  process.exit(fail ? 1 : 0);
})().catch((e) => { console.error('HARNESS ERROR', e); process.exit(2); });
