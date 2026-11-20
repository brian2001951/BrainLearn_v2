/* ==========================================================================
   BrainLearn core — API, UI primitives, formatters, EEG hub
   전역 네임스페이스: window.BL
   ========================================================================== */
(function () {
  'use strict';

  const BL = (window.BL = window.BL || {});

  /* ---------------------------------------------------------------- utils */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  BL.$ = $;
  BL.$$ = $$;

  BL.esc = (v) =>
    String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  BL.icon = (name, cls = '') => `<svg class="ic ${cls}"><use href="#i-${name}"/></svg>`;

  BL.qs = (name) => new URLSearchParams(location.search).get(name);

  BL.debounce = (fn, ms = 250) => {
    let t;
    return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
  };

  BL.clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  /* ------------------------------------------------------------------ API */
  class ApiError extends Error {
    constructor(status, body) {
      super((body && body.msg) || `요청 실패 (${status})`);
      this.status = status;
      this.code = body && body.error;
      this.body = body || {};
    }
  }
  BL.ApiError = ApiError;

  /**
   * BL.api('/api/sessions', { query: {limit: 5} })
   * BL.api('/api/session/end', { method: 'POST', body: {...} })
   */
  BL.api = async function (path, opts = {}) {
    const { method = 'GET', body, query, silent401 = false } = opts;
    let url = path;
    if (query) {
      const q = new URLSearchParams();
      Object.entries(query).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, v); });
      const s = q.toString();
      if (s) url += (url.includes('?') ? '&' : '?') + s;
    }
    const init = { method, headers: { Accept: 'application/json' }, credentials: 'same-origin' };
    if (body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(url, init);
    } catch (e) {
      throw new ApiError(0, { error: 'network', msg: '서버에 연결할 수 없습니다. 네트워크를 확인하세요.' });
    }
    let data = null;
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) data = await res.json().catch(() => null);
    if (res.status === 401 && !silent401) {
      location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
      throw new ApiError(401, data);
    }
    if (!res.ok) throw new ApiError(res.status, data);
    return data;
  };

  /* --------------------------------------------------------------- toasts */
  BL.toast = function (msg, type = 'info', ms = 3200) {
    let box = $('.toasts');
    if (!box) {
      box = document.createElement('div');
      box.className = 'toasts';
      box.setAttribute('role', 'status');
      box.setAttribute('aria-live', 'polite');
      document.body.appendChild(box);
    }
    const iconName = { success: 'check-circle', error: 'alert', warn: 'alert', info: 'info' }[type] || 'info';
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.innerHTML = `${BL.icon(iconName)}<span>${BL.esc(msg)}</span>`;
    box.appendChild(el);
    setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 220); }, ms);
  };

  BL.handleError = function (err, fallback = '문제가 발생했습니다') {
    console.error(err);
    if (err && err.status === 401) return;
    BL.toast((err && err.message) || fallback, 'error', 4200);
  };

  /* ---------------------------------------------------------------- modal */
  BL.modal = {
    open(id) {
      const el = document.getElementById(id);
      if (!el) return;
      el.classList.add('open');
      document.body.style.overflow = 'hidden';
      const f = el.querySelector('[autofocus], input:not([type=hidden]), .btn.primary');
      if (f) setTimeout(() => f.focus(), 60);
    },
    close(id) {
      const el = document.getElementById(id);
      if (!el) return;
      el.classList.remove('open');
      if (!$('.modal-bg.open')) document.body.style.overflow = '';
    },
  };
  document.addEventListener('click', (e) => {
    const bg = e.target.classList && e.target.classList.contains('modal-bg') ? e.target : null;
    if (bg && !bg.dataset.static) BL.modal.close(bg.id);
    const closer = e.target.closest && e.target.closest('[data-close]');
    if (closer) BL.modal.close(closer.closest('.modal-bg').id);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    const open = $$('.modal-bg.open').pop();
    if (open && !open.dataset.static) BL.modal.close(open.id);
  });

  /** 확인 다이얼로그 — Promise<boolean> */
  BL.confirm = function ({ title, message = '', confirmText = '확인', cancelText = '취소', danger = false }) {
    return new Promise((resolve) => {
      const id = 'bl-confirm-' + Date.now();
      const wrap = document.createElement('div');
      wrap.className = 'modal-bg';
      wrap.id = id;
      wrap.dataset.static = '1';   // 닫기는 아래 done()으로만 — 전역 Esc/배경 클릭이 Promise를 남겨두지 않게
      wrap.innerHTML = `
        <div class="modal" role="alertdialog" aria-modal="true" aria-labelledby="${id}-t">
          <div class="modal-head"><h3 id="${id}-t">${BL.esc(title)}</h3>${message ? `<p>${BL.esc(message)}</p>` : ''}</div>
          <div class="modal-foot" style="padding-top:20px">
            <button class="btn" data-a="no">${BL.esc(cancelText)}</button>
            <button class="btn ${danger ? 'danger' : 'primary'}" data-a="yes">${BL.esc(confirmText)}</button>
          </div>
        </div>`;
      document.body.appendChild(wrap);
      let settled = false;
      const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); done(false); } };
      const done = (v) => {
        if (settled) return; settled = true;
        document.removeEventListener('keydown', onKey, true);
        BL.modal.close(id); setTimeout(() => wrap.remove(), 200); resolve(v);
      };
      document.addEventListener('keydown', onKey, true);
      wrap.addEventListener('click', (e) => {
        const a = e.target.closest('[data-a]');
        if (a) done(a.dataset.a === 'yes');
        else if (e.target === wrap) done(false);
      });
      BL.modal.open(id);
      setTimeout(() => wrap.querySelector('[data-a=yes]').focus(), 50);
    });
  };

  /** 버튼 로딩 상태 토글 */
  /**
   * 문항 번호 입력 파싱: "3, 7, 12-14" · "12 - 14" · "12~14" · "12–14"
   * @returns {{nums: number[], bad: string[]}} bad = 해석하지 못한 조각 (1~500 밖 포함)
   */
  BL.parseQuestions = function (text) {
    const set = new Set(), bad = [];
    String(text || '').replace(/\s*[-~–—]\s*/g, '-').split(/[,，\s]+/).filter(Boolean).forEach((tok) => {
      const m = tok.match(/^(\d{1,3})(?:-(\d{1,3}))?$/);
      if (!m) { bad.push(tok); return; }
      const a = +m[1], b = m[2] ? +m[2] : a, lo = Math.min(a, b), hi = Math.max(a, b);
      if (lo < 1 || hi > 500) { bad.push(tok); return; }
      for (let i = lo; i <= hi; i++) set.add(i);
    });
    return { nums: [...set].sort((x, y) => x - y), bad };
  };

  BL.busy = function (btn, on, label) {
    if (!btn) return;
    if (on) {
      if (btn.dataset.busy === '1') return;   // 두 번 호출돼도 원래 라벨을 잃지 않게
      btn.dataset.busy = '1';
      btn.dataset.label = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = `<span class="spinner"></span>${label ? `<span>${BL.esc(label)}</span>` : ''}`;
    } else {
      btn.disabled = false;
      if (btn.dataset.busy === '1' && btn.dataset.label) btn.innerHTML = btn.dataset.label;
      delete btn.dataset.busy;
    }
  };

  /* ----------------------------------------------------------- domain meta */
  BL.STATE = {
    focus:   { label: '집중', emoji: '🔥', color: '#16A34A', soft: '#ECFDF3', desc: '고난도 문제 도전 타이밍' },
    relax:   { label: '이완', emoji: '😌', color: '#0284C7', soft: '#F0F9FF', desc: '중급 문제로 리듬 유지' },
    drowsy:  { label: '졸음', emoji: '😴', color: '#D97706', soft: '#FFFBEB', desc: '짧은 휴식 후 재시작 권장' },
    unknown: { label: '측정 대기', emoji: '😶', color: '#94A3B8', soft: '#F1F5F9', desc: '헤드셋 착용 상태를 확인하세요' },
  };
  BL.state = (s) => BL.STATE[s] || BL.STATE.unknown;

  BL.RATING = {
    good: { label: '집중 잘 됐어요', short: '집중됨', emoji: '😊', color: '#16A34A' },
    soso: { label: '보통이었어요', short: '보통', emoji: '😐', color: '#0284C7' },
    bad:  { label: '집중이 안 됐어요', short: '집중 안 됨', emoji: '😴', color: '#D97706' },
  };
  BL.rating = (r) => BL.RATING[r] || null;

  BL.LEVEL = { 1: '기초', 2: '중급', 3: '심화', 4: '고난도' };
  BL.levelTag = (d) => (d ? `<span class="tag lv-${d}">${BL.LEVEL[d] || '중급'}</span>` : '');
  BL.stateTag = (s) => `<span class="tag st-${s || 'unknown'}">${BL.state(s).label}</span>`;

  BL.CATEGORY_ICON = { 본문학습: 'book', 최다빈출: 'target', 최다오답: 'alert', 최상위: 'award', 예상문제: 'pen' };
  BL.CATEGORY_TINT = { 본문학습: 'tint-green', 최다빈출: 'tint-sky', 최다오답: 'tint-amber', 최상위: 'tint-red', 예상문제: 'tint-violet' };

  /** 오답률 색상 톤 (낮을수록 좋음) */
  BL.wrongTone = (rate) => (rate == null ? 'var(--text-4)' : rate <= 15 ? 'var(--success)' : rate <= 30 ? 'var(--warning)' : 'var(--wrong)');
  BL.attTone = (a) => (a == null ? 'var(--text-4)' : a >= 65 ? 'var(--focus)' : a >= 45 ? 'var(--relax)' : 'var(--drowsy)');

  /* ------------------------------------------------------------ formatters */
  const WD = ['일', '월', '화', '수', '목', '금', '토'];
  const toDate = (v) => (v instanceof Date ? v : typeof v === 'number' ? new Date(v * 1000) : new Date(String(v).replace(' ', 'T')));
  const pad = (n) => String(n).padStart(2, '0');

  BL.fmt = {
    num: (v, d = 0) => (v == null || isNaN(v) ? '—' : Number(v).toLocaleString('ko-KR', { maximumFractionDigits: d, minimumFractionDigits: d })),
    pct: (v, d = 0) => (v == null || isNaN(v) ? '—' : `${Number(v).toFixed(d)}%`),
    /** 초 → 12:05 / 1:02:05 */
    clock(sec) {
      sec = Math.max(0, Math.floor(sec || 0));
      const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
      return h ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
    },
    /** 분 → 3시간 12분 / 45분 */
    minutes(min) {
      if (min == null) return '—';
      if (min > 0 && min < 1) return '1분 미만';
      min = Math.round(min);
      const h = Math.floor(min / 60), m = min % 60;
      if (!h) return `${m}분`;
      return m ? `${h}시간 ${m}분` : `${h}시간`;
    },
    /** 초 → 35분 / 1시간 5분 */
    duration(sec) { return BL.fmt.minutes((sec || 0) / 60); },
    date(v) { const d = toDate(v); return `${d.getMonth() + 1}월 ${d.getDate()}일 (${WD[d.getDay()]})`; },
    dateShort(v) { const d = toDate(v); return `${d.getMonth() + 1}/${d.getDate()}`; },
    time(v) { const d = toDate(v); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; },
    datetime(v) { const d = toDate(v); return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`; },
    full(v) { const d = toDate(v); return `${d.getFullYear()}년 ${d.getMonth() + 1}월 ${d.getDate()}일 (${WD[d.getDay()]}) ${pad(d.getHours())}:${pad(d.getMinutes())}`; },
    relative(v) {
      const d = toDate(v), diff = (Date.now() - d.getTime()) / 1000;
      if (diff < 60) return '방금 전';
      if (diff < 3600) return `${Math.floor(diff / 60)}분 전`;
      if (diff < 86400) return `${Math.floor(diff / 3600)}시간 전`;
      if (diff < 86400 * 7) return `${Math.floor(diff / 86400)}일 전`;
      return BL.fmt.dateShort(d);
    },
    weekday: (v) => WD[toDate(v).getDay()],
  };

  /* ------------------------------------------------------------ EEG hub */
  const listeners = new Set();
  BL.eeg = {
    last: null,
    socket: null,
    on(fn) { listeners.add(fn); if (this.last) fn(this.last); return () => listeners.delete(fn); },
    /** 신호 품질 0~4 단계 */
    quality(frame) {
      if (!frame || !frame.connected) return 0;
      const p = frame.poorSignalLevel;
      if (p >= 200) return 0;
      if (p >= 50) return 1;
      if (p >= 26) return 2;
      if (p > 0) return 3;
      return 4;
    },
    isLive(frame) { return !!(frame && frame.connected && frame.poorSignalLevel < 50); },
  };

  function emitFrame(frame) {
    BL.eeg.last = frame;
    listeners.forEach((fn) => { try { fn(frame); } catch (e) { console.error(e); } });
  }

  function initSocket() {
    if (typeof io === 'undefined') return;
    const socket = io({ transports: ['websocket', 'polling'] });
    BL.eeg.socket = socket;
    socket.on('eeg_data', emitFrame);
    socket.on('disconnect', () => emitFrame({ ...(BL.eeg.last || {}), connected: false, poorSignalLevel: 200 }));
    socket.on('model_updated', (d) => {
      if (BL.me && d.user_id === BL.me.user_id) {
        BL.toast(`개인화 모델이 업데이트됐어요 (검증 정확도 ${BL.fmt.pct(d.cv_accuracy, 1)})`, 'success', 5000);
        document.dispatchEvent(new CustomEvent('bl:model-updated', { detail: d }));
      }
    });
    // 소켓 연결 전에도 즉시 표시
    BL.api('/api/eeg', { silent401: true }).then(emitFrame).catch(() => {});
  }

  /* ------------------------------------------------------------ app shell */
  function renderPill(frame) {
    const pill = $('#eeg-pill');
    if (!pill) return;
    const q = BL.eeg.quality(frame);
    const rec = frame && frame.sessionId;
    pill.className = 'eeg-pill';
    let txt = '장비 대기';
    if (frame && frame.connected && q >= 3) { pill.classList.add(rec ? 'recording' : 'on'); txt = rec ? '기록 중' : 'EEG 연결됨'; }
    else if (frame && frame.connected && q >= 1) { pill.classList.add('weak'); txt = '신호 약함'; }
    else if (frame && frame.connected) { txt = '착용 확인 필요'; }
    pill.innerHTML = `<span class="dot"></span><span class="txt">${txt}</span>`;
    pill.title = frame && frame.connected ? `신호 품질 ${q}/4 · poorSignal ${frame.poorSignalLevel}` : 'ThinkGear Connector 연결 대기 중';
  }

  async function initShell() {
    // 사이드바 (모바일)
    const burger = $('.nav-burger');
    if (burger) burger.addEventListener('click', () => document.body.classList.toggle('side-open'));
    const backdrop = $('.side-backdrop');
    if (backdrop) backdrop.addEventListener('click', () => document.body.classList.remove('side-open'));

    // 유저 메뉴
    const av = $('#avatar-btn');
    const dd = $('#user-dd');
    if (av && dd) {
      av.addEventListener('click', (e) => { e.stopPropagation(); dd.classList.toggle('open'); });
      document.addEventListener('click', (e) => { if (!dd.contains(e.target)) dd.classList.remove('open'); });
    }

    BL.eeg.on(renderPill);
    initSocket();

    // 현재 유저
    try {
      BL.me = await BL.api('/api/me');
      BL.me.display = BL.me.display_name || BL.me.username;
      const sub = [BL.me.school, BL.me.grade ? `${BL.me.grade}학년` : null].filter(Boolean).join(' · ') || `@${BL.me.username}`;
      $$('[data-me=initial]').forEach((el) => (el.textContent = (BL.me.display || '?').slice(0, 1)));
      $$('[data-me=name]').forEach((el) => (el.textContent = BL.me.username));
      $$('[data-me=display]').forEach((el) => (el.textContent = BL.me.display));
      $$('[data-me=sub]').forEach((el) => (el.textContent = sub));
      document.dispatchEvent(new CustomEvent('bl:me', { detail: BL.me }));
    } catch (e) { /* 401은 api()가 리다이렉트 */ }

    BL.refreshWrongBadge();
  }

  BL.refreshWrongBadge = async function () {
    const badge = $('#wrong-badge');
    if (!badge) return;
    try {
      const d = await BL.api('/api/wrongnote', { query: { status: 'open' } });
      const n = d.counts ? d.counts.open : (d.items || []).length;
      badge.textContent = n > 99 ? '99+' : n;
      badge.classList.toggle('hidden', !n);
    } catch (e) { /* ignore */ }
  };

  /** 유저 정보가 준비되면 실행 */
  BL.whenMe = (fn) => (BL.me ? fn(BL.me) : document.addEventListener('bl:me', (e) => fn(e.detail), { once: true }));

  /* ------------------------------------------------------- shared renders */
  /** 자료 행 HTML */
  BL.materialRow = function (m, opts = {}) {
    const icon = BL.CATEGORY_ICON[m.category] || 'file';
    const tint = BL.CATEGORY_TINT[m.category] || 'tint-blue';
    const sub = opts.sub != null ? opts.sub : [m.category, m.question_count ? `${m.question_count}문항` : null].filter(Boolean).join(' · ');
    return `<div class="material-item" data-mid="${m.material_id}" tabindex="0" role="button">
      <div class="mi-icon ${tint}">${BL.icon(icon, 'sm')}</div>
      <div class="mi-body">
        <div class="mi-title" title="${BL.esc(m.title)}">${BL.esc(m.title)}</div>
        <div class="mi-meta">${BL.esc(sub)}</div>
      </div>
      ${opts.right != null ? opts.right : BL.levelTag(m.difficulty)}
    </div>`;
  };

  /** 성적 칩: 16/20 · 오답률 20% */
  BL.scoreChip = function (score) {
    if (!score) return '<span class="subtle" style="font-size:12px">미입력</span>';
    return `<span class="num" style="font-weight:700">${score.correct_count}/${score.total_count}</span>
      <span class="num" style="font-size:12px;font-weight:700;color:${BL.wrongTone(score.wrong_rate)}">오답 ${BL.fmt.pct(score.wrong_rate)}</span>`;
  };

  /** 상태 배열 → 연속 구간 배경 밴드 (BLChart.line bands용) */
  BL.stateBands = function (states, include = ['focus', 'relax', 'drowsy']) {
    const out = [];
    let start = 0;
    for (let i = 1; i <= states.length; i++) {
      if (i === states.length || states[i] !== states[start]) {
        const st = states[start];
        if (include.includes(st)) out.push({ from: start, to: i - 1, color: BL.state(st).color, opacity: 0.12 });
        start = i;
      }
    }
    return out;
  };

  /** 뇌파 대역 메타 + 로그 스케일 막대 퍼센트 (원시 파워는 10^3~10^6 범위) */
  BL.BANDS = [
    { key: 'delta', label: 'δ Delta', color: '#94A3B8' },
    { key: 'theta', label: 'θ Theta', color: '#8B5CF6' },
    { key: 'lowAlpha', label: 'α Low', color: '#60A5FA' },
    { key: 'highAlpha', label: 'α High', color: '#2563EB' },
    { key: 'lowBeta', label: 'β Low', color: '#4ADE80' },
    { key: 'highBeta', label: 'β High', color: '#16A34A' },
    { key: 'lowGamma', label: 'γ Low', color: '#F59E0B' },
    { key: 'highGamma', label: 'γ High', color: '#D97706' },
  ];
  BL.bandPct = (v) => (v > 0 ? BL.clamp(Math.round(((Math.log10(v) - 2.5) / (6.5 - 2.5)) * 100), 2, 100) : 0);

  /** 뇌파 대역 막대 HTML (id prefix로 업데이트) */
  BL.bandBarsHTML = (prefix, keys) =>
    BL.BANDS.filter((b) => !keys || keys.includes(b.key)).map((b) =>
      `<div class="meter-row"><span class="lbl">${b.label}</span><div class="meter thin"><i id="${prefix}-${b.key}" style="width:0;background:${b.color}"></i></div><span class="val" id="${prefix}-${b.key}-v">0</span></div>`).join('');
  BL.updateBandBars = function (prefix, power) {
    BL.BANDS.forEach((b) => {
      const bar = document.getElementById(`${prefix}-${b.key}`);
      if (!bar) return;
      const pct = BL.bandPct((power || {})[b.key] || 0);
      bar.style.width = pct + '%';
      const v = document.getElementById(`${prefix}-${b.key}-v`);
      if (v) v.textContent = pct;
    });
  };

  /** 신호 품질 아이콘 (4칸) */
  BL.signalHTML = (q) =>
    `<span class="sig" title="신호 품질 ${q}/4" style="display:inline-flex;gap:2px;align-items:flex-end;height:14px">${[1, 2, 3, 4]
      .map((i) => `<i style="width:4px;height:${3 + i * 2.5}px;border-radius:1px;background:${i <= q ? (q >= 3 ? 'var(--focus)' : q === 2 ? 'var(--drowsy)' : 'var(--danger)') : 'var(--line)'}"></i>`).join('')}</span>`;

  BL.emptyHTML = (icon, title, desc = '', action = '') =>
    `<div class="empty">${BL.icon(icon)}<b>${BL.esc(title)}</b>${desc ? `<span>${BL.esc(desc)}</span>` : ''}${action}</div>`;

  /* ---------------------------------------------------------------- boot */
  document.addEventListener('DOMContentLoaded', () => {
    if (document.body.dataset.shell === 'app') initShell();
  });
})();
