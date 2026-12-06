/* 新版快捷键练习 —— 练习页逻辑（原生 JS，无外部依赖）
 *
 * 关键约定：
 *  - 题目、逐题判定、交卷重判全部走后端，且后端只使用**已保存**的新版键表；
 *  - 本页不内联提交键表，改键必须先在主页保存，再回本页「刷新已保存键表」；
 *  - 练习状态（题面、每题最近一次整串输入、进度）存 sessionStorage，刷新不丢。
 */
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const STORE_KEY = 'keymap-practice-session-v1';

const state = {
  doc: null,
  practice: null,      // { seed, start_panel, questions }
  answers: [],         // 每题最近一次提交的整串键（null=未提交过）
  current: 0,
  furthest: 0,         // 已到达的最大题号（点 dot 跳转限制）
  input: [],           // 当前题正在输入的键（最多 2 个）
  verdict: null,       // 上次交卷重判结果
};

/* ------------------------------------------------------------------ utils */

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

function toast(message, kind = '') {
  const el = $('#toast');
  el.textContent = message;
  el.className = `toast ${kind === 'error' ? 'toast-error' : ''}`;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add('hidden'), 2800);
  el.classList.remove('hidden');
}

async function api(path, options = {}) {
  const resp = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  let data = null;
  try { data = await resp.json(); } catch (_) { /* 非 JSON */ }
  if (!resp.ok) {
    const msg = data?.errors?.length ? data.errors.join('；')
      : (data?.error || `请求失败（HTTP ${resp.status}）`);
    const err = new Error(msg);
    err.data = data;
    throw err;
  }
  return data;
}

function formatKeys(keys) {
  if (!keys || !keys.length) return '—';
  return keys.every((k) => k.length === 1) ? keys.join('') : keys.join(' ');
}

function collectNewAlphabet(doc) {
  const set = new Set();
  for (const panel of Object.values(doc.new.panels)) {
    for (const b of panel.bindings) for (const k of b.keys) if (k) set.add(k);
  }
  return [...set].sort((a, b) => (a.length - b.length) || (a < b ? -1 : a > b ? 1 : 0));
}

function newPanelName(pid) {
  return state.doc?.new?.panels?.[pid]?.name || pid || '—';
}

function parseKeyText(text, alphabet = []) {
  const raw = (text || '').trim();
  if (!raw) return [];
  if (/\s/.test(raw)) return raw.split(/\s+/).filter(Boolean);
  const tokens = [...new Set(alphabet)].sort((a, b) => b.length - a.length || (a < b ? -1 : 1));
  const out = [];
  let i = 0;
  while (i < raw.length) {
    const matched = tokens.find((tok) => tok && raw.startsWith(tok, i));
    if (matched) { out.push(matched); i += matched.length; }
    else { out.push(raw[i]); i += 1; }
  }
  return out;
}

/* ------------------------------------------------------- session persistence */

function saveSession() {
  try {
    sessionStorage.setItem(STORE_KEY, JSON.stringify({
      practice: state.practice,
      answers: state.answers,
      current: state.current,
      furthest: state.furthest,
    }));
  } catch (_) { /* 存储不可用时仅内存保留 */ }
}

function loadSession() {
  try {
    const raw = sessionStorage.getItem(STORE_KEY);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch (_) { return null; }
}

function clearSession() {
  try { sessionStorage.removeItem(STORE_KEY); } catch (_) { /* ignore */ }
}

/* ------------------------------------------------------------------ banner */

function showBanner(kind, titleHtml, bodyHtml = '', actionsHtml = '') {
  const el = $('#practiceBanner');
  const cls = kind === 'ok' ? 'practice-banner-ok'
    : kind === 'warn' ? 'practice-banner-warn'
    : kind === 'err' ? 'practice-banner-err' : 'banner-idle';
  el.className = `banner ${cls}`;
  el.innerHTML = `
    <span class="banner-icon">${kind === 'ok' ? '🎉' : kind === 'warn' ? '⚠️' : kind === 'err' ? '⛔' : 'ℹ️'}</span>
    <div class="banner-body">
      <strong class="banner-title">${titleHtml}</strong>
      ${bodyHtml ? `<span>${bodyHtml}</span>` : ''}
      ${actionsHtml ? `<div class="banner-actions">${actionsHtml}</div>` : ''}
    </div>`;
}

function hideBanner() {
  $('#practiceBanner').classList.add('hidden');
}

/* ------------------------------------------------------------------ setup */

function renderStartOptions() {
  const sel = $('#practiceStartPanel');
  const panels = Object.entries(state.doc.new.panels);
  sel.innerHTML = panels.map(([id, p]) =>
    `<option value="${esc(id)}">${esc(p.name)}（${esc(id)}）</option>`).join('');
}

function renderKeyboard() {
  const alphabet = state.doc ? collectNewAlphabet(state.doc) : [];
  $('#practiceKeyboard').innerHTML = alphabet.map((k) =>
    `<button type="button" class="key-btn" data-key="${esc(k)}">${esc(k)}</button>`).join('')
    || '<span class="hint">新版键表还没有任何键，请先到主页录入并保存。</span>';
}

/* ------------------------------------------------------------------ practice */

function startPractice(questionsPack, seed) {
  state.practice = { ...questionsPack, seed };
  state.answers = questionsPack.questions.map(() => null);
  state.current = 0;
  state.furthest = 0;
  state.input = [];
  state.verdict = null;
  saveSession();
  $('#practiceCard').classList.remove('hidden');
  hideBanner();
  renderPractice();
  $('#practiceCard').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function abandonPractice() {
  state.practice = null;
  state.answers = [];
  state.current = 0;
  state.furthest = 0;
  state.input = [];
  state.verdict = null;
  clearSession();
  $('#practiceCard').classList.add('hidden');
  hideBanner();
  toast('已放弃本组练习，可重新选择起始面板出题');
}

function renderDots() {
  const wrap = $('#questionDots');
  if (!state.practice) { wrap.innerHTML = ''; return; }
  wrap.innerHTML = state.practice.questions.map((q, i) => {
    const cls = ['q-dot'];
    if (i === state.current) cls.push('active');
    if (state.answers[i]) cls.push(state.answers[i].correct ? 'correct' : 'wrong');
    if (i > state.furthest) cls.push('locked');
    const label = state.answers[i] ? (state.answers[i].correct ? '✓' : '✗') : (i + 1);
    return `<button type="button" class="${cls.join(' ')}" data-q="${i}"
      ${i > state.furthest ? 'disabled title="先完成前面的题目"' : `title="第 ${i + 1} 题"`}>${label}</button>`;
  }).join('');
}

function renderQuestion() {
  const q = state.practice.questions[state.current];
  $('#practiceCounter').textContent = `第 ${state.current + 1} / ${state.practice.questions.length} 题`;
  $('#qIndexHint').textContent = `题号 #${state.current + 1}（下一题从本题到达面板开始）`;
  $('#qStartPanel').textContent = `${q.start_panel_name}（${q.start_panel}）`;
  $('#qCommand').textContent = q.command;
  if (q.target_panel) {
    const el = $('#qTargetPanel');
    el.textContent = `${q.target_panel_name}（${q.target_panel}）`;
    el.classList.remove('stay');
  } else {
    const el = $('#qTargetPanel');
    el.textContent = `不切换，留在「${q.start_panel_name}」`;
    el.classList.add('stay');
  }

  // 输入区
  const chips = $('#answerChips');
  if (!state.input.length) {
    chips.innerHTML = '<span class="chips-empty">尚未输入 —— 点击下方键位（每题最多两键）</span>';
  } else {
    chips.innerHTML = state.input.map((k, i) =>
      `<span class="chip-token"><kbd>${esc(k)}</kbd>
        <button type="button" data-del="${i}" title="删除该键" aria-label="删除第 ${i + 1} 键">×</button>
      </span>`).join('');
  }
  $$('#practiceKeyboard .key-btn').forEach((btn) => {
    btn.disabled = state.input.length >= 2;
  });
  $('#btnSubmitAnswer').disabled = state.input.length === 0;

  // 已提交过的历史结论提示（非当前反馈框内容）
  const fb = $('#answerFeedback');
  const record = state.answers[state.current];
  if (record) {
    renderFeedback(record.lastResult, record.keys, /*persisted*/ true);
  } else {
    fb.className = 'answer-feedback hidden';
    fb.innerHTML = '';
  }

  $('#btnPrevQuestion').disabled = state.current === 0;
  const allAnswered = state.answers.every((a) => a !== null);
  $('#btnHandIn').disabled = !allAnswered;
  $('#btnHandIn').textContent = allAnswered
    ? '📝 交卷（用当前已保存新版重判整组）'
    : `📝 交卷（还有 ${state.answers.filter((a) => a === null).length} 题未作答）`;
}

function renderFeedback(result, keys, persisted = false) {
  const fb = $('#answerFeedback');
  fb.classList.remove('hidden', 'fb-ok', 'fb-bad');
  if (result.correct) {
    fb.classList.add('fb-ok');
    fb.innerHTML = `
      <span class="fb-title">✅ 答对${persisted ? '（已记录，交卷时仍会用当时已保存新版重判）' : ''}</span>
      <span class="fb-detail">整串 <code>${esc(formatKeys(keys))}</code> 恰好执行一个命令「${esc(result.actual.command)}」，
        到达面板「${esc(result.actual.panel_name)}」，与题面一致。</span>`;
    return;
  }
  fb.classList.add('fb-bad');
  const reasons = [];
  if (result.execution_count === 0) reasons.push('整串键没有触发任何命令');
  else if (result.execution_count > 1) reasons.push(`整串键触发了 ${result.execution_count} 个命令（要求恰好 1 个）`);
  else {
    if (!result.command_ok) reasons.push(`触发的命令是「${esc(result.actual?.command ?? '—')}」，与题面「${esc(result.expected.command)}」不符`);
    if (!result.panel_ok) reasons.push(`到达面板是「${esc(result.actual?.panel_name ?? '—')}」，题面要求「${esc(result.expected.panel_name)}」`);
  }
  const dead = result.answerable === false
    ? '<span class="fb-detail">⛔ 该题的起始面板在当前已保存新版上已无可用命令，本题已无可用按法，请重新选题。</span>' : '';
  fb.innerHTML = `
    <span class="fb-title">❌ 未通过，留在原题与原面板重试</span>
    <span class="fb-detail">整串 <code>${esc(formatKeys(keys))}</code>：${reasons.join('；') || '不符合题面要求'}。</span>
    ${dead}`;
}

function renderPractice() {
  if (!state.practice) return;
  renderDots();
  renderQuestion();
}

/* ------------------------------------------------------------------ actions */

async function submitCurrentAnswer() {
  if (!state.practice || !state.input.length) return;
  const q = state.practice.questions[state.current];
  const keys = state.input.slice();
  const btn = $('#btnSubmitAnswer');
  btn.disabled = true;
  try {
    const res = await api('/api/practice/grade', {
      method: 'POST',
      body: JSON.stringify({ question: q, keys }),
    });
    const result = res.result;
    state.answers[state.current] = { keys, correct: result.correct, lastResult: result };
    saveSession();
    renderFeedback(result, keys);
    renderDots();
    $('#btnHandIn').disabled = !state.answers.every((a) => a !== null);
    $('#btnHandIn').textContent = state.answers.every((a) => a !== null)
      ? '📝 交卷（用当前已保存新版重判整组）'
      : $('#btnHandIn').textContent;
    if (result.correct) {
      if (state.current < state.practice.questions.length - 1) {
        setTimeout(() => {
          state.current += 1;
          state.furthest = Math.max(state.furthest, state.current);
          state.input = [];
          saveSession();
          renderPractice();
        }, 700);
      } else {
        state.furthest = state.practice.questions.length - 1;
        saveSession();
        renderDots();
        toast('本组题目均已答对，可以交卷');
      }
    }
    // 答错：清空当前输入，留在原题、原面板
    if (!result.correct) state.input = [];
    renderQuestionInputOnly();
  } catch (e) {
    toast(e.message, 'error');
  } finally {
    // 无论成功失败都按当前输入重新计算按钮可用态，避免请求失败后按钮永久禁用
    $('#btnSubmitAnswer').disabled = state.input.length === 0;
  }
}

function renderQuestionInputOnly() {
  const chips = $('#answerChips');
  if (!state.input.length) {
    chips.innerHTML = '<span class="chips-empty">尚未输入 —— 点击下方键位（每题最多两键）</span>';
  } else {
    chips.innerHTML = state.input.map((k, i) =>
      `<span class="chip-token"><kbd>${esc(k)}</kbd>
        <button type="button" data-del="${i}" title="删除该键">×</button></span>`).join('');
  }
  $$('#practiceKeyboard .key-btn').forEach((btn) => {
    btn.disabled = state.input.length >= 2;
  });
  $('#btnSubmitAnswer').disabled = state.input.length === 0;
}

async function handIn() {
  if (!state.practice) return;
  if (state.answers.some((a) => a === null)) {
    toast('还有题目未作答，不能交卷', 'error');
    return;
  }
  const btn = $('#btnHandIn');
  btn.disabled = true;
  try {
    const res = await api('/api/practice/submit', {
      method: 'POST',
      body: JSON.stringify({
        questions: state.practice.questions,
        answers: state.answers.map((a) => a.keys),
      }),
    });
    state.verdict = res.verdict;
    renderVerdict(res.verdict);
  } catch (e) {
    toast(e.message, 'error');
    btn.disabled = false;
  }
}

function verdictRowHtml(r, q) {
  const tag = r.status === 'correct'
    ? '<span class="verdict-tag tag-pass">通过</span>'
    : r.status === 'invalid'
      ? '<span class="verdict-tag tag-void">失效作废</span>'
      : r.status === 'voided'
        ? '<span class="verdict-tag tag-void">连带作废</span>'
        : '<span class="verdict-tag tag-fail">未通过</span>';
  const keyText = r.key_text ? `<code>${esc(r.key_text)}</code>` : '—';
  const actual = r.actual
    ? `「${esc(r.actual.command)}」→ ${esc(r.actual.panel_name)}`
    : (r.answerable === false ? '题面已失效' : '未触发命令');
  const expected = q.target_panel
    ? `「${esc(q.command)}」→ ${esc(q.target_panel_name)}`
    : `「${esc(q.command)}」→ 留在 ${esc(q.start_panel_name)}`;
  const rowCls = r.status === 'correct' ? '' : (r.voided ? 'row-void' : 'row-fail');
  return `
  <tr class="${rowCls}">
    <td>${r.index + 1}</td>
    <td>${esc(q.start_panel_name)}</td>
    <td>${tag}</td>
    <td>${keyText}</td>
    <td>${expected}</td>
    <td>${actual}</td>
  </tr>`;
}

function renderVerdict(verdict) {
  const qs = state.practice.questions;
  const table = `
    <table class="verdict-table">
      <thead><tr><th>#</th><th>起始面板</th><th>重判</th><th>实际整串</th><th>题面要求</th><th>重判实际结果</th></tr></thead>
      <tbody>${verdict.results.map((r) => verdictRowHtml(r, qs[r.index])).join('')}</tbody>
    </table>`;

  if (verdict.completed) {
    showBanner('ok',
      `🏁 练习完成：${verdict.passed} / ${verdict.total} 题全部通过`,
      '交卷时已取当前保存的新版键表，用同一份键表按题序重判每题实际输入的整串键，全部满足「整串恰好一个命令、命令与到达面板都与题面相符」。',
      '<button class="btn btn-small btn-primary" type="button" id="btnNewRound">🧭 再练一组</button>'
      + '<a class="btn btn-small" href="/">↩ 返回主页改键</a>');
    $('#practiceBanner .banner-body').insertAdjacentHTML('beforeend', table);
    $('#btnNewRound').addEventListener('click', () => {
      abandonPractice();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
    return;
  }

  const failIdx = verdict.first_failure;
  const fail = verdict.results[failIdx];
  const failQ = qs[failIdx];
  let title;
  let body;
  if (fail.status === 'invalid') {
    title = `⛔ 第 ${failIdx + 1} 题已失效：该题与后面 ${verdict.total - failIdx - 1} 题的成绩作废`;
    body = `题面要求在面板「${esc(failQ.start_panel_name)}」触发「${esc(failQ.command)}」，但该面板在当前已保存新版上已无可用按法。请重新选题，或先回主页补回命令后保存再练。`;
  } else {
    title = `⚠️ 第 ${failIdx + 1} 题重判未通过：该题与后面 ${verdict.total - failIdx - 1} 题的成绩作废`;
    const detail = fail.actual
      ? `你当时输入 <code>${esc(fail.key_text || '')}</code>，重判实际为「${esc(fail.actual.command)}」→ ${esc(fail.actual.panel_name)}；题面要求「${esc(failQ.command)}」。`
      : '该题输入未触发符合要求的命令。';
    body = `${detail} 已回到该题的起始面板「${esc(failQ.start_panel_name)}」，请用当前新版接着练。`;
  }

  // 作废本题及之后：回到第一道失效/未通过题，截断后续进度
  state.current = failIdx;
  state.furthest = failIdx;
  state.answers = state.answers.map((a, i) => (i <= failIdx ? a : null));
  state.input = [];
  saveSession();
  renderPractice();

  const dead = fail.status === 'invalid';
  showBanner('warn', title, body,
    (dead
      ? '<button class="btn btn-small btn-primary" type="button" id="btnReselect">🧭 重新选题</button>'
      : '<button class="btn btn-small btn-primary" type="button" id="btnRetryFail">▶ 从该题接着练</button>')
    + '<a class="btn btn-small" href="/">↩ 回主页改键并保存</a>');
  const retry = $('#btnRetryFail');
  if (retry) retry.addEventListener('click', () => {
    hideBanner();
    $('#practiceCard').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  const reselect = $('#btnReselect');
  if (reselect) reselect.addEventListener('click', () => {
    abandonPractice();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
  $('#practiceBanner .banner-body').insertAdjacentHTML('beforeend', table);
}

/* ------------------------------------------------------------------ wiring */

function wire() {
  $('#btnStartPractice').addEventListener('click', async () => {
    const start_panel = $('#practiceStartPanel').value;
    const count = Math.max(1, Math.min(20, Number($('#practiceCount').value) || 5));
    $('#practiceCount').value = count;
    if (state.practice && !window.confirm('开始一组新练习将放弃当前本组的进度，确定继续？')) return;
    const btn = $('#btnStartPractice');
    btn.disabled = true;
    try {
      const res = await api('/api/practice/questions', {
        method: 'POST',
        body: JSON.stringify({ start_panel, count }),
      });
      startPractice(res.practice, res.seed);
      if (res.practice.truncated) {
        toast(`题链在 ${res.practice.questions.length} 题后无可衔接命令，按实际可出题数成组`);
      } else {
        toast(`已生成 ${res.practice.questions.length} 道练习题`);
      }
    } catch (e) {
      showBanner('err', '无法生成练习题', esc(e.message));
    } finally {
      btn.disabled = false;
    }
  });

  $('#btnReloadDoc').addEventListener('click', async () => {
    try {
      const data = await api('/api/document');
      state.doc = data.document;
      renderStartOptions();
      renderKeyboard();
      // 若练习仍在，校验题面面板是否还存在
      if (state.practice) {
        const missing = state.practice.questions.filter(
          (q) => !state.doc.new.panels[q.start_panel]);
        if (missing.length) {
          showBanner('err', '已保存新版发生变化，部分题面面板已不存在',
            '当前练习包含已失效题目，请重新选题。',
            '<button class="btn btn-small btn-primary" type="button" id="btnReselect2">🧭 重新选题</button>');
          $('#btnReselect2').addEventListener('click', () => {
            abandonPractice();
            window.scrollTo({ top: 0, behavior: 'smooth' });
          });
        } else {
          hideBanner();
          toast('已刷新为服务器上最新保存的新版键表');
          renderPractice();
        }
      } else {
        toast('已刷新为服务器上最新保存的新版键表');
      }
    } catch (e) { toast(e.message, 'error'); }
  });

  $('#practiceKeyboard').addEventListener('click', (e) => {
    const btn = e.target.closest('.key-btn');
    if (!btn || btn.disabled) return;
    if (state.input.length >= 2) return;
    state.input.push(btn.dataset.key);
    saveSession();
    renderQuestionInputOnly();
  });

  $('#answerChips').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-del]');
    if (!btn) return;
    state.input.splice(Number(btn.dataset.del), 1);
    renderQuestionInputOnly();
  });

  $('#btnClearAnswer').addEventListener('click', () => {
    state.input = [];
    renderQuestionInputOnly();
  });

  $('#btnSubmitAnswer').addEventListener('click', submitCurrentAnswer);

  // 物理键盘支持：无输入控件聚焦时，字符键追加（每题最多两键）、
  // Backspace 删末键、Enter 提交本题。
  document.addEventListener('keydown', (e) => {
    if (!state.practice) return;
    const el = e.target;
    // 只在没有聚焦输入控件时拦截物理键，避免影响 number 输入框
    if (el && (el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.tagName === 'TEXTAREA')) return;
    if (e.key === 'Enter') { e.preventDefault(); submitCurrentAnswer(); return; }
    if (e.key === 'Backspace') {
      e.preventDefault();
      if (state.input.length) { state.input.pop(); renderQuestionInputOnly(); }
      return;
    }
    if (e.key.length === 1 && state.input.length < 2) {
      e.preventDefault();
      state.input.push(e.key);
      renderQuestionInputOnly();
    }
  });

  $('#questionDots').addEventListener('click', (e) => {
    const dot = e.target.closest('.q-dot');
    if (!dot || dot.disabled) return;
    state.current = Number(dot.dataset.q);
    state.input = [];
    saveSession();
    renderPractice();
  });

  $('#btnPrevQuestion').addEventListener('click', () => {
    if (state.current > 0) {
      state.current -= 1;
      state.input = [];
      saveSession();
      renderPractice();
    }
  });

  $('#btnHandIn').addEventListener('click', handIn);
  $('#btnAbandon').addEventListener('click', () => {
    if (window.confirm('放弃本组练习并清除进度？')) abandonPractice();
  });
}

/* ------------------------------------------------------------------ init */

wire();

(async function init() {
  try {
    const data = await api('/api/document');
    state.doc = data.document;
    renderStartOptions();
    renderKeyboard();

    const saved = loadSession();
    if (saved?.practice?.questions?.length) {
      // 恢复会话前先核对题面面板在当前新版中仍存在
      const stillValid = saved.practice.questions.every(
        (q) => state.doc.new.panels[q.start_panel]);
      if (stillValid && Array.isArray(saved.answers)
        && saved.answers.length === saved.practice.questions.length) {
        state.practice = saved.practice;
        state.answers = saved.answers;
        state.current = Math.min(saved.current || 0, state.practice.questions.length - 1);
        state.furthest = Math.min(saved.furthest || 0, state.practice.questions.length - 1);
        $('#practiceCard').classList.remove('hidden');
        renderPractice();
        showBanner('idle', '已恢复上次未完成的练习',
          '题面与进度来自本机会话；交卷时仍会以服务器当前已保存的新版重判。');
      } else {
        clearSession();
        showBanner('warn', '上次练习的题面在当前新版中已失效，已清除本地进度',
          '请重新选择起始面板生成新练习。');
      }
    }
  } catch (e) {
    showBanner('err', '无法加载已保存键表', esc(e.message));
  }
})();
