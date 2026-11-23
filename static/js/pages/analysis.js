(function () {
  'use strict';
  const { $, $$, esc, fmt, icon } = BL;
  const A = { days: 7, metric: 'att', d: null };

  $$('#period button').forEach((b) => b.addEventListener('click', () => {
    $$('#period button').forEach((x) => x.classList.toggle('on', x === b));
    A.days = +b.dataset.d; load();
  }));
  $$('#metric button').forEach((b) => b.addEventListener('click', () => {
    $$('#metric button').forEach((x) => x.classList.toggle('on', x === b));
    A.metric = b.dataset.m; renderDaily();
  }));

  async function load() {
    const seq = (A.seq = (A.seq || 0) + 1);
    try {
      const d = await BL.api('/api/analysis/overview', { query: { days: A.days } });
      if (seq !== A.seq) return;   // 기간 버튼을 빠르게 바꿨으면 늦게 온 응답은 버린다
      A.d = d;
      renderKpis(); renderDaily(); renderHourly(); renderStates(); renderCats(); renderInsights();
    } catch (e) { if (seq === A.seq) BL.handleError(e); }
  }

  function renderKpis() {
    const k = A.d.kpi;
    const card = (label, ic, tint, val, foot, color) => `<div class="card kpi"><div class="kpi-label">${label}<span class="kpi-icon ${tint}">${icon(ic, 'sm')}</span></div><div class="kpi-value" ${color ? `style="color:${color}"` : ''}>${val}</div><div class="kpi-foot">${foot}</div></div>`;
    const h = Math.floor((k.minutes || 0) / 60), m = Math.round((k.minutes || 0) % 60);
    const studyDays = A.d.daily.filter((x) => x.sessions).length;
    $('#kpis').innerHTML =
      card('학습 시간', 'clock', 'tint-green', h ? `${h}<small>시간</small> ${m}<small>분</small>` : `${m}<small>분</small>`, `${A.days}일 중 ${studyDays}일 학습`) +
      card('세션 수', 'play', 'tint-blue', `${k.sessions}<small>회</small>`, k.sessions ? `세션당 평균 ${fmt.minutes(k.minutes / k.sessions)}` : '기간 내 세션 없음') +
      card('평균 집중지수', 'brain', 'tint-violet', k.avg_attention == null ? '—' : `${fmt.num(k.avg_attention, 1)}<small>%</small>`, '유효 샘플 가중 평균', BL.attTone(k.avg_attention)) +
      card('집중 상태 비율', 'flame', 'tint-amber', k.focus_ratio == null ? '—' : `${fmt.num(k.focus_ratio, 1)}<small>%</small>`, k.avg_wrong_rate != null ? `같은 기간 오답률 ${fmt.pct(k.avg_wrong_rate, 1)}` : '채점 기록 없음');
  }

  function renderDaily() {
    const rows = A.d.daily;
    const label = (r) => (A.days <= 7 ? `${r.weekday}` : fmt.dateShort(r.date));
    const cfg = {
      att: { values: rows.map((r) => r.avg_attention), max: 100, fmt: (v) => `${Math.round(v)}`, sub: '하루 평균 집중지수', color: (v) => (v >= 60 ? '#16A34A' : v >= 45 ? '#0284C7' : '#F59E0B') },
      min: { values: rows.map((r) => (r.sessions ? r.minutes : null)), max: undefined, fmt: (v) => `${Math.round(v)}`, sub: '하루 학습 시간 (분)', color: () => '#2563EB' },
      wrong: { values: rows.map((r) => r.wrong_rate), max: 100, fmt: (v) => `${Math.round(v)}`, sub: '하루 오답률 (%) · 채점한 날만', color: (v) => BL.wrongTone(v) },
    }[A.metric];
    $('#daily-sub').textContent = `${A.d.range.from} ~ ${A.d.range.to} · ${cfg.sub}`;
    BLChart.bars($('#daily'), {
      height: 240, labels: rows.map(label), values: cfg.values, yMax: cfg.max, colors: cfg.color, yFormat: cfg.fmt,
      showValues: A.days <= 30, xLabelWidth: A.days <= 7 ? 30 : 40,
      tooltip: (i) => {
        const r = rows[i];
        return `<b>${fmt.date(r.date)}</b><br>${r.sessions ? `${r.sessions}회 · ${fmt.minutes(r.minutes)}<br>집중 ${fmt.pct(r.avg_attention, 1)}${r.wrong_rate != null ? ` · 오답률 ${fmt.pct(r.wrong_rate, 1)}` : ''}` : '학습 기록 없음'}`;
      },
      empty: '이 기간에 학습 기록이 없어요',
    });
  }

  function renderHourly() {
    const hs = A.d.hourly.filter((h) => h.samples > 0);
    if (!hs.length) { $('#hourly').innerHTML = BL.emptyHTML('clock', '시간대 데이터가 없어요'); $('#hourly-note').innerHTML = ''; return; }
    const lo = Math.max(0, Math.min(...hs.map((h) => h.hour)) - 1), hi = Math.min(23, Math.max(...hs.map((h) => h.hour)) + 1);
    const range = A.d.hourly.filter((h) => h.hour >= lo && h.hour <= hi);
    const reliable = hs.filter((h) => h.samples >= 300);
    const best = (reliable.length ? reliable : hs).reduce((a, b) => (a.avg_attention > b.avg_attention ? a : b));
    const worst = (reliable.length ? reliable : hs).reduce((a, b) => (a.avg_attention < b.avg_attention ? a : b));
    BLChart.bars($('#hourly'), {
      height: 200, labels: range.map((h) => `${h.hour}시`), values: range.map((h) => h.avg_attention), yMax: 100,
      colors: (v, i) => (range[i].hour === best.hour ? '#16A34A' : '#BFDBFE'), yFormat: (v) => `${Math.round(v)}`,
      tooltip: (i) => `<b>${range[i].hour}:00 ~ ${range[i].hour}:59</b><br>${range[i].samples ? `평균 집중 ${fmt.pct(range[i].avg_attention, 1)}<br>${fmt.minutes(range[i].samples / 60)} 측정` : '기록 없음'}`,
    });
    $('#hourly-note').innerHTML = `<div class="callout positive" style="padding:11px 13px">${icon('star', 'sm')}<span><b>${best.hour}시대</b>에 집중이 가장 잘 돼요 (평균 ${fmt.num(best.avg_attention, 1)})${best.hour !== worst.hour ? ` · 가장 낮은 시간대는 ${worst.hour}시대 (${fmt.num(worst.avg_attention, 1)})` : ''}. 고난도 자료는 ${best.hour}시대에 배치해보세요.</span></div>`;
  }

  function renderStates() {
    const s = A.d.states;
    const total = (s.focus || 0) + (s.relax || 0) + (s.drowsy || 0);
    $('#state-sub').textContent = `최근 ${A.days}일`;
    BLChart.donut($('#donut'), {
      size: 160, thickness: 20,
      segments: ['focus', 'relax', 'drowsy'].map((k) => ({ label: BL.state(k).label, value: s[k] || 0, color: BL.state(k).color })),
      center: { value: total ? fmt.pct(s.focus) : '—', label: '집중' },
    });
    $('#state-legend').innerHTML = ['focus', 'relax', 'drowsy'].map((k) =>
      `<div class="meter-row"><span class="lbl">${BL.state(k).emoji} ${BL.state(k).label}</span><div class="meter thin"><i style="width:${s[k] || 0}%;background:${BL.state(k).color}"></i></div><span class="val">${fmt.pct(s[k])}</span></div>`).join('');
  }

  function renderCats() {
    const c = A.d.categories;
    if (!c.length) { $('#cats').innerHTML = `<tbody><tr><td>${BL.emptyHTML('book', '기간 내 학습한 자료가 없어요')}</td></tr></tbody>`; return; }
    const maxMin = Math.max(...c.map((x) => x.minutes || 0), 1);
    $('#cats').innerHTML = `<thead><tr><th>카테고리</th><th>학습 시간</th><th class="r">세션</th><th class="r">평균 집중</th><th class="r">오답률</th></tr></thead><tbody>${c.map((x) => `<tr>
      <td><b>${esc(x.category)}</b></td>
      <td style="min-width:140px"><div class="row" style="gap:8px"><div class="meter thin" style="flex:1"><i style="width:${(x.minutes / maxMin) * 100}%;background:var(--primary)"></i></div><span class="num card-sub" style="width:58px;text-align:right">${fmt.minutes(x.minutes)}</span></div></td>
      <td class="r num">${x.sessions}</td>
      <td class="r num" style="font-weight:700;color:${BL.attTone(x.avg_attention)}">${fmt.pct(x.avg_attention, 1)}</td>
      <td class="r num" style="font-weight:700;color:${BL.wrongTone(x.wrong_rate)}">${fmt.pct(x.wrong_rate, 1)}</td></tr>`).join('')}</tbody>`;
  }

  function renderInsights() {
    const d = A.d, out = [];
    const studied = d.daily.filter((x) => x.sessions);
    if (!studied.length) { $('#insights').innerHTML = BL.emptyHTML('spark', '데이터가 쌓이면 패턴을 찾아드릴게요'); return; }
    const half = Math.floor(studied.length / 2);
    if (studied.length >= 4) {
      const avg = (arr) => arr.reduce((a, b) => a + (b.avg_attention || 0), 0) / arr.length;
      const diff = avg(studied.slice(half)) - avg(studied.slice(0, half));
      if (diff >= 2) out.push(['positive', 'trend', '집중도가 오르고 있어요', `기간 후반의 평균 집중지수가 전반보다 ${fmt.num(diff, 1)} 높아요.`]);
      else if (diff <= -2) out.push(['caution', 'trend-down', '집중도가 떨어지는 추세예요', `기간 후반의 평균 집중지수가 전반보다 ${fmt.num(-diff, 1)} 낮아요. 수면·학습 시간대를 점검해보세요.`]);
    }
    const cats = d.categories.filter((c) => c.avg_attention != null && c.sessions >= 2);
    if (cats.length >= 2) {
      const best = cats.reduce((a, b) => (a.avg_attention > b.avg_attention ? a : b));
      const worst = cats.reduce((a, b) => (a.avg_attention < b.avg_attention ? a : b));
      if (best !== worst) out.push(['info', 'book', `${best.category} 자료에서 가장 집중해요`, `${best.category} ${fmt.num(best.avg_attention, 1)} vs ${worst.category} ${fmt.num(worst.avg_attention, 1)}. 집중이 덜 되는 유형은 짧게 나눠서 공부해보세요.`]);
    }
    if (d.states.drowsy >= 20) out.push(['caution', 'coffee', '졸음 비율이 높아요', `측정 시간의 ${fmt.pct(d.states.drowsy)}가 졸음 상태였어요. 늦은 시간 학습을 줄이거나 시작 전 가볍게 움직여보세요.`]);
    const gap = d.daily.length - studied.length;
    if (A.days === 7 && gap >= 3) out.push(['info', 'calendar', `이번 주 ${gap}일은 쉬었어요`, '짧더라도 매일 한 세션씩 하면 연속 학습일과 집중 데이터가 함께 쌓여요.']);
    else if (studied.length >= Math.min(5, A.days)) out.push(['positive', 'flame', '꾸준히 공부하고 있어요', `${A.days}일 중 ${studied.length}일 학습했어요.`]);
    const tint = { positive: 'tint-green', caution: 'tint-amber', info: 'tint-blue' };
    $('#insights').innerHTML = (out.length ? out : [['info', 'info', '데이터를 더 모으는 중', '세션이 쌓이면 더 구체적인 패턴을 알려드릴게요.']]).slice(0, 4)
      .map(([t, ic, title, desc]) => `<div class="list-row" style="align-items:flex-start"><span class="kpi-icon ${tint[t]}">${icon(ic, 'sm')}</span><div class="grow"><div class="title" style="white-space:normal">${esc(title)}</div><div class="meta" style="font-size:13px;color:var(--text-3);line-height:1.6">${esc(desc)}</div></div></div>`).join('');
  }

  load();
})();
