/* 译文编辑器键表差异排查台 —— 前端逻辑（原生 JS，无外部依赖） */
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const KIND_LABEL = { execute: '执行', wait: '等待续键', none: '无动作' };

const state = {
  doc: null,
  activePanel: { old: 'edit', new: 'edit' },
  startPanel: 'edit',
  sequence: [],
  replay: null,        // /api/replay 或 /api/search 返回的 result
  reveal: 0,          // 已揭示的步数
  playing: false,
  playTimer: null,
  replayReqId: 0,
  search: null,
  dirty: false,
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
  toast._t = setTimeout(() => el.classList.add('hidden'), 2600);
  el.classList.remove('hidden');
}

function setStatus(text, cls = '') {
  const el = $('#saveStatus');
  el.textContent = text;
  el.className = `save-status ${cls}`;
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

function collectAlphabet(doc) {
  const sets = { old: new Set(), new: new Set() };
  for (const v of ['old', 'new']) {
    for (const panel of Object.values(doc[v].panels)) {
      for (const b of panel.bindings) {
        for (const k of b.keys) if (k) sets[v].add(k);
      }
    }
  }
  return [...new Set([...sets.old, ...sets.new])]
    .sort((a, b) => (a.length - b.length) || (a < b ? -1 : a > b ? 1 : 0));
}

/* 与后端 engine.parse_key_text 相同的解析约定 */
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

function panelSummaries(doc) {
  const order = [];
  const info = {};
  for (const v of ['old', 'new']) {
    for (const [pid, panel] of Object.entries(doc[v].panels)) {
      if (!info[pid]) { info[pid] = { id: pid, oldName: '', newName: '' }; order.push(pid); }
      info[pid][`${v}Name`] = panel.name || pid;
    }
  }
  return order.map((id) => info[id]);
}

function panelName(version, pid) {
  return state.doc?.[version]?.panels?.[pid]?.name || pid || '—';
}

/* ------------------------------------------------------- payload / validate */

function buildPayload() {
  const out = { old: { panels: {} }, new: { panels: {} } };
  for (const v of ['old', 'new']) {
    for (const [pid, panel] of Object.entries(state.doc[v].panels)) {
      const bindings = panel.bindings.map((b) => {
        const k0 = (b.keys?.[0] ?? '').trim();
        const k1 = (b.keys?.[1] ?? '').trim();
        const keys = k1 ? [k0, k1] : [k0];
        return {
          id: b.id,
          keys,
          command: (b.command ?? '').trim(),
          target: b.target || null,
        };
      });
      out[v].panels[pid] = { name: panel.name, bindings };
    }
  }
  return out;
}

function clientErrors(doc) {
  const errs = [];
  for (const v of ['old', 'new']) {
    const vLabel = v === 'old' ? '旧版' : '新版';
    for (const [pid, p] of Object.entries(doc[v].panels)) {
      const seen = new Set();
      p.bindings.forEach((b, i) => {
        const where = `${vLabel}面板「${p.name}」第 ${i + 1} 条命令`;
        if (!b.keys.length || b.keys.some((k) => !k)) errs.push(`${where}：按键不能为空`);
        if (b.keys.length > 2) errs.push(`${where}：按键序列最多两键`);
        if (!b.command) errs.push(`${where}：命令名不能为空`);
        const seqKey = b.keys.join('\u0001');
        if (seen.has(seqKey)) errs.push(`${where}：序列「${formatKeys(b.keys)}」在同一面板重复绑定`);
        seen.add(seqKey);
        if (b.target && !doc[v].panels[b.target]) errs.push(`${where}：切换目标面板不存在`);
      });
    }
  }
  return errs;
}

function showValidation(errors) {
  const banner = $('#validationBanner');
  $('#validationErrors').innerHTML = errors.map((e) => `<li>${esc(e)}</li>`).join('');
  banner.classList.remove('hidden');
  banner.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function hideValidation() {
  $('#validationBanner').classList.add('hidden');
}

function markDirty() {
  state.dirty = true;
  setStatus('● 有未保存的修改（搜索/重放会直接使用当前编辑内容）', 'dirty');
}

/* ------------------------------------------------------------- editors */

function renderStartPanelOptions() {
  const sel = $('#startPanel');
  const summaries = panelSummaries(state.doc);
  sel.innerHTML = summaries.map((p) => `
    <option value="${esc(p.id)}">${esc(p.name)}（旧:${esc(p.oldName || '未定义')} / 新:${esc(p.newName || '未定义')}）</option>
  `).join('');
  if (!summaries.some((p) => p.id === state.startPanel)) {
    state.startPanel = summaries[0]?.id || '';
  }
  sel.value = state.startPanel;
}

function bindingRowHtml(b) {
  const v = b.__version;
  const pid = b.__panel;
  const targetOptions = Object.entries(state.doc[v].panels).map(([id, p]) => `
    <option value="${esc(id)}" ${b.target === id ? 'selected' : ''}>${esc(p.name)}</option>
  `).join('');
  const k0 = b.keys?.[0] ?? '';
  const k1 = b.keys?.[1] ?? '';
  return `
  <tr class="binding-row" data-bid="${esc(b.id)}">
    <td><input class="key-input" data-field="k0" maxlength="16" value="${esc(k0)}" aria-label="第一键"></td>
    <td><input class="key-input" data-field="k1" maxlength="16" value="${esc(k1)}" placeholder="—" aria-label="第二键"></td>
    <td><input class="cmd-input" data-field="command" maxlength="120" value="${esc(b.command ?? '')}" placeholder="例如：保存译文"></td>
    <td>
      <select class="target-select" data-field="target" aria-label="执行后切到的面板">
        <option value="" ${!b.target ? 'selected' : ''}>不切换（留在本面板）</option>
        ${targetOptions}
      </select>
    </td>
    <td><button type="button" class="del-btn" data-action="delete-binding" title="删除此命令" aria-label="删除此命令">✕</button></td>
  </tr>`;
}

function renderVersion(v) {
  const card = $(`.version-card[data-version="${v}"]`);
  const panels = state.doc[v].panels;
  let pid = state.activePanel[v];
  if (!panels[pid]) {
    pid = Object.keys(panels)[0];
    state.activePanel[v] = pid;
  }
  $('[data-role="tabs"]', card).innerHTML = Object.entries(panels).map(([id, p]) => `
    <button type="button" class="panel-tab ${id === pid ? 'active' : ''}" data-panel="${esc(id)}">
      ${esc(p.name)} <span class="tab-count">${p.bindings.length}</span>
    </button>
  `).join('');

  const rowsEl = $('[data-role="rows"]', card);
  const bindings = panels[pid].bindings;
  if (!bindings.length) {
    rowsEl.innerHTML = `<tr><td colspan="5" class="empty-rows">该面板还没有命令，点击下方「＋ 添加一条命令」开始录入</td></tr>`;
    return;
  }
  rowsEl.innerHTML = bindings.map((b) => bindingRowHtml({ ...b, __version: v, __panel: pid })).join('');
}

function genBindingId() {
  return `local-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
}

function wireVersionCard(v) {
  const card = $(`.version-card[data-version="${v}"]`);

  card.addEventListener('input', (e) => {
    const fieldEl = e.target.closest('[data-field]');
    if (!fieldEl || !card.contains(fieldEl)) return;
    const row = e.target.closest('.binding-row');
    if (!row) return;
    const pid = state.activePanel[v];
    const bid = row.dataset.bid;
    const b = state.doc[v].panels[pid].bindings.find((x) => x.id === bid);
    if (!b) return;
    const field = fieldEl.dataset.field;
    if (field === 'k0') b.keys[0] = fieldEl.value;
    else if (field === 'k1') b.keys[1] = fieldEl.value;
    else if (field === 'command') b.command = fieldEl.value;
    markDirty();
  });

  card.addEventListener('change', (e) => {
    const fieldEl = e.target.closest('[data-field="target"]');
    if (!fieldEl) return;
    const row = e.target.closest('.binding-row');
    const b = state.doc[v].panels[state.activePanel[v]].bindings.find((x) => x.id === row.dataset.bid);
    if (b) { b.target = fieldEl.value || null; markDirty(); }
  });

  card.addEventListener('click', (e) => {
    const tab = e.target.closest('.panel-tab');
    if (tab) {
      state.activePanel[v] = tab.dataset.panel;
      renderVersion(v);
      return;
    }
    const actionEl = e.target.closest('[data-action]');
    if (!actionEl || !card.contains(actionEl)) return;
    const action = actionEl.dataset.action;
    const form = $('[data-role="add-panel-form"]', card);

    if (action === 'add-binding') {
      const pid = state.activePanel[v];
      state.doc[v].panels[pid].bindings.push({
        id: genBindingId(), keys: ['', ''], command: '', target: null,
      });
      renderVersion(v);
      markDirty();
      const rows = $('[data-role="rows"]', card);
      const lastInput = $('.binding-row:last-child .key-input[data-field="k0"]', rows);
      lastInput?.focus();
      return;
    }

    if (action === 'delete-binding') {
      const row = e.target.closest('.binding-row');
      const pid = state.activePanel[v];
      const list = state.doc[v].panels[pid].bindings;
      const idx = list.findIndex((x) => x.id === row.dataset.bid);
      if (idx >= 0) list.splice(idx, 1);
      renderVersion(v);
      renderKeyboard();
      markDirty();
      return;
    }

    if (action === 'add-panel') {
      form.classList.remove('hidden');
      $('[data-role="new-panel-id"]', form).focus();
      return;
    }
    if (action === 'cancel-add-panel') {
      form.classList.add('hidden');
      $('[data-role="new-panel-id"]', form).value = '';
      $('[data-role="new-panel-name"]', form).value = '';
      return;
    }
    if (action === 'confirm-add-panel') {
      const idInput = $('[data-role="new-panel-id"]', form);
      const nameInput = $('[data-role="new-panel-name"]', form);
      const pid = idInput.value.trim();
      const pname = nameInput.value.trim() || pid;
      if (!pid) { toast('请填写面板 id', 'error'); idInput.focus(); return; }
      if (state.doc[v].panels[pid]) { toast(`面板 id「${pid}」已存在`, 'error'); return; }
      if (!/^[A-Za-z0-9_-]{1,40}$/.test(pid)) {
        toast('面板 id 只能包含字母、数字、下划线、连字符', 'error'); return;
      }
      state.doc[v].panels[pid] = { name: pname, bindings: [] };
      state.activePanel[v] = pid;
      form.classList.add('hidden');
      idInput.value = ''; nameInput.value = '';
      renderStartPanelOptions();
      renderVersion(v);
      renderKeyboard();
      markDirty();
      toast(`已添加${v === 'old' ? '旧版' : '新版'}面板「${pname}」`);
      return;
    }

    if (action === 'delete-panel') {
      const pid = state.activePanel[v];
      const p = state.doc[v].panels[pid];
      if (!p) return;
      if (Object.keys(state.doc[v].panels).length <= 1) {
        toast('每个版本至少保留一个面板', 'error');
        return;
      }
      if (!window.confirm(`确定删除${v === 'old' ? '旧版' : '新版'}面板「${p.name}」及其 ${p.bindings.length} 条命令？`)) return;
      delete state.doc[v].panels[pid];
      state.activePanel[v] = Object.keys(state.doc[v].panels)[0];
      if (state.startPanel === pid && !panelSummaries(state.doc).some((x) => x.id === pid)) {
        state.startPanel = panelSummaries(state.doc)[0]?.id || '';
        $('#startPanel').value = state.startPanel;
      }
      renderStartPanelOptions();
      renderVersion(v);
      renderKeyboard();
      markDirty();
      toast('面板已删除（保存后生效到服务器）');
    }
  });
}

/* ------------------------------------------------------------- search banner */

function stepLabel(step) {
  if (!step) return '—';
  if (step.kind === 'execute') return `「${step.command}」`;
  if (step.kind === 'wait') return '等待续键（本步无命令）';
  return '无动作';
}

function renderSearchBanner(result) {
  const banner = $('#searchBanner');
  if (!result.found) {
    banner.className = 'banner banner-miss';
    banner.innerHTML = `
      <span class="banner-icon">ℹ️</span>
      <div class="banner-body">
        <strong class="banner-title">从「${esc(result.start_panel_name || result.start_panel)}」面板出发，两版触发命令一致</strong>
        <span>${esc(result.message)}</span>
        <span class="hint">已枚举联合状态图：${result.searched_states} 个状态、${result.searched_edges} 条边；键集合 ${result.alphabet.length} 个键（${esc(result.key_scope)}）。</span>
      </div>`;
    return;
  }
  const divIdx = result.divergence_index;
  const badges = result.keys.map((k, i) =>
    `<kbd class="key ${i === divIdx ? 'hit' : ''}" title="第 ${i + 1} 键">${esc(k)}</kbd>`).join('');
  banner.className = 'banner banner-found';
  banner.innerHTML = `
    <span class="banner-icon">🎯</span>
    <div class="banner-body">
      <strong class="banner-title">找到最短差异按键串
        <span class="key-badges">${badges}</span>
        （${result.length} 键）
      </strong>
      <span class="verdict-line">第 <b>${divIdx + 1}</b> 键 <code>${esc(result.divergence_key)}</code> 处，两版在同一步触发不同命令：
        <span class="side-old">旧版 ${esc(stepLabel(result.old_step))}</span>
        ｜
        <span class="side-new">新版 ${esc(stepLabel(result.new_step))}</span>
      </span>
      <span class="hint">BFS 遍历 ${result.searched_states} 个联合状态、${result.searched_edges} 条边；红框键即差异发生的按键。下方已加载完整逐键轨迹并自动播放。</span>
      <div class="banner-actions">
        <button class="btn btn-small btn-primary" type="button" id="btnReplayFound">▶ 重新逐键播放</button>
        <button class="btn btn-small" type="button" id="btnCopyAnswer">复制按键串</button>
      </div>
    </div>`;
  $('#btnReplayFound', banner).addEventListener('click', () => {
    loadReplayResult(state.search.trace, { reveal: 0, autoplay: true });
    $('.replay-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  $('#btnCopyAnswer', banner).addEventListener('click', () => copyText(result.key_text));
}

/* ------------------------------------------------------------- replay */

function renderChips() {
  const el = $('#sequenceChips');
  if (!state.sequence.length) {
    el.innerHTML = `<span class="chips-empty">按键串为空 —— 点击下方键位或输入后添加</span>`;
    return;
  }
  el.innerHTML = state.sequence.map((k, i) => `
    <span class="chip-token"><kbd>${esc(k)}</kbd>
      <button type="button" data-remove-idx="${i}" title="移除该键" aria-label="移除第 ${i + 1} 键">×</button>
    </span>`).join('');
}

function renderKeyboard() {
  const alphabet = state.doc ? collectAlphabet(state.doc) : [];
  $('#keyboard').innerHTML = alphabet.map((k) =>
    `<button type="button" class="key-btn" data-key="${esc(k)}" title="追加键 ${esc(k)} 并立即重放">${esc(k)}</button>`).join('');
}

function renderSide(v) {
  const side = $(`.replay-side[data-version="${v}"]`);
  const trace = state.replay ? state.replay[v] : null;
  const shown = state.reveal;
  const panelEl = $('[data-role="current-panel"]', side);
  const pendWrap = $('[data-role="pending"]', side);
  const pendKey = $('b', pendWrap);
  const cmdEl = $('[data-role="current-command"]', side);
  const logEl = $('[data-role="log"]', side);
  const wrap = $('.log-wrap', side);

  if (!trace || shown === 0) {
    const startPid = state.replay ? state.replay.start_panel : state.startPanel;
    panelEl.textContent = panelName(v, startPid) || startPid;
    pendWrap.classList.add('hidden');
    pendKey.textContent = '';
    cmdEl.className = 'current-command';
    cmdEl.innerHTML = `<span class="cmd-placeholder">${state.replay ? '已加载按键串，点击「下一步」或「自动播放」开始逐键重放' : '尚未开始重放'}</span>`;
    logEl.innerHTML = '';
    return;
  }

  const idx = shown - 1;
  const step = trace.steps[idx];
  panelEl.textContent = `${panelName(v, step.panel_after)}（${esc(step.panel_after)}）`;
  if (step.pending_after) {
    pendWrap.classList.remove('hidden');
    pendKey.textContent = step.pending_after;
  } else {
    pendWrap.classList.add('hidden');
    pendKey.textContent = '';
  }

  const cmp = state.replay.comparison[idx];
  const diffTag = cmp?.divergent ? '<span class="diff-marker">命令差异</span>' : '';
  cmdEl.className = `current-command cmd-${step.kind === 'execute' ? `execute-${v}` : step.kind}`;
  const mainText = step.kind === 'execute'
    ? esc(step.command)
    : step.kind === 'wait' ? `等待续键 ${esc(step.pending_after)} …` : '本步无动作';
  cmdEl.innerHTML = `<span class="cmd-kind-tag kind-${step.kind}">${KIND_LABEL[step.kind]}</span><span>${mainText}</span>${diffTag}`;

  logEl.innerHTML = trace.steps.slice(0, shown).map((s, i) => {
    const c = state.replay.comparison[i];
    const latest = i === shown - 1;
    const rowCls = [latest ? 'row-latest' : '', c?.divergent ? 'row-divergent' : ''].join(' ');
    const cmdCell = s.kind === 'execute' ? esc(s.command)
      : s.kind === 'wait' ? `等待续键「${esc(s.pending_after)}」` : '无动作';
    return `
    <tr class="${rowCls}">
      <td class="idx">${i + 1}</td>
      <td class="key-cell"><kbd>${esc(s.key)}</kbd></td>
      <td><span class="cmd-kind-tag kind-${s.kind}">${KIND_LABEL[s.kind]}</span></td>
      <td class="cmd-cell">${cmdCell}${c?.divergent ? '<span class="diff-marker">差异</span>' : ''}
        <span class="note" title="${esc(s.note)}">${esc(s.note)}</span>
      </td>
      <td class="seq-cell">${s.matched_keys ? esc(formatKeys(s.matched_keys)) : '—'}</td>
      <td class="panel-cell">${esc(panelName(v, s.panel_after))}</td>
    </tr>`;
  }).join('');
  wrap.scrollTop = wrap.scrollHeight;
}

function updatePlayer() {
  const n = state.replay ? state.replay.keys.length : 0;
  $('#stepCounter').textContent = `${state.reveal} / ${n}`;
  const scrub = $('#stepScrub');
  scrub.max = n;
  scrub.value = state.reveal;
  $('#btnNextStep').disabled = !state.replay || state.reveal >= n;
  $('#btnPrevStep').disabled = !state.replay || state.reveal <= 0;
  $('#btnPlay').textContent = state.playing ? '⏸ 暂停' : '▶ 自动播放';
}

function renderReplay() {
  renderSide('old');
  renderSide('new');
  updatePlayer();
}

function stopPlay() {
  state.playing = false;
  clearInterval(state.playTimer);
  state.playTimer = null;
  updatePlayer();
}

function startPlay() {
  if (!state.replay) return;
  if (state.reveal >= state.replay.keys.length) state.reveal = 0;
  state.playing = true;
  updatePlayer();
  clearInterval(state.playTimer);
  state.playTimer = setInterval(() => {
    const n = state.replay.keys.length;
    if (state.reveal >= n) { stopPlay(); return; }
    state.reveal += 1;
    renderReplay();
  }, 900);
}

function loadReplayResult(trace, { reveal = 0, autoplay = false } = {}) {
  state.replayReqId += 1; // 使任何在途请求失效
  stopPlay();
  state.replay = trace;
  state.reveal = Math.max(0, Math.min(reveal, trace.keys.length));
  renderReplay();
  if (autoplay) startPlay();
}

async function reloadReplay(keys, { reveal = 0, autoplay = false } = {}) {
  const myId = ++state.replayReqId;
  stopPlay();
  if (!keys.length) {
    state.replay = null;
    state.reveal = 0;
    renderReplay();
    return;
  }
  try {
    const res = await api('/api/replay', {
      method: 'POST',
      body: JSON.stringify({
        document: buildPayload(),
        start_panel: state.startPanel,
        keys,
        compare_target: $('#compareTarget').checked,
      }),
    });
    if (myId !== state.replayReqId) return;
    state.replay = res.result;
    state.reveal = Math.max(0, Math.min(reveal, keys.length));
    renderReplay();
    if (autoplay) startPlay();
  } catch (e) {
    if (myId === state.replayReqId) toast(e.message, 'error');
  }
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('已复制：' + text);
  } catch (_) {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); toast('已复制：' + text); }
    catch { toast('复制失败，请手动选择', 'error'); }
    ta.remove();
  }
}

/* ------------------------------------------------------------- search action */

async function runSearch() {
  const payload = buildPayload();
  const errs = clientErrors(payload);
  if (errs.length) { showValidation(errs); return; }
  hideValidation();
  state.startPanel = $('#startPanel').value;
  const btn = $('#btnSearch');
  btn.disabled = true;
  btn.textContent = '搜索中…';
  try {
    const res = await api('/api/search', {
      method: 'POST',
      body: JSON.stringify({
        document: payload,
        start_panel: state.startPanel,
        compare_target: $('#compareTarget').checked,
        key_scope: 'union',
      }),
    });
    state.search = res.result;
    renderSearchBanner(state.search);
    if (state.search.found) {
      state.sequence = state.search.keys.slice();
      $('#keyTextInput').value = state.search.key_text;
      renderChips();
      renderKeyboard();
      loadReplayResult(state.search.trace, { reveal: 0, autoplay: true });
      $('.result-section').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } else {
      state.sequence = [];
      renderChips();
      state.replay = null;
      state.reveal = 0;
      renderReplay();
    }
  } catch (e) {
    showValidation([e.message]);
  } finally {
    btn.disabled = false;
    btn.textContent = '🔍 查找最短差异按键串';
  }
}

/* ------------------------------------------------------------- static wiring */

function wireStatic() {
  $('#btnSave').addEventListener('click', async () => {
    const payload = buildPayload();
    const errs = clientErrors(payload);
    if (errs.length) { showValidation(errs); return; }
    hideValidation();
    setStatus('正在保存…', '');
    try {
      const res = await api('/api/document', { method: 'PUT', body: JSON.stringify({ document: payload }) });
      state.doc = res.document;
      state.dirty = false;
      renderAll();
      setStatus(`✓ 已保存到服务器 ${new Date().toLocaleTimeString()}`, 'saved');
      toast('键表已保存');
    } catch (e) {
      showValidation([e.message]);
      setStatus('保存失败', 'dirty');
    }
  });

  $('#btnReset').addEventListener('click', async () => {
    if (!window.confirm('恢复为内置示例键表？当前编辑内容（含已保存的修改）将被覆盖。')) return;
    try {
      const res = await api('/api/document/reset', { method: 'POST' });
      state.doc = res.document;
      state.dirty = false;
      state.search = null;
      state.sequence = [];
      state.startPanel = state.doc.old.panels.edit ? 'edit' : panelSummaries(state.doc)[0].id;
      state.activePanel = {
        old: state.doc.old.panels.edit ? 'edit' : Object.keys(state.doc.old.panels)[0],
        new: state.doc.new.panels.edit ? 'edit' : Object.keys(state.doc.new.panels)[0],
      };
      stopPlay();
      renderSearchIdle();
      renderAll();
      setStatus('已恢复内置示例数据', 'saved');
      toast('已恢复示例键表');
    } catch (e) { toast(e.message, 'error'); }
  });

  $('#btnSearch').addEventListener('click', runSearch);

  $('#startPanel').addEventListener('change', () => {
    state.startPanel = $('#startPanel').value;
    if (state.sequence.length) reloadReplay(state.sequence.slice(), { reveal: 0 });
    else renderReplay();
  });

  $('#compareTarget').addEventListener('change', () => {
    if (state.sequence.length) {
      reloadReplay(state.sequence.slice(), { reveal: state.sequence.length });
    }
  });

  $('#btnAddTextKey').addEventListener('click', addTextFromInput);
  $('#keyTextInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); addTextFromInput(); }
  });
  $('#btnClearSeq').addEventListener('click', () => {
    state.sequence = [];
    renderChips();
    stopPlay();
    state.replay = null;
    state.reveal = 0;
    renderReplay();
  });
  $('#btnCopySeq').addEventListener('click', () => {
    if (!state.sequence.length) { toast('按键串为空', 'error'); return; }
    copyText(formatKeys(state.sequence));
  });

  $('#sequenceChips').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-remove-idx]');
    if (!btn) return;
    const idx = Number(btn.dataset.removeIdx);
    state.sequence.splice(idx, 1);
    renderChips();
    if (!state.sequence.length) {
      stopPlay(); state.replay = null; state.reveal = 0; renderReplay();
    } else {
      reloadReplay(state.sequence.slice(), { reveal: state.sequence.length });
    }
  });

  $('#keyboard').addEventListener('click', (e) => {
    const btn = e.target.closest('.key-btn');
    if (!btn) return;
    state.sequence.push(btn.dataset.key);
    renderChips();
    reloadReplay(state.sequence.slice(), { reveal: state.sequence.length });
  });

  $$('.chip-btn[data-seq]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const tokens = parseKeyText(btn.dataset.seq, collectAlphabet(state.doc));
      if (!tokens.length) return;
      state.sequence = tokens;
      $('#keyTextInput').value = btn.dataset.seq;
      renderChips();
      reloadReplay(tokens, { reveal: 0, autoplay: true });
      $('.replay-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  });

  $('#btnNextStep').addEventListener('click', () => {
    if (!state.replay) return;
    if (state.reveal < state.replay.keys.length) { state.reveal += 1; renderReplay(); }
  });
  $('#btnPrevStep').addEventListener('click', () => {
    if (state.replay && state.reveal > 0) { state.reveal -= 1; renderReplay(); }
  });
  $('#btnResetStep').addEventListener('click', () => { stopPlay(); state.reveal = 0; renderReplay(); });
  $('#btnPlay').addEventListener('click', () => {
    if (state.playing) stopPlay(); else startPlay();
  });
  $('#stepScrub').addEventListener('input', (e) => {
    // 必须先读取新位置：stopPlay()/renderReplay() 里的 updatePlayer 会回写 scrub.value
    const value = Number(e.target.value);
    stopPlay();
    state.reveal = value;
    renderReplay();
  });
}

function addTextFromInput() {
  const text = $('#keyTextInput').value;
  const tokens = parseKeyText(text, collectAlphabet(state.doc));
  if (!tokens.length) { toast('请输入至少一个键', 'error'); return; }
  state.sequence.push(...tokens);
  $('#keyTextInput').value = '';
  renderChips();
  reloadReplay(state.sequence.slice(), { reveal: 0, autoplay: true });
}

function renderSearchIdle() {
  const banner = $('#searchBanner');
  banner.className = 'banner banner-idle';
  banner.innerHTML = `
    <span class="banner-icon">🧭</span>
    <div class="banner-body">
      <strong>尚未搜索</strong>
      <span>选择起始面板后，点击「查找最短差异按键串」。搜索使用两版键表中出现过的全部键，在联合状态空间上做 BFS。</span>
    </div>`;
}

function renderAll() {
  renderStartPanelOptions();
  renderVersion('old');
  renderVersion('new');
  renderKeyboard();
  renderChips();
  renderReplay();
}

/* ------------------------------------------------------------------ init */

wireVersionCard('old');
wireVersionCard('new');
wireStatic();

(async function init() {
  try {
    const data = await api('/api/document');
    state.doc = data.document;
    const summaries = panelSummaries(state.doc);
    state.startPanel = summaries.some((p) => p.id === 'edit') ? 'edit' : (summaries[0]?.id || '');
    state.activePanel = {
      old: state.doc.old.panels.edit ? 'edit' : Object.keys(state.doc.old.panels)[0],
      new: state.doc.new.panels.edit ? 'edit' : Object.keys(state.doc.new.panels)[0],
    };
    renderAll();
    setStatus('已加载内置示例键表，可直接点击「查找最短差异按键串」演示', 'saved');
  } catch (e) {
    showValidation(['无法加载键表：' + e.message]);
  }
})();
