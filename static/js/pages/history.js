(function () {
  'use strict';
  const { $, $$, esc, fmt, icon } = BL;
  const H = {
    page: 0, size: 20, items: [],
    days: parseInt(BL.qs('days'), 10) || 0, category: BL.qs('category') || '', scored: BL.qs('scored') || '',
    rating: BL.qs('rating') || '', material_id: parseInt(BL.qs('material_id'), 10) || null,
  };
  // URL 파라미터로 들어온 필터를 화면에 반영
  $('#f-days').value = String(H.days);
  $('#f-scored').value = H.scored;
  $$('#f-rating .chip').forEach((x) => x.classList.toggle('on', x.dataset.v === H.rating));

  async function loadMeta() {
    try {
      // KPI 는 서버의 전체 기간 통계(대시보드 stats)로 — 목록 100개만 보고 계산하면 기록이 많을 때 틀린다
      const [mats, all, dash] = await Promise.all([BL.api('/api/materials'), BL.api('/api/sessions', { query: { limit: 100 } }),
        BL.api('/api/dashboard')]);
      const cats = mats.categories.map((c) => c.name);
      if (all.items.some((s) => !s.material)) cats.push('자유 학습');
      $('#f-cat').innerHTML = '<option value="">모든 유형</option>' + cats.map((c) => `<option ${c === H.category ? 'selected' : ''}>${esc(c)}</option>`).join('');
      if (H.material_id) {
        const m = mats.items.find((x) => x.material_id === H.material_id);
        const tag = $('#f-mat');
        tag.innerHTML = `${esc(m ? m.title : `자료 #${H.material_id}`)} <button class="btn ghost sm icon" style="height:20px;width:20px" aria-label="자료 필터 해제">${icon('x', 'sm')}</button>`;
        tag.classList.remove('hidden');
        tag.querySelector('button').onclick = () => { H.material_id = null; tag.classList.add('hidden'); history.replaceState(null, '', '/history'); H.page = 0; load(); };
      }
      let first = all.items.length ? all.items[all.items.length - 1] : null;
      if (all.total > all.items.length) {   // 100개가 넘으면 가장 오래된 세션을 따로 가져온다
        const oldest = await BL.api('/api/sessions', { query: { limit: 1, offset: all.total - 1 } }).catch(() => null);
        if (oldest && oldest.items.length) first = oldest.items[0];
      }
      renderKpi(dash.stats, first, all.items);
    } catch (e) { BL.handleError(e); }
  }

  function renderKpi(st, first, recent) {
    const mins = st.total_minutes || 0;
    const withEeg = recent.filter((s) => s.eeg.valid_samples).length;
    const card = (label, ic, tint, val, foot, color) => `<div class="card kpi"><div class="kpi-label">${label}<span class="kpi-icon ${tint}">${icon(ic, 'sm')}</span></div><div class="kpi-value" ${color ? `style="color:${color}"` : ''}>${val}</div><div class="kpi-foot">${foot}</div></div>`;
    const h = Math.floor(mins / 60), m = Math.round(mins % 60);
    $('#hs-kpi').innerHTML =
      card('전체 세션', 'play', 'tint-blue', `${st.total_sessions}<small>회</small>`, first ? `첫 학습 ${fmt.date(first.started_at)}` : '아직 기록이 없어요') +
      card('총 학습 시간', 'clock', 'tint-green', h ? `${h}<small>시간</small> ${m}<small>분</small>` : mins > 0 && mins < 1 ? '<1<small>분</small>' : `${m}<small>분</small>`, st.total_sessions ? `세션당 평균 ${fmt.minutes(mins / st.total_sessions)}` : '—') +
      card('평균 집중지수', 'brain', 'tint-violet', st.avg_attention == null ? '—' : `${fmt.num(st.avg_attention, 1)}<small>%</small>`, st.avg_attention == null ? '뇌파 기록이 없어요' : `유효 샘플 가중 평균 · 최근 ${recent.length}회 중 뇌파 기록 ${withEeg}회`, BL.attTone(st.avg_attention)) +
      card('누적 오답률', 'target', 'tint-red', st.avg_wrong_rate == null ? '—' : `${fmt.num(st.avg_wrong_rate, 1)}<small>%</small>`, st.scored_sessions ? `채점 세션 ${st.scored_sessions}회 · 문항 수 가중 평균` : '성적을 입력한 세션이 없어요', st.avg_wrong_rate == null ? null : BL.wrongTone(st.avg_wrong_rate));
  }

  async function load() {
    const seq = (H.seq = (H.seq || 0) + 1);
    try {
      const d = await BL.api('/api/sessions', {
        query: { limit: H.size, offset: H.page * H.size, days: H.days || undefined, category: H.category || undefined, scored: H.scored || undefined, rating: H.rating || undefined, material_id: H.material_id || undefined },
      });
      if (seq !== H.seq) return;   // 더 최근 요청이 있으면 이 응답은 버림
      if (!d.items.length && d.total && H.page > 0) { H.page = Math.ceil(d.total / H.size) - 1; return load(); }
      H.items = d.items;
      const pages = Math.max(1, Math.ceil(d.total / H.size));
      $('#page-info').textContent = d.total ? `${d.total}개 중 ${H.page * H.size + 1}–${Math.min(d.total, (H.page + 1) * H.size)}` : '';
      $('#prev').disabled = H.page === 0;
      $('#next').disabled = H.page >= pages - 1;
      $('#hs-pager').classList.toggle('hidden', d.total <= H.size);
      render(d);
    } catch (e) { BL.handleError(e); }
  }

  function render(d) {
    const el = $('#hs-list');
    const filtered = H.days || H.category || H.scored || H.rating || H.material_id;
    if (!d.items.length) {
      el.innerHTML = filtered
        ? BL.emptyHTML('search', '조건에 맞는 세션이 없어요', '필터를 바꿔보세요')
        : BL.emptyHTML('play', '아직 학습 기록이 없어요', '첫 세션을 마치면 여기에 쌓여요', '<a class="btn primary" href="/session">첫 학습 시작하기</a>');
      return;
    }
    let html = `<div class="hs-row hs-head"><span>시간</span><span>자료</span><span class="c-dur">학습 시간</span><span class="c-strip">상태 구성</span><span class="c-att" style="text-align:right">평균 집중</span><span class="c-rate" style="text-align:right">성적</span><span>평가</span><span></span></div>`;
    let lastDay = null;
    const dayTotals = {};
    d.items.forEach((s) => { const k = s.started_at.slice(0, 10); dayTotals[k] = (dayTotals[k] || 0) + s.duration_seconds; });
    d.items.forEach((s) => {
      const day = s.started_at.slice(0, 10);
      if (day !== lastDay) {
        lastDay = day;
        html += `<div class="hs-day">${fmt.date(s.started_at)}<span>이 페이지 기준 ${fmt.duration(dayTotals[day])}</span></div>`;
      }
      const e = s.eeg, R = BL.rating(s.self_rating), m = s.material;
      const strip = e.valid_samples ? `<div class="strip" title="집중 ${e.focus_ratio}% · 이완 ${e.relax_ratio}% · 졸음 ${e.drowsy_ratio}%"><i style="flex:${e.focus_ratio};background:var(--focus)"></i><i style="flex:${e.relax_ratio};background:var(--relax)"></i><i style="flex:${e.drowsy_ratio};background:var(--drowsy)"></i></div>` : '<span class="hs-sub">뇌파 기록 없음</span>';
      html += `<div class="hs-row" data-id="${s.session_id}" tabindex="0" role="link" aria-label="${esc(m ? m.title : '자유 학습')} 리포트 열기">
        <span class="num" style="font-weight:600">${fmt.time(s.started_at)}<div class="hs-sub">#${s.session_id}</div></span>
        <span style="min-width:0"><div class="hs-title">${esc(m ? m.title : '자유 학습')}</div><div class="hs-sub">${m ? esc(m.category) : '자료 없이 학습'}${s.notes ? ` · ${esc(s.notes.slice(0, 40))}` : ''}</div></span>
        <span class="c-dur num">${fmt.duration(s.duration_seconds)}</span>
        <span class="c-strip">${strip}</span>
        <span class="c-att num" style="text-align:right;font-weight:700;color:${BL.attTone(e.avg_attention)}">${fmt.pct(e.avg_attention, 1)}</span>
        <span class="c-rate" style="text-align:right">${s.score ? `<div class="num" style="font-weight:700">${s.score.correct_count}/${s.score.total_count}</div><div class="num hs-sub" style="color:${BL.wrongTone(s.score.wrong_rate)};font-weight:700">오답 ${fmt.pct(s.score.wrong_rate)}</div>` : `<button class="btn soft sm" data-score="${s.session_id}">입력</button>`}</span>
        <span style="font-size:20px" title="${R ? esc(R.label) : '자가평가 없음'}">${R ? R.emoji : '—'}</span>
        <span>${icon('chev-r', 'sm')}</span>
      </div>`;
    });
    $('#hs-list').innerHTML = html;
    $$('#hs-list [data-id]').forEach((row) => {
      const go = () => (location.href = `/report?session_id=${row.dataset.id}`);
      row.addEventListener('click', (e) => { if (!e.target.closest('[data-score]')) go(); });
      row.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.target.closest('[data-score]')) go(); });
    });
    $$('#hs-list [data-score]').forEach((b) => b.addEventListener('click', (e) => {
      e.stopPropagation();
      const s = H.items.find((x) => x.session_id === +b.dataset.score);
      BLW.editScore({ session_id: s.session_id, score: null, question_count: s.material && s.material.question_count,
        title: `${fmt.datetime(s.started_at)} · ${s.material ? s.material.title : '자유 학습'}`, onChange: () => { load(); loadMeta(); } });
    }));
  }

  const reload = () => { H.page = 0; load(); };
  $('#f-days').addEventListener('change', (e) => { H.days = +e.target.value; reload(); });
  $('#f-cat').addEventListener('change', (e) => { H.category = e.target.value; reload(); });
  $('#f-scored').addEventListener('change', (e) => { H.scored = e.target.value; reload(); });
  $$('#f-rating .chip').forEach((b) => b.addEventListener('click', () => {
    $$('#f-rating .chip').forEach((x) => x.classList.toggle('on', x === b));
    H.rating = b.dataset.v; reload();
  }));
  $('#prev').addEventListener('click', () => { H.page = Math.max(0, H.page - 1); load(); window.scrollTo({ top: 0 }); });
  $('#next').addEventListener('click', () => { H.page++; load(); window.scrollTo({ top: 0 }); });

  loadMeta();
  load();
})();
