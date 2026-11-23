(function () {
  'use strict';
  const { $, $$, esc, fmt, icon } = BL;
  const M = { items: [], cats: [], cat: BL.qs('category') || '', filter: '', sort: 'default', q: '' };

  async function load() {
    try {
      const d = await BL.api('/api/materials');
      M.items = d.items;
      M.cats = d.categories;
      renderKpi();
      renderCats();
      render();
    } catch (e) { BL.handleError(e); }
  }

  function renderKpi() {
    const total = M.items.length;
    const studied = M.items.filter((m) => m.stats.sessions).length;
    const wrong = M.items.reduce((a, m) => a + m.stats.wrong_open, 0);
    const scored = M.items.filter((m) => m.stats.last_score);
    const avgWr = scored.length ? scored.reduce((a, m) => a + m.stats.last_score.wrong_rate, 0) / scored.length : null;
    const card = (label, ic, tint, val, foot, color) => `<div class="card kpi"><div class="kpi-label">${label}<span class="kpi-icon ${tint}">${icon(ic, 'sm')}</span></div><div class="kpi-value" ${color ? `style="color:${color}"` : ''}>${val}</div><div class="kpi-foot">${foot}</div></div>`;
    $('#mt-kpi').innerHTML =
      card('전체 자료', 'book', 'tint-blue', `${total}<small>개</small>`, `${M.cats.length}개 유형`) +
      card('학습한 자료', 'check-circle', 'tint-green', `${studied}<small>개</small>`, total ? `진도율 ${Math.round((studied / total) * 100)}%` : '—') +
      card('최근 오답률 평균', 'target', 'tint-red', avgWr == null ? '—' : `${fmt.num(avgWr, 1)}<small>%</small>`, scored.length ? `채점한 자료 ${scored.length}개 기준` : '세션 종료 때 맞은 개수를 입력하세요', BL.wrongTone(avgWr)) +
      card('남은 오답', 'alert', 'tint-amber', `${wrong}<small>문항</small>`, wrong ? '<a href="/wrongnote">오답노트에서 복습하기</a>' : '복습할 오답이 없어요');
    const u = BL.me;
    if (u && (u.school || u.grade)) $('#mt-sub').textContent = `${[u.school, u.grade ? `${u.grade}학년` : null].filter(Boolean).join(' ')} · 영어 · 3단원 Let's Live in Harmony`;
  }

  function renderCats() {
    const chips = [{ name: '', label: '전체', count: M.items.length }, ...M.cats.map((c) => ({ name: c.name, label: c.name, count: c.count }))];
    $('#mt-cats').innerHTML = chips.map((c) => `<button type="button" class="chip ${M.cat === c.name ? 'on' : ''}" data-cat="${esc(c.name)}">${esc(c.label)} <span class="count">${c.count}</span></button>`).join('');
    $$('#mt-cats .chip').forEach((b) => b.addEventListener('click', () => {
      M.cat = b.dataset.cat; renderCats(); render();
      const u = new URL(location.href); M.cat ? u.searchParams.set('category', M.cat) : u.searchParams.delete('category'); history.replaceState(null, '', u);
    }));
  }

  function list() {
    const q = M.q.toLowerCase();
    let arr = M.items.filter((m) => (!M.cat || m.category === M.cat) && (!q || m.title.toLowerCase().includes(q)));
    if (M.filter === 'new') arr = arr.filter((m) => !m.stats.sessions);
    if (M.filter === 'studied') arr = arr.filter((m) => m.stats.sessions);
    if (M.filter === 'wrong') arr = arr.filter((m) => m.stats.wrong_open);
    const wr = (m) => (m.stats.last_score ? m.stats.last_score.wrong_rate : -1);
    if (M.sort === 'recent') arr.sort((a, b) => (b.stats.last_studied_at || '').localeCompare(a.stats.last_studied_at || ''));
    if (M.sort === 'wrong') arr.sort((a, b) => wr(b) - wr(a));
    if (M.sort === 'count') arr.sort((a, b) => b.stats.sessions - a.stats.sessions);
    return arr;
  }

  function cardHTML(m) {
    const s = m.stats, sc = s.last_score;
    const ic = BL.CATEGORY_ICON[m.category] || 'file', tint = BL.CATEGORY_TINT[m.category] || 'tint-blue';
    const meta = [m.category, BL.LEVEL[m.difficulty], m.question_count ? `${m.question_count}문항` : null].filter(Boolean).join(' · ');
    const body = s.sessions
      ? `<div class="mt-stats">
          <div><b>${s.sessions}회</b><span>${fmt.minutes(s.minutes)}</span></div>
          <div><b style="color:${BL.wrongTone(sc ? sc.wrong_rate : null)}">${sc ? fmt.pct(sc.wrong_rate) : '—'}</b><span>${sc ? `최근 ${sc.correct_count}/${sc.total_count}` : '성적 미입력'}</span></div>
          <div><b style="color:${BL.attTone(s.avg_attention)}">${fmt.num(s.avg_attention)}</b><span>평균 집중</span></div>
        </div>`
      : `<div class="mt-new">${icon('spark', 'sm')} 아직 학습 기록이 없어요</div>`;
    return `<article class="mt-card">
      <div class="mt-head">
        <div class="mi-icon ${tint}">${icon(ic)}</div>
        <div style="flex:1;min-width:0"><div class="mt-title">${esc(m.title)}</div><div class="mt-meta">${esc(meta)}</div></div>
        ${s.wrong_open ? `<a class="tag red" href="/wrongnote" title="남은 오답">${icon('target', 'sm')}${s.wrong_open}</a>` : ''}
      </div>
      ${body}
      <div class="mt-foot">
        <a class="btn primary sm" href="/session?material_id=${m.material_id}">${icon('play', 'sm')}${s.sessions ? '다시 학습' : '학습 시작'}</a>
        ${s.sessions ? `<a class="btn sm" href="/history?material_id=${m.material_id}">${icon('report', 'sm')}기록 ${s.sessions}</a>` : ''}
        <span style="flex:1"></span>
        <span class="card-sub">${s.last_studied_at ? fmt.relative(s.last_studied_at) : ''}</span>
        <a class="btn ghost sm icon" href="${m.file_url}" target="_blank" rel="noopener" title="새 탭에서 자료 열기" aria-label="새 탭에서 자료 열기">${icon('external', 'sm')}</a>
      </div>
    </article>`;
  }

  function render() {
    const arr = list();
    const el = $('#mt-list');
    if (!arr.length) {
      el.innerHTML = `<div class="card">${BL.emptyHTML('search', M.items.length ? '조건에 맞는 자료가 없어요' : '등록된 학습 자료가 없어요', M.items.length ? '필터나 검색어를 바꿔보세요' : 'static/materials 폴더에 PDF를 넣고 서버를 다시 켜세요')}</div>`;
      return;
    }
    if (M.sort !== 'default' || M.cat) { el.innerHTML = `<div class="mt-grid">${arr.map(cardHTML).join('')}</div>`; return; }
    const groups = {};
    arr.forEach((m) => (groups[m.category] = groups[m.category] || []).push(m));
    el.innerHTML = M.cats.filter((c) => groups[c.name]).map((c) => {
      const g = groups[c.name], done = g.filter((m) => m.stats.sessions).length;
      return `<div class="group-h"><h3>${esc(c.name)}</h3>${BL.levelTag(c.difficulty)}<span class="card-sub">${done}/${g.length} 학습</span></div><div class="mt-grid">${g.map(cardHTML).join('')}</div>`;
    }).join('');
  }

  $('#mt-filter').addEventListener('change', (e) => { M.filter = e.target.value; render(); });
  $('#mt-sort').addEventListener('change', (e) => { M.sort = e.target.value; render(); });
  $('#mt-q').addEventListener('input', BL.debounce((e) => { M.q = e.target.value.trim(); render(); }, 150));
  BL.whenMe(() => M.items.length && renderKpi());
  load();
})();
