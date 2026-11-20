(function () {
  'use strict';
  const { $, $$, esc, fmt } = BL;

  const SCORED_CATEGORIES = ['최다빈출', '최다오답', '최상위', '예상문제'];
  const ZOOMS = [50, 67, 80, 100, 125, 150, 200];
  const DROWSY_ALERT_SEC = 90;

  const S = {
    materials: [], categories: [], wrongByMat: {},
    cat: '', q: '',
    current: null,          // 선택된 자료 (null = 자유 학습)
    sess: null,             // { id, materialId, startMs }
    zoom: null,
    att: { sum: 0, n: 0 }, counts: { focus: 0, relax: 0, drowsy: 0 }, seq: [],
    spark: [],
    drowsySec: 0, drowsyMuteUntil: 0,
    lastMsg: null,
  };

  /* ---------------------------------------------------------------- 자료 */
  async function loadMaterials() {
    try {
      const [d, w] = await Promise.all([
        BL.api('/api/materials'),
        BL.api('/api/wrongnote', { query: { status: 'open' } }).catch(() => ({ items: [] })),
      ]);
      S.materials = d.items;
      S.categories = d.categories;
      (w.items || []).forEach((x) => { if (x.material) S.wrongByMat[x.material.material_id] = (S.wrongByMat[x.material.material_id] || 0) + 1; });
      renderChips();
      renderList();
    } catch (e) {
      $('#mat-list').innerHTML = BL.emptyHTML('alert', '자료를 불러오지 못했어요', e.message);
    }
  }

  function renderChips() {
    const chips = [{ name: '', label: '전체', count: S.materials.length }, ...S.categories.map((c) => ({ name: c.name, label: c.name, count: c.count }))];
    $('#cat-chips').innerHTML = chips.map((c) => `<button type="button" class="chip ${S.cat === c.name ? 'on' : ''}" data-cat="${esc(c.name)}">${esc(c.label)} <span class="count">${c.count}</span></button>`).join('');
    $$('#cat-chips .chip').forEach((b) => b.addEventListener('click', () => { S.cat = b.dataset.cat; renderChips(); renderList(); }));
  }

  function renderList() {
    const q = S.q.toLowerCase();
    const list = S.materials.filter((m) => (!S.cat || m.category === S.cat) && (!q || m.title.toLowerCase().includes(q) || m.category.includes(q)));
    $('#mat-count').textContent = `${list.length}개`;
    if (!list.length) { $('#mat-list').innerHTML = BL.emptyHTML('search', '검색 결과가 없어요'); return; }
    const groups = {};
    list.forEach((m) => (groups[m.category] = groups[m.category] || []).push(m));
    const order = S.categories.map((c) => c.name).filter((c) => groups[c]);
    const lockOthers = !!S.sess;
    $('#mat-list').innerHTML = order.map((cat) => `
      <div class="s-group"><span>${esc(cat)}</span><span>${BL.LEVEL[groups[cat][0].difficulty] || ''}</span></div>
      ${groups[cat].map((m) => {
        const wrong = S.wrongByMat[m.material_id];
        const sub = [m.question_count ? `${m.question_count}문항` : null, wrong ? `오답 ${wrong}` : null].filter(Boolean).join(' · ') || m.unit.replace(/_/g, ' ');
        const html = BL.materialRow(m, { sub, right: wrong ? '<span class="tag red">복습</span>' : BL.levelTag(m.difficulty) });
        const on = S.current && S.current.material_id === m.material_id;
        return html.replace('class="material-item"', `class="material-item${on ? ' on' : ''}${lockOthers && !on ? ' locked' : ''}"`);
      }).join('')}`).join('');
    $$('#mat-list [data-mid]').forEach((el) => {
      const go = () => selectMaterial(+el.dataset.mid);
      el.addEventListener('click', go);
      el.addEventListener('keydown', (e) => e.key === 'Enter' && go());
    });
  }

  $('#mat-q').addEventListener('input', BL.debounce((e) => { S.q = e.target.value.trim(); renderList(); }, 150));

  function selectMaterial(mid, opts = {}) {
    const m = S.materials.find((x) => x.material_id === mid);
    if (!m) { if (!opts.silent) BL.toast('자료를 찾을 수 없어요', 'warn'); return; }
    if (S.sess && S.sess.materialId !== mid) {
      BL.toast('세션 중에는 자료를 바꿀 수 없어요. 세션을 종료한 뒤 선택하세요.', 'warn');
      return;
    }
    S.current = m;
    $('#nav-title').textContent = m.title;
    $('#v-title').textContent = `[${m.category}] ${m.title}`;
    loadViewer();
    renderList();
    const row = document.querySelector(`#mat-list [data-mid="${mid}"]`);
    if (row) row.scrollIntoView({ block: 'nearest', behavior: opts.silent ? 'auto' : 'smooth' });
    $('#btn-start').disabled = false;
    if (!S.sess) {
      $('#ready-bar').classList.remove('hidden');
      $('#ready-sub').textContent = m.question_count
        ? `${m.question_count}문항 자료예요. 끝나면 맞은 개수를 입력해 오답률을 기록해요.`
        : '시작하면 1초마다 뇌파가 기록되고, 끝나면 자가평가를 남겨요.';
    }
    const u = new URL(location.href);
    u.searchParams.set('material_id', mid);
    history.replaceState(null, '', u);
  }

  /* ---------------------------------------------------------------- 뷰어 */
  function loadViewer() {
    const m = S.current;
    const v = $('#viewer');
    $('#placeholder').classList.add('hidden');
    v.querySelectorAll('iframe, img.doc').forEach((n) => n.remove());
    if (!m) return;
    ['#z-out', '#z-in', '#v-full', '#v-tab'].forEach((id) => ($(id).disabled = false));
    if (m.file_type === 'pdf') {
      const f = document.createElement('iframe');
      f.title = m.title;
      f.src = `${m.file_url}#${S.zoom ? `zoom=${S.zoom}` : 'view=FitH'}`;
      v.prepend(f);
      $('#z-val').textContent = S.zoom ? `${S.zoom}%` : '맞춤';
    } else {
      const img = document.createElement('img');
      img.className = 'doc';
      img.src = m.file_url;
      img.alt = m.title;
      v.prepend(img);
      ['#z-out', '#z-in'].forEach((id) => ($(id).disabled = true));
    }
  }

  function zoom(dir) {
    const cur = S.zoom || 100;
    let i = ZOOMS.indexOf(cur);
    if (i < 0) i = ZOOMS.indexOf(100);
    S.zoom = ZOOMS[BL.clamp(i + dir, 0, ZOOMS.length - 1)];
    loadViewer();
  }
  $('#z-in').addEventListener('click', () => zoom(1));
  $('#z-out').addEventListener('click', () => zoom(-1));
  $('#v-full').addEventListener('click', () => { const v = $('#viewer'); (v.requestFullscreen || v.webkitRequestFullscreen || (() => {})).call(v); });
  $('#v-tab').addEventListener('click', () => S.current && window.open(S.current.file_url, '_blank', 'noopener'));
  $('#ready-close').addEventListener('click', () => $('#ready-bar').classList.add('hidden'));

  /* ---------------------------------------------------------------- 추천 */
  async function loadRecommend() {
    try {
      const d = await BL.api('/api/materials/recommend', { query: { limit: 4 } });
      BLW.recommend($('#rec-list'), $('#rec-reason'), d, { limit: 4 });
      // 같은 페이지 안에서 선택되도록 링크 동작을 교체
      $$('#rec-list [data-mid]').forEach((el) => {
        const clone = el.cloneNode(true);
        el.replaceWith(clone);
        const go = () => selectMaterial(+clone.dataset.mid);
        clone.addEventListener('click', go);
        clone.addEventListener('keydown', (e) => e.key === 'Enter' && go());
      });
    } catch (e) { $('#rec-list').innerHTML = ''; $('#rec-reason').textContent = '추천을 불러오지 못했어요'; }
  }

  /* ---------------------------------------------------------------- 세션 */
  async function startSession(free = false) {
    if (S.sess || S.starting) return;
    if (!free && !S.current) return;
    S.starting = true;
    try { await doStart(free); } finally { S.starting = false; }
  }

  async function doStart(free) {
    if (!BL.eeg.isLive(BL.eeg.last)) {
      const ok = await BL.confirm({
        title: 'EEG 신호가 잡히지 않아요',
        message: '헤드셋 연결 없이 시작하면 뇌파 데이터 없이 시간과 성적만 기록돼요. 그래도 시작할까요?',
        confirmText: '그래도 시작', cancelText: '연결하고 시작',
      });
      if (!ok) return;
    }
    const btn = $('#btn-start');
    BL.busy(btn, true);
    const mat = free ? null : S.current;
    try {
      const d = await BL.api('/api/session/start', { method: 'POST', body: { material_id: mat ? mat.material_id : null } });
      if (free) {
        S.current = null;
        $('#nav-title').textContent = '자유 학습';
        $('#v-title').textContent = '자유 학습';
      }
      beginUI(d.session_id, mat ? mat.material_id : null, 0);
      BL.toast('세션을 시작했어요. 집중해봐요! 🔥', 'success');
    } catch (e) {
      if (e.code === 'already_active') { await restore(true); }
      else BL.handleError(e);
    } finally {
      BL.busy(btn, false);
    }
  }

  function beginUI(id, materialId, elapsed) {
    S.sess = { id, materialId, startMs: Date.now() - elapsed * 1000 };
    S.att = { sum: 0, n: 0 }; S.counts = { focus: 0, relax: 0, drowsy: 0 }; S.seq = [];
    S.drowsySec = 0;
    $('#btn-start').classList.add('hidden');
    $('#btn-end').classList.remove('hidden');
    $('#timer').classList.add('on');
    $('#live-sec').classList.remove('hidden');
    $('#ready-bar').classList.add('hidden');
    $('#placeholder').classList.add('hidden');
    if (!materialId && !S.current) {
      // 자유 학습 — 뷰어 대신 안내
      const v = $('#viewer');
      $('#placeholder').classList.remove('hidden');
      $('#placeholder .inner').innerHTML = `<div class="ph-hero" style="margin-top:8vh"><div class="big" style="background:var(--focus-bg);color:var(--focus)"><svg class="ic lg"><use href="#i-pen"/></svg></div><h2>자유 학습 중이에요</h2><p>교재나 문제집으로 공부하세요. 뇌파는 계속 기록되고 있어요.<br>끝나면 오른쪽 위 <b>세션 종료</b>를 누르세요.</p></div>`;
      v.querySelectorAll('iframe, img.doc').forEach((n) => n.remove());
    }
    renderList();
    tick();
    clearInterval(S.timer);
    S.timer = setInterval(tick, 1000);
  }

  function endUI() {
    clearInterval(S.timer);
    S.sess = null;
    $('#btn-start').classList.remove('hidden');
    $('#btn-start').disabled = !S.current;
    $('#btn-end').classList.add('hidden');
    $('#timer').classList.remove('on');
    $('#live-sec').classList.add('hidden');
    $('#drowsy-bar').classList.add('hidden');
    $('#placeholder .inner').innerHTML = PLACEHOLDER_HTML;
    $('#free-start').addEventListener('click', onFree);
    if (!S.current) { $('#placeholder').classList.remove('hidden'); loadRecommend(); }
    renderList();
  }

  function tick() {
    if (!S.sess) return;
    const sec = (Date.now() - S.sess.startMs) / 1000;
    $('#timer-v').textContent = fmt.clock(sec);
    $('#ls-time').textContent = sec < 3600 ? fmt.clock(sec) : fmt.duration(sec);
    document.title = `● ${fmt.clock(sec)} 학습 중 — BrainLearn`;
  }

  async function restore(fromConflict = false) {
    try {
      const a = await BL.api('/api/session/active');
      if (!a.active) return false;
      if (a.material_id) {
        S.current = S.materials.find((m) => m.material_id === a.material_id) || null;
        if (S.current) {
          $('#nav-title').textContent = S.current.title;
          $('#v-title').textContent = `[${S.current.category}] ${S.current.title}`;
          loadViewer();
        }
      }
      beginUI(a.session_id, a.material_id, a.elapsed_seconds);
      // 새로고침 전까지 쌓인 통계를 서버 값으로 채움
      try {
        const d = await BL.api(`/api/session/${a.session_id}`);
        const e = d.eeg;
        if (e.valid_samples) {
          S.att = { sum: (e.avg_attention || 0) * e.valid_samples, n: e.valid_samples };
          ['focus', 'relax', 'drowsy'].forEach((k) => (S.counts[k] = (e.by_state[k] || {}).count || 0));
          const smp = await BL.api(`/api/session/${a.session_id}/samples`, { query: { max: 300 } });
          S.seq = smp.items.map((x) => x.state).filter((x) => x !== 'unknown');
          BLChart.strip($('#ls-strip'), S.seq, { height: 10 });
        }
      } catch (e) { /* 통계 복구 실패는 무시 */ }
      BL.toast(fromConflict ? '이미 진행 중인 세션이 있어서 이어서 기록할게요' : `진행 중이던 세션을 이어서 기록해요 (${fmt.clock(a.elapsed_seconds)} 경과)`, 'info', 4200);
      return true;
    } catch (e) { BL.handleError(e); return false; }
  }

  $('#btn-start').addEventListener('click', () => startSession());
  $('#ready-start').addEventListener('click', () => startSession());
  const PLACEHOLDER_HTML = $('#placeholder .inner').innerHTML;
  function onFree(e) { e.preventDefault(); startSession(true); }
  $('#free-start').addEventListener('click', onFree);

  window.addEventListener('beforeunload', (e) => {
    if (S.sess && !S.leaving) { e.preventDefault(); e.returnValue = ''; }
  });

  /* ---------------------------------------------------------------- EEG */
  BL.$('#bands').innerHTML = BL.bandBarsHTML('bd');

  BL.eeg.on((f) => {
    const live = BL.eeg.isLive(f);
    const st = live ? f.stableState || f.ruleState || 'unknown' : 'unknown';
    const SM = BL.state(st);
    $('#st-card').className = `state-card state-${st}`;
    $('#st-emoji').textContent = SM.emoji;
    $('#st-name').textContent = live ? SM.label : f.connected ? '신호 확인 중' : '장비 대기';
    $('#st-desc').textContent = live ? SM.desc : f.connected ? '헤드셋 착용 위치를 조정해주세요' : 'ThinkGear Connector 연결 대기 중';
    $('#sig').innerHTML = BL.signalHTML(BL.eeg.quality(f));
    $('#m-att').style.width = (f.attention || 0) + '%';
    $('#m-att-v').textContent = f.attention || 0;
    $('#m-med').style.width = (f.meditation || 0) + '%';
    $('#m-med-v').textContent = f.meditation || 0;
    $('#label-src').textContent = f.mlState ? '🤖 개인화 모델 적용' : live ? '기본 분류' : '';
    BL.updateBandBars('bd', f.eegPower);

    if (live) {
      S.spark.push(f.attention);
      if (S.spark.length > 120) S.spark.shift();
      BLChart.sparkline($('#att-spark'), S.spark.slice(), { max: 100, color: SM.color, height: 48 });
    }

    if (f.connected && f.coachingMessage && f.coachingMessage !== S.lastMsg) {
      S.lastMsg = f.coachingMessage;
      const b = $('#coach-msg');
      b.textContent = f.coachingMessage;
      b.classList.remove('pop'); void b.offsetWidth; b.classList.add('pop');
      const img = $('#coach-img');
      img.classList.remove('jump'); void img.offsetWidth; img.classList.add('jump');
    }

    if (S.sess && live) {
      S.att.sum += f.attention; S.att.n++;
      if (S.counts[st] !== undefined) S.counts[st]++;
      S.seq.push(st);
      const tot = S.counts.focus + S.counts.relax + S.counts.drowsy || 1;
      $('#ls-att').textContent = fmt.pct(S.att.sum / S.att.n);
      $('#ls-focus').textContent = fmt.pct((S.counts.focus / tot) * 100);
      if (S.seq.length % 3 === 1) BLChart.strip($('#ls-strip'), S.seq, { height: 10 });
    }

    // 졸음 경고
    if (S.sess && live && st === 'drowsy') S.drowsySec++;
    else S.drowsySec = 0;
    const bar = $('#drowsy-bar');
    if (S.drowsySec >= DROWSY_ALERT_SEC && Date.now() > S.drowsyMuteUntil) {
      $('#drowsy-title').textContent = `졸음이 ${fmt.duration(S.drowsySec)}째 이어지고 있어요`;
      bar.classList.remove('hidden');
    } else if (st !== 'drowsy') bar.classList.add('hidden');
  });
  $('#drowsy-dismiss').addEventListener('click', () => { S.drowsyMuteUntil = Date.now() + 10 * 60 * 1000; $('#drowsy-bar').classList.add('hidden'); });

  /* ---------------------------------------------------------------- 종료 모달 */
  const E = { rating: null, hasScore: false };
  const inC = $('#in-correct'), inT = $('#in-total');

  function openEnd() {
    if (!S.sess) return;
    const sec = (Date.now() - S.sess.startMs) / 1000;
    const tot = S.counts.focus + S.counts.relax + S.counts.drowsy;
    $('#e-time').textContent = sec < 3600 ? fmt.clock(sec) : fmt.duration(sec);
    $('#e-att').textContent = S.att.n ? fmt.pct(S.att.sum / S.att.n) : '—';
    $('#e-focus').textContent = tot ? fmt.pct((S.counts.focus / tot) * 100) : '—';
    $('#end-mat').textContent = S.current ? `[${S.current.category}] ${S.current.title}` : '자유 학습';
    E.rating = null;
    $$('#rating-pick button').forEach((b) => { b.classList.remove('on'); b.setAttribute('aria-checked', 'false'); });
    const m = S.current;
    E.hasScore = !!(m && (m.question_count || SCORED_CATEGORIES.includes(m.category)));
    $('#has-score').checked = E.hasScore;
    inT.value = m && m.question_count ? m.question_count : '';
    inC.value = '';
    $('#in-notes').value = '';
    syncScore();
    BL.modal.open('end-modal');
    setTimeout(() => $('#rating-pick button').focus(), 80);
  }

  $$('#rating-pick button').forEach((b) => b.addEventListener('click', () => {
    E.rating = b.dataset.v;
    $$('#rating-pick button').forEach((x) => { const on = x === b; x.classList.toggle('on', on); x.setAttribute('aria-checked', on); });
    $('#rating-req').classList.add('hidden');
    validate();
  }));

  $('#has-score').addEventListener('change', (e) => { E.hasScore = e.target.checked; syncScore(); if (E.hasScore) setTimeout(() => (inT.value ? inC : inT).focus(), 50); });

  function syncScore() {
    $('#score-box').classList.toggle('hidden', !E.hasScore);
    $('#score-sub').textContent = E.hasScore ? '맞은 개수와 전체 문항 수를 입력하면 오답률이 자동으로 계산돼요.' : '문제를 풀지 않은 세션(단어 암기, 본문 읽기 등)은 꺼두세요.';
    validate();
  }

  $$('[data-step]').forEach((b) => b.addEventListener('click', () => {
    const [field, d] = b.dataset.step.split(':');
    const el = field === 'correct' ? inC : inT;
    const cur = parseInt(el.value, 10), total = parseInt(inT.value, 10);
    let next;
    if (isNaN(cur)) next = field === 'correct' && Number(d) < 0 && total ? total - 1 : Math.max(Number(d), field === 'correct' ? 0 : 1);
    else next = cur + Number(d);
    const max = field === 'correct' && total ? total : 500;
    next = BL.clamp(next, field === 'correct' ? 0 : 1, max);
    el.value = next;
    validate();
  }));
  [inC, inT].forEach((el) => el.addEventListener('input', validate));

  /** 오답률 미리보기 + 저장 버튼 활성화 */
  function validate() {
    let scoreOk = true, msg = '';
    const c = parseInt(inC.value, 10), t = parseInt(inT.value, 10);
    if (E.hasScore) {
      if ([inC.value, inT.value].some((v) => v.trim() && !/^\d+$/.test(v.trim()))) { scoreOk = false; msg = '맞은 개수와 전체 문항은 정수로 입력하세요.'; }
      else if (isNaN(t) || isNaN(c)) { scoreOk = false; }
      else if (t < 1 || t > 500) { scoreOk = false; msg = '전체 문항은 1~500 사이로 입력하세요.'; }
      else if (c > t) { scoreOk = false; msg = '맞은 개수가 전체 문항보다 많아요.'; }
      const err = $('#score-err');
      err.textContent = msg;
      err.classList.toggle('hidden', !msg);
      inC.closest('.stepper').style.borderColor = msg && c > t ? 'var(--danger)' : '';
      if (scoreOk) {
        const wrong = t - c, wr = (wrong / t) * 100, acc = 100 - wr;
        $('#o-wrong').textContent = fmt.pct(wr, 1);
        $('#o-wrong').style.color = BL.wrongTone(wr);
        $('#o-acc').textContent = fmt.pct(acc, 1);
        $('#o-bar-c').style.flexGrow = c;
        $('#o-bar-w').style.flexGrow = wrong;
        $('#o-text').innerHTML = wrong
          ? `${t}문항 중 <b>${c}개</b> 맞고 <b style="color:var(--wrong)">${wrong}개</b> 틀렸어요${wr >= 40 ? ' — 리포트에서 틀린 문항을 오답노트에 추가해보세요' : ''}`
          : `${t}문항 모두 맞았어요! 🎉`;
      } else {
        $('#o-wrong').textContent = '—'; $('#o-wrong').style.color = '';
        $('#o-acc').textContent = '—';
        $('#o-bar-c').style.flexGrow = 0; $('#o-bar-w').style.flexGrow = 0;
        $('#o-text').textContent = msg || '맞은 개수와 전체 문항을 입력하세요';
      }
    }
    $('#btn-save').disabled = !(E.rating && scoreOk);
    return E.rating && scoreOk;
  }

  async function saveEnd() {
    if (S.saving) return;
    if (!validate()) {
      if (!E.rating) { $('#rating-req').classList.remove('hidden'); BL.toast('자가평가를 선택하세요', 'warn'); }
      return;
    }
    const btn = $('#btn-save');
    S.saving = true;
    BL.busy(btn, true, '저장 중');
    try {
      const body = {
        self_rating: E.rating,
        correct_count: E.hasScore ? parseInt(inC.value, 10) : null,
        total_count: E.hasScore ? parseInt(inT.value, 10) : null,
        notes: $('#in-notes').value.trim(),
      };
      const r = await BL.api('/api/session/end', { method: 'POST', body });
      S.leaving = true;
      const q = new URLSearchParams({ session_id: r.session_id, saved: 1 });
      if (r.model && r.model.retrain_queued) q.set('retrain', 1);
      location.href = `/report?${q}`;
    } catch (e) {
      S.saving = false;
      BL.busy(btn, false);
      if (e.code === 'no_active_session') { BL.modal.close('end-modal'); endUI(); }
      BL.handleError(e);
    }
  }

  async function discard() {
    const ok = await BL.confirm({ title: '이 세션을 기록하지 않을까요?', message: '지금까지 측정한 뇌파 데이터가 모두 삭제되고 되돌릴 수 없어요.', confirmText: '기록 삭제하고 종료', danger: true });
    if (!ok) return;
    try {
      await BL.api('/api/session/cancel', { method: 'POST' });
      BL.modal.close('end-modal');
      endUI();
      document.title = '학습 세션 — BrainLearn';
      BL.toast('세션을 기록하지 않고 종료했어요', 'info');
    } catch (e) { BL.handleError(e); }
  }

  $('#btn-end').addEventListener('click', openEnd);
  $('#btn-continue').addEventListener('click', () => BL.modal.close('end-modal'));
  $('#btn-save').addEventListener('click', saveEnd);
  $('#btn-discard').addEventListener('click', discard);
  $('#end-modal').addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.tagName === 'INPUT' && e.target.type !== 'checkbox') { e.preventDefault(); saveEnd(); } });

  /* ---------------------------------------------------------------- boot */
  (async function boot() {
    await loadMaterials();
    const resumed = await restore();
    if (!resumed) {
      const mid = parseInt(BL.qs('material_id'), 10);
      if (mid) selectMaterial(mid, { silent: true });
    }
    loadRecommend();
  })();
})();
