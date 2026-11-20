(function () {
  'use strict';
  const { $, $$, esc, fmt, icon } = BL;
  const W = { status: 'open', state: '', cat: '', q: '', items: [], counts: null, materials: [] };

  const DIAG = {
    focus: '집중한 상태에서 틀렸어요. <b>개념 이해 부족</b>일 가능성이 커요. 해설을 보고 관련 본문을 다시 학습하세요.',
    relax: '이완 상태에서 틀렸어요. <b>부주의한 실수</b>일 수 있어요. 문제를 끝까지 읽는 습관을 점검해보세요.',
    drowsy: '졸음 상태에서 틀렸어요. <b>컨디션이 좋을 때 다시 풀면</b> 맞힐 가능성이 높아요.',
    unknown: '상태가 기록되지 않았어요. 다시 풀어보면서 원인을 파악해보세요.',
  };

  /* ------------------------------------------------------------ load */
  async function load() {
    const seq = (W.seq = (W.seq || 0) + 1);
    try {
      const d = await BL.api('/api/wrongnote', { query: { status: W.status } });
      if (seq !== W.seq) return;   // 상태 탭을 빠르게 바꿨으면 늦게 온 응답은 버린다
      W.items = d.items;
      W.counts = d.counts;
      renderSummary();
      renderCatOptions();
      renderGrid();
      BL.refreshWrongBadge();
    } catch (e) { BL.handleError(e); }
  }

  async function loadMaterials() {
    try {
      const d = await BL.api('/api/materials');
      W.materials = d.items;
      const sel = $('#a-mat');
      d.categories.forEach((c) => {
        const og = document.createElement('optgroup');
        og.label = c.name;
        d.items.filter((m) => m.category === c.name).forEach((m) => {
          const o = document.createElement('option');
          o.value = m.material_id;
          o.textContent = m.title;
          og.appendChild(o);
        });
        sel.appendChild(og);
      });
    } catch (e) { /* 모달에서만 쓰므로 무시 */ }
  }

  /* ------------------------------------------------------------ render */
  function renderSummary() {
    const c = W.counts, bs = c.by_state;
    const total = Object.values(bs).reduce((a, b) => a + b, 0);
    const keys = ['drowsy', 'relax', 'focus', 'unknown'].filter((k) => bs[k]);
    let diag;
    if (!c.open) diag = '미해결 오답이 없어요. 새 세션에서 틀린 문항을 기록해보세요! 🎉';
    else {
      const top = keys.slice().sort((a, b) => bs[b] - bs[a])[0];
      diag = {
        drowsy: `미해결 ${c.open}문항 중 <b>${bs.drowsy}문항이 졸음 상태</b>에서 틀렸어요. 집중이 잘 되는 시간대에 몰아서 다시 풀면 효율이 좋아요.`,
        focus: `<b>${bs.focus}문항을 집중 상태에서</b> 틀렸어요. 실수보다는 개념 문제일 가능성이 커요. 본문학습 자료로 개념부터 보강하세요.`,
        relax: `<b>${bs.relax}문항이 이완 상태</b>의 오답이에요. 긴장이 풀렸을 때의 실수를 줄이려면 시간 제한을 두고 풀어보세요.`,
        unknown: `상태가 기록되지 않은 오답이 많아요. 세션 리포트에서 추가하면 뇌파 상태가 자동으로 연결돼요.`,
      }[top];
    }
    $('#summary').innerHTML = `
      <div class="wn-sum">
        <div><div class="card-sub">복습 필요</div><div class="n" style="color:var(--wrong)">${c.open}</div></div>
        <div><div class="card-sub">해결함</div><div class="n" style="color:var(--success)">${c.resolved}</div></div>
        <div>
          ${total ? `<div style="display:flex;height:10px;border-radius:99px;overflow:hidden">${keys.map((k) => `<i style="flex:${bs[k]};background:${BL.state(k).color}" title="${BL.state(k).label} ${bs[k]}"></i>`).join('')}</div>
          <div class="dot-legend mt-8">${keys.map((k) => `<span><i style="background:${BL.state(k).color}"></i>${BL.state(k).label} ${bs[k]}</span>`).join('')}</div>` : ''}
          <div class="callout info mt-12" style="padding:11px 13px">${icon('spark', 'sm')}<span>${diag}</span></div>
        </div>
      </div>`;
  }

  function renderCatOptions() {
    const cats = [...new Set(W.items.map((w) => (w.material ? w.material.category : '직접 기록')))];
    const sel = $('#f-cat');
    if (W.cat && !cats.includes(W.cat)) W.cat = '';
    const cur = W.cat;
    sel.innerHTML = '<option value="">모든 카테고리</option>' + cats.map((c) => `<option ${c === cur ? 'selected' : ''}>${esc(c)}</option>`).join('');
  }

  function filtered() {
    const q = W.q.toLowerCase();
    return W.items.filter((w) =>
      (!W.state || w.eeg_state === W.state) &&
      (!W.cat || (w.material ? w.material.category : '직접 기록') === W.cat) &&
      (!q || (w.material && w.material.title.toLowerCase().includes(q)) || (w.note || '').toLowerCase().includes(q)));
  }

  function renderGrid() {
    const list = filtered();
    const grid = $('#grid');
    if (!list.length) {
      grid.innerHTML = `<div class="card" style="grid-column:1/-1">${W.items.length
        ? BL.emptyHTML('search', '조건에 맞는 오답이 없어요', '필터를 바꿔보세요')
        : W.status === 'open' ? BL.emptyHTML('check-circle', '복습할 오답이 없어요 🎉', '세션 리포트의 "틀린 문항 오답노트에 추가"로 기록할 수 있어요')
        : BL.emptyHTML('target', '해결한 오답이 아직 없어요')}</div>`;
      return;
    }
    grid.innerHTML = list.map(cardHTML).join('');
    wireCards();
  }

  function cardHTML(w) {
    const S = BL.state(w.eeg_state);
    const m = w.material;
    return `<article class="wn-card ${w.is_resolved ? 'resolved' : ''}" data-id="${w.wrongnote_id}">
      <div class="wn-top">
        <div class="wn-q">${w.question_num ? `<b class="num">${w.question_num}</b><span>번</span>` : icon('target')}</div>
        <div style="min-width:0;flex:1">
          <div class="row" style="gap:6px;margin-bottom:4px">${m ? `<span class="tag gray">${esc(m.category)}</span>` : ''}${BL.stateTag(w.eeg_state)}</div>
          <div class="wn-title" title="${esc(m ? m.title : '직접 기록')}">${esc(m ? m.title : '직접 기록한 오답')}</div>
          <div class="wn-meta">${fmt.datetime(w.created_at)}${w.attention ? ` · 당시 집중 ${w.attention}` : ''}${w.is_resolved && w.resolved_at ? ` · ${fmt.relative(w.resolved_at)} 해결` : ''}</div>
        </div>
      </div>
      <div class="wn-diag" style="background:${S.soft}">${S.emoji} ${DIAG[w.eeg_state] || DIAG.unknown}</div>
      <div class="wn-note ${w.note ? '' : 'blank'}" data-note tabindex="0" title="클릭해서 메모 수정">${icon('pen', 'sm')}<span>${w.note ? esc(w.note) : '메모 추가'}</span></div>
      <div class="wn-foot">
        ${m ? `<a class="btn sm soft" href="/session?material_id=${m.material_id}">${icon('refresh', 'sm')}다시 풀기</a>` : ''}
        ${w.session_id ? `<a class="btn sm ghost icon" href="/report?session_id=${w.session_id}" title="세션 리포트" aria-label="세션 리포트">${icon('report', 'sm')}</a>` : ''}
        <span style="flex:1"></span>
        <button class="btn sm ghost icon" data-del title="삭제" aria-label="삭제">${icon('trash', 'sm')}</button>
        ${w.is_resolved
          ? `<button class="btn sm" data-toggle>${icon('undo', 'sm')}되돌리기</button>`
          : `<button class="btn sm" data-toggle style="color:var(--success);border-color:var(--focus-line)">${icon('check', 'sm')}해결</button>`}
      </div>
    </article>`;
  }

  function wireCards() {
    $$('#grid .wn-card').forEach((card) => {
      const id = +card.dataset.id;
      const w = W.items.find((x) => x.wrongnote_id === id);
      card.querySelector('[data-toggle]').addEventListener('click', () => toggle(w, card));
      card.querySelector('[data-del]').addEventListener('click', () => del(w, card));
      const note = card.querySelector('[data-note]');
      const edit = () => editNote(w, note);
      note.addEventListener('click', edit);
      note.addEventListener('keydown', (e) => e.key === 'Enter' && edit());
    });
  }

  /* ------------------------------------------------------------ actions */
  function removeCard(card, then) {
    card.classList.add('out');
    setTimeout(then, 230);
  }

  async function toggle(w, card) {
    const next = !w.is_resolved;
    try {
      await BL.api(`/api/wrongnote/${w.wrongnote_id}`, { method: 'PATCH', body: { is_resolved: next } });
      BL.toast(next ? '해결 완료로 표시했어요 👍' : '미해결로 되돌렸어요', next ? 'success' : 'info');
      if (W.status === 'all') { load(); return; }
      removeCard(card, load);
    } catch (e) { BL.handleError(e); }
  }

  async function del(w, card) {
    const ok = await BL.confirm({ title: '이 오답을 삭제할까요?', message: '삭제하면 되돌릴 수 없어요. 복습을 마쳤다면 "해결"을 눌러 기록을 남기는 걸 추천해요.', confirmText: '삭제', danger: true });
    if (!ok) return;
    try {
      await BL.api(`/api/wrongnote/${w.wrongnote_id}`, { method: 'DELETE' });
      BL.toast('삭제했어요', 'info');
      removeCard(card, load);
    } catch (e) { BL.handleError(e); }
  }

  function editNote(w, el) {
    if (el.querySelector('input')) return;
    const input = document.createElement('input');
    input.value = w.note || '';
    input.maxLength = 300;
    input.placeholder = '메모 입력 후 Enter';
    el.innerHTML = icon('pen', 'sm');
    el.appendChild(input);
    input.focus();
    let done = false;
    const finish = async (save) => {
      if (done) return; done = true;
      const val = input.value.trim();
      if (save && val !== (w.note || '')) {
        try {
          const r = await BL.api(`/api/wrongnote/${w.wrongnote_id}`, { method: 'PATCH', body: { note: val } });
          w.note = r.item.note;
          BL.toast('메모를 저장했어요', 'success', 1800);
        } catch (e) { BL.handleError(e); }
      }
      el.classList.toggle('blank', !w.note);
      el.innerHTML = `${icon('pen', 'sm')}<span>${w.note ? esc(w.note) : '메모 추가'}</span>`;
    };
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') finish(true); if (e.key === 'Escape') { e.stopPropagation(); finish(false); } });
    input.addEventListener('blur', () => finish(true));
    input.addEventListener('click', (e) => e.stopPropagation());
  }

  /* ------------------------------------------------------------ filters */
  $$('#f-status button').forEach((b) => b.addEventListener('click', () => {
    $$('#f-status button').forEach((x) => x.classList.toggle('on', x === b));
    W.status = b.dataset.v;
    load();
  }));
  $$('#f-state .chip').forEach((b) => b.addEventListener('click', () => {
    $$('#f-state .chip').forEach((x) => x.classList.toggle('on', x === b));
    W.state = b.dataset.v;
    renderGrid();
  }));
  $('#f-cat').addEventListener('change', (e) => { W.cat = e.target.value; renderGrid(); });
  $('#f-q').addEventListener('input', BL.debounce((e) => { W.q = e.target.value.trim(); renderGrid(); }, 150));

  /* ------------------------------------------------------------ add */
  const parseQs = (text) => BL.parseQuestions(text).nums;
  $('#btn-add').addEventListener('click', () => {
    ['#a-q', '#a-note'].forEach((s) => ($(s).value = ''));
    $('#a-chips').innerHTML = '';
    $('#a-save').disabled = false;
    $('#a-state').value = 'unknown';
    BL.modal.open('add-modal');
  });
  $('#a-q').addEventListener('input', (e) => {
    const { nums, bad } = BL.parseQuestions(e.target.value);
    $('#a-chips').innerHTML = nums.map((q) => `<span>${q}번</span>`).join('') +
      (bad.length ? `<em class="hint err" style="margin:0;align-self:center">알 수 없는 번호: ${BL.esc(bad.join(', '))} (1~500, 예: 3, 7, 12-14)</em>` : '');
    $('#a-save').disabled = bad.length > 0;
  });
  $('#a-save').addEventListener('click', async () => {
    const btn = $('#a-save');
    if (BL.parseQuestions($('#a-q').value).bad.length) return;
    const mid = $('#a-mat').value;
    BL.busy(btn, true);
    try {
      const r = await BL.api('/api/wrongnote', {
        method: 'POST',
        body: { material_id: mid ? +mid : null, session_id: null, question_nums: parseQs($('#a-q').value), eeg_state: $('#a-state').value, attention: 0, note: $('#a-note').value.trim() },
      });
      BL.modal.close('add-modal');
      BL.toast(`${r.created.length}건 추가했어요`, 'success');
      if (W.status === 'resolved') $('#f-status button[data-v="open"]').click(); else load();
    } catch (e) { BL.handleError(e); } finally { BL.busy(btn, false); }
  });

  load();
  loadMaterials();
})();
