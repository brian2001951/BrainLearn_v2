(function () {
  'use strict';
  const { $, $$, esc, fmt, icon } = BL;
  const G = { days: 0, d: null, sessions: [], groupBy: 'rating' };

  $$('#period button').forEach((b) => b.addEventListener('click', () => {
    $$('#period button').forEach((x) => x.classList.toggle('on', x === b));
    G.days = +b.dataset.d;
    load();
  }));

  async function load() {
    const seq = (G.seq = (G.seq || 0) + 1);
    try {
      const [d, s] = await Promise.all([
        BL.api('/api/grades', { query: { days: G.days } }),
        BL.api('/api/sessions', { query: { limit: 100 } }),
      ]);
      if (seq !== G.seq) return;   // 기간 버튼을 빠르게 바꿨으면 늦게 온 응답은 버린다
      G.d = d;
      G.sessions = s.items;
      render();
    } catch (e) { if (seq === G.seq) BL.handleError(e); }
  }

  function render() {
    const d = G.d, sm = d.summary;
    const root = $('#grade-root');
    const unscored = G.sessions.filter((s) => !s.score && s.material && (s.material.category !== '본문학습')).slice(0, 5);

    if (!sm.scored_sessions) {
      root.innerHTML = `<div class="card">${BL.emptyHTML('bar', G.days ? '이 기간에 채점된 세션이 없어요' : '아직 채점된 세션이 없어요',
        '학습 세션을 마칠 때 맞은 개수와 전체 문항 수를 입력하면 오답률이 자동으로 쌓여요', '<a class="btn primary" href="/session">학습 시작</a>')}</div>
        ${unscoredCard(unscored)}`;
      wireUnscored();
      return;
    }

    const delta = sm.prev_wrong_rate != null && sm.recent_wrong_rate != null ? Math.round((sm.recent_wrong_rate - sm.prev_wrong_rate) * 10) / 10 : null;
    const deltaHTML = delta == null ? '<span class="delta flat">비교 데이터 부족</span>'
      : delta < -0.5 ? `<span class="delta good">${icon('arrow-down', 'sm')}${Math.abs(delta)}%p</span> 이전 5회 대비`
      : delta > 0.5 ? `<span class="delta bad">${icon('arrow-up', 'sm')}${delta}%p</span> 이전 5회 대비`
      : '<span class="delta flat">변화 없음</span> 이전 5회 대비';
    const accuracy = sm.total_questions ? (sm.total_correct / sm.total_questions) * 100 : null;

    root.innerHTML = `
      <div class="grid g-4 mb-18">
        <div class="card kpi"><div class="kpi-label">평균 오답률<span class="kpi-icon tint-red">${icon('target', 'sm')}</span></div>
          <div class="kpi-value" style="color:${BL.wrongTone(sm.avg_wrong_rate)}">${fmt.num(sm.avg_wrong_rate, 1)}<small>%</small></div>
          <div class="kpi-foot">문항 수 가중 평균</div></div>
        <div class="card kpi"><div class="kpi-label">최근 5회 오답률<span class="kpi-icon tint-violet">${icon('trend', 'sm')}</span></div>
          <div class="kpi-value" style="color:${BL.wrongTone(sm.recent_wrong_rate)}">${fmt.num(sm.recent_wrong_rate, 1)}<small>%</small></div>
          <div class="kpi-foot">${deltaHTML}</div></div>
        <div class="card kpi"><div class="kpi-label">푼 문항<span class="kpi-icon tint-blue">${icon('pen', 'sm')}</span></div>
          <div class="kpi-value">${fmt.num(sm.total_questions)}<small>문항</small></div>
          <div class="kpi-foot">정답 ${fmt.num(sm.total_correct)}개 · 정답률 ${fmt.pct(accuracy, 1)}</div></div>
        <div class="card kpi"><div class="kpi-label">채점된 세션<span class="kpi-icon tint-green">${icon('check-circle', 'sm')}</span></div>
          <div class="kpi-value">${sm.scored_sessions}<small>회</small></div>
          <div class="kpi-foot"><span>${sm.best_category ? `강점 <b style="color:var(--success)">${esc(sm.best_category)}</b> · 약점 <b style="color:var(--wrong)">${esc(sm.worst_category)}</b>` : '카테고리별 2회 이상 풀면 강·약점이 보여요'}</span></div></div>
      </div>

      <div class="card mb-18">
        <div class="card-head">
          <div><div class="card-title">오답률 추이</div><div class="card-sub">세션별 오답률과 그 세션의 평균 집중지수 (둘 다 0~100)</div></div>
          <div class="dot-legend"><span><i style="background:var(--wrong)"></i>오답률</span><span><i style="background:#93C5FD"></i>평균 집중지수</span></div>
        </div>
        <div id="trend" style="min-height:260px"></div>
      </div>

      <div class="grid g-2 mb-18">
        <div class="card">
          <div class="card-head"><div><div class="card-title">카테고리별 오답률</div><div class="card-sub">자료 유형마다 얼마나 틀리는지</div></div></div>
          <div id="by-cat"></div>
          <div class="table-wrap mt-12"><table class="table" id="cat-table"></table></div>
        </div>
        <div class="card">
          <div class="card-head">
            <div><div class="card-title">상태별 오답률</div><div class="card-sub" id="grp-sub"></div></div>
            <div class="seg" id="grp"><button data-g="rating" class="${G.groupBy === 'rating' ? 'on' : ''}">자가평가</button><button data-g="state" class="${G.groupBy === 'state' ? 'on' : ''}">뇌파 상태</button></div>
          </div>
          <div id="by-grp" style="height:200px"></div>
          <div id="grp-insight" class="mt-12"></div>
        </div>
      </div>

      <div class="card mb-18">
        <div class="card-head">
          <div><div class="card-title">집중도와 오답률의 관계</div><div class="card-sub">점 하나가 한 세션 · 클릭하면 리포트로 이동</div></div>
          <div class="dot-legend"><span><i style="background:var(--focus)"></i>집중 우세</span><span><i style="background:var(--relax)"></i>이완 우세</span><span><i style="background:var(--drowsy)"></i>졸음 우세</span><span><i style="background:var(--violet);height:2px;width:14px"></i>추세선</span></div>
        </div>
        <div class="grid g-main-side" style="align-items:center">
          <div id="scatter"></div>
          <div id="corr-text"></div>
        </div>
      </div>

      ${unscoredCard(unscored)}

      <div class="card flush">
        <div class="card-head" style="padding:20px 20px 0"><div class="card-title">채점 기록</div><span class="card-sub">${d.history.length}개 세션</span></div>
        <div class="table-wrap"><table class="table" id="hist"></table></div>
      </div>`;

    renderTrend();
    renderCats();
    renderGroups();
    renderScatter();
    renderHistory();
    wireUnscored();
    $$('#grp button').forEach((b) => b.addEventListener('click', () => {
      G.groupBy = b.dataset.g;
      $$('#grp button').forEach((x) => x.classList.toggle('on', x === b));
      renderGroups();
    }));
  }

  function renderTrend() {
    const h = G.d.history;
    BLChart.line($('#trend'), {
      height: 260, yMax: 100, markers: true,
      labels: h.map((x) => x.started_at),
      xFormat: (v) => fmt.dateShort(v),
      series: [
        { name: '오답률', values: h.map((x) => x.wrong_rate), color: '#E11D48', area: true },
        { name: '평균 집중지수', values: h.map((x) => x.avg_attention), color: '#93C5FD', width: 1.75 },
      ],
      yFormat: (v) => `${Math.round(v)}`,
      tooltip: (i) => {
        const x = h[i];
        return `<b>${fmt.datetime(x.started_at)}</b> · ${esc(x.category)}<br>${esc(x.material_title)}<br>` +
          `<span class="sw" style="background:#E11D48"></span>오답률 ${fmt.pct(x.wrong_rate, 1)} (${x.correct_count}/${x.total_count})<br>` +
          `<span class="sw" style="background:#93C5FD"></span>평균 집중 ${fmt.pct(x.avg_attention, 1)}${x.self_rating ? ` · ${BL.rating(x.self_rating).emoji}` : ''}`;
      },
    });
  }

  function renderCats() {
    const c = G.d.by_category;
    BLChart.bars($('#by-cat'), {
      horizontal: true, labels: c.map((x) => x.category), values: c.map((x) => x.wrong_rate), yMax: 100,
      colors: (v) => BL.wrongTone(v), yFormat: (v) => `${v}%`, padLeft: 70,
      tooltip: (i) => `<b>${esc(c[i].category)}</b><br>${c[i].sessions}회 · ${c[i].total_questions}문항 중 ${c[i].correct}개 정답<br>오답률 ${fmt.pct(c[i].wrong_rate, 1)}`,
    });
    $('#cat-table').innerHTML = `<thead><tr><th>카테고리</th><th class="r">세션</th><th class="r">문항</th><th class="r">평균 집중</th></tr></thead><tbody>${
      c.map((x) => `<tr><td><b>${esc(x.category)}</b></td><td class="r num">${x.sessions}</td><td class="r num">${x.correct}/${x.total_questions}</td><td class="r num" style="color:${BL.attTone(x.avg_attention)};font-weight:700">${fmt.pct(x.avg_attention, 1)}</td></tr>`).join('')}</tbody>`;
  }

  function renderGroups() {
    const isRating = G.groupBy === 'rating';
    const src = isRating ? G.d.by_rating : G.d.by_state;
    const keys = isRating ? ['good', 'soso', 'bad'] : ['focus', 'relax', 'drowsy'];
    const labels = keys.map((k) => (isRating ? `${BL.rating(k).emoji} ${BL.rating(k).short}` : `${BL.state(k).emoji} ${BL.state(k).label}`));
    const vals = keys.map((k) => (src[k] ? src[k].wrong_rate : null));
    $('#grp-sub').textContent = isRating ? '세션 종료 때 남긴 체감 집중도 기준' : '세션에서 가장 오래 유지된 뇌파 상태 기준';
    BLChart.bars($('#by-grp'), {
      height: 200, labels, values: vals, yMax: 100, barMax: 56,
      colors: keys.map((k) => (isRating ? BL.rating(k).color : BL.state(k).color)),
      yFormat: (v) => `${v}%`, xLabelWidth: 70,
      tooltip: (i) => `<b>${labels[i]}</b><br>${src[keys[i]] ? `${src[keys[i]].sessions}개 세션 · 오답률 ${fmt.pct(vals[i], 1)}` : '해당 세션 없음'}`,
    });
    const good = vals[0], bad = vals[2];
    let msg;
    if (good != null && bad != null) {
      const gap = Math.round((bad - good) * 10) / 10;
      msg = gap > 2
        ? `${isRating ? '"집중 잘 됐다"고 느낀 세션' : '집중 상태가 우세한 세션'}의 오답률이 ${isRating ? '"집중 안 됐다"는 세션' : '졸음 우세 세션'}보다 <b>${gap}%p 낮아요.</b> 컨디션 관리가 곧 성적이에요.`
        : gap < -2 ? `특이하게도 ${isRating ? '집중이 안 됐다고 느낀' : '졸음이 많았던'} 세션의 오답률이 더 낮아요. 쉬운 자료를 그때 풀었을 수 있어요.`
        : '상태에 따른 오답률 차이가 크지 않아요.';
    } else msg = '두 가지 이상 상태의 세션이 쌓이면 비교할 수 있어요.';
    $('#grp-insight').innerHTML = `<div class="callout info" style="padding:11px 13px">${icon('info', 'sm')}<span>${msg}</span></div>`;
  }

  function renderScatter() {
    const h = G.d.history.filter((x) => x.avg_attention != null);
    const c = G.d.correlation;
    const xs = h.map((x) => x.avg_attention);
    const xMin = xs.length ? Math.max(0, Math.floor((Math.min(...xs) - 8) / 10) * 10) : 0;
    const xMax = xs.length ? Math.min(100, Math.ceil((Math.max(...xs) + 8) / 10) * 10) : 100;
    BLChart.scatter($('#scatter'), {
      height: 280, xMin, xMax: Math.max(xMax, xMin + 20), yMin: 0, yMax: 100,
      xLabel: '세션 평균 집중지수', yLabel: '오답률 (%)',
      trend: c ? { slope: c.slope, intercept: c.intercept } : null,
      points: h.map((x) => ({
        x: x.avg_attention, y: x.wrong_rate, color: BL.state(x.dominant_state).color, id: x.session_id,
        label: `<b>${fmt.datetime(x.started_at)}</b><br>${esc(x.material_title)}<br>집중 ${fmt.pct(x.avg_attention, 1)} · 오답률 ${fmt.pct(x.wrong_rate, 1)}`,
      })),
      onClick: (p) => (location.href = `/report?session_id=${p.id}`),
    });
    let txt;
    if (!c) txt = BL.emptyHTML('info', '채점 세션이 3개 이상 필요해요');
    else {
      const r = c.r, strength = Math.abs(r) >= 0.5 ? '뚜렷한' : Math.abs(r) >= 0.3 ? '약한' : '거의 없는';
      const dir = r < 0 ? '집중도가 높을수록 오답률이 낮아지는' : '집중도가 높아도 오답률이 줄지 않는';
      const per10 = Math.round(-c.slope * 10 * 10) / 10;
      txt = `<div style="padding:8px">
        <div class="card-sub">상관계수 r</div>
        <div class="num" style="font-size:36px;font-weight:800;letter-spacing:-.04em;color:${r < -0.3 ? 'var(--success)' : 'var(--text-2)'}">${r.toFixed(2)}</div>
        <p style="margin-top:8px;color:var(--text-2);line-height:1.7">${Math.abs(r) < 0.3 ? '집중도와 오답률 사이에 <b>뚜렷한 관계가 아직 보이지 않아요.</b> 세션이 더 쌓이면 다시 확인해보세요.' : `${dir} <b>${strength} 경향</b>이 있어요.`}</p>
        ${Math.abs(r) >= 0.3 && r < 0 ? `<div class="callout positive mt-12" style="padding:11px 13px">${icon('trend', 'sm')}<span>평균 집중지수가 <b>10 오를 때마다 오답률이 약 ${per10}%p</b> 줄어드는 셈이에요.</span></div>` : ''}
        <p class="card-sub mt-12">세션 ${c.n}개 기준 · 상관관계는 인과관계를 뜻하지 않아요</p></div>`;
    }
    $('#corr-text').innerHTML = txt;
  }

  function renderHistory() {
    const h = [...G.d.history].reverse();
    $('#hist').innerHTML = `<thead><tr><th>날짜</th><th>자료</th><th class="c">점수</th><th class="r">오답률</th><th class="r">평균 집중</th><th class="c">자가평가</th><th class="c">주요 상태</th><th></th></tr></thead>
      <tbody>${h.map((x) => `<tr>
        <td class="num" style="white-space:nowrap">${fmt.datetime(x.started_at)}</td>
        <td class="ellipsis" title="${esc(x.material_title)}"><span class="tag gray" style="margin-right:6px">${esc(x.category)}</span>${esc(x.material_title)}</td>
        <td class="c num" style="font-weight:700">${x.correct_count}/${x.total_count}</td>
        <td class="r num" style="font-weight:800;color:${BL.wrongTone(x.wrong_rate)}">${fmt.pct(x.wrong_rate, 1)}</td>
        <td class="r num">${fmt.pct(x.avg_attention, 1)}</td>
        <td class="c" style="font-size:18px" title="${x.self_rating ? esc(BL.rating(x.self_rating).label) : ''}">${x.self_rating ? BL.rating(x.self_rating).emoji : '—'}</td>
        <td class="c">${BL.stateTag(x.dominant_state)}</td>
        <td class="r" style="white-space:nowrap">
          <button class="btn ghost sm icon" data-edit="${x.session_id}" title="성적 수정" aria-label="성적 수정">${icon('edit', 'sm')}</button>
          <a class="btn ghost sm icon" href="/report?session_id=${x.session_id}" title="리포트" aria-label="리포트">${icon('report', 'sm')}</a>
        </td></tr>`).join('')}</tbody>`;
    $$('#hist [data-edit]').forEach((b) => b.addEventListener('click', () => {
      const x = G.d.history.find((y) => y.session_id === +b.dataset.edit);
      BLW.editScore({
        session_id: x.session_id, title: `${fmt.datetime(x.started_at)} · ${x.material_title}`,
        score: { correct_count: x.correct_count, total_count: x.total_count }, onChange: load,
      });
    }));
  }

  function unscoredCard(list) {
    if (!list.length) return '';
    return `<div class="card mb-18">
      <div class="card-head"><div><div class="card-title">${icon('alert')}성적을 입력하지 않은 세션</div><div class="card-sub">문제 풀이 자료인데 맞은 개수가 비어 있어요</div></div></div>
      ${list.map((s) => `<div class="list-row"><div class="grow"><div class="title">${esc(s.material.title)}</div><div class="meta">${fmt.datetime(s.started_at)} · ${esc(s.material.category)} · ${fmt.duration(s.duration_seconds)}</div></div>
        <button class="btn soft sm" data-score="${s.session_id}">${icon('edit', 'sm')}성적 입력</button></div>`).join('')}</div>`;
  }
  function wireUnscored() {
    $$('[data-score]').forEach((b) => b.addEventListener('click', () => {
      const s = G.sessions.find((x) => x.session_id === +b.dataset.score);
      BLW.editScore({ session_id: s.session_id, score: null, question_count: s.material && s.material.question_count, title: `${fmt.datetime(s.started_at)} · ${s.material.title}`, onChange: load });
    }));
  }

  load();
})();
