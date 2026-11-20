(function () {
  'use strict';
  const { $, $$, esc, fmt, icon } = BL;
  const R = { id: null, d: null, samples: [], grades: null, overall: null };

  /* -------------------------------------------------------------- boot */
  async function boot() {
    let id = parseInt(BL.qs('session_id'), 10);
    let list;
    try {
      list = await BL.api('/api/sessions', { query: { limit: 40 } });
    } catch (e) { return BL.handleError(e); }
    renderSelect(list.items, id);
    if (!id) {
      if (!list.items.length) {
        $('#report-root').innerHTML = `<div class="card">${BL.emptyHTML('report', '아직 완료된 세션이 없어요', '학습 세션을 마치면 여기에서 리포트를 볼 수 있어요', '<a class="btn primary" href="/session">첫 학습 시작하기</a>')}</div>`;
        $('#sess-select').classList.add('hidden');
        return;
      }
      id = list.items[0].session_id;
      history.replaceState(null, '', `/report?session_id=${id}`);
      $('#sess-select').value = id;
    }
    R.id = id;
    savedBanner();
    await load();
  }

  function renderSelect(items, cur) {
    const sel = $('#sess-select');
    sel.innerHTML = items.map((s) => {
      const t = s.material ? s.material.title : '자유 학습';
      const sc = s.score ? ` · 오답 ${fmt.pct(s.score.wrong_rate)}` : '';
      return `<option value="${s.session_id}" ${s.session_id === cur ? 'selected' : ''}>${fmt.datetime(s.started_at)} · ${esc(t.length > 26 ? t.slice(0, 26) + '…' : t)}${sc}</option>`;
    }).join('');
    if (cur && !items.some((s) => s.session_id === cur)) sel.insertAdjacentHTML('afterbegin', `<option value="${cur}" selected>세션 #${cur}</option>`);
    sel.onchange = () => (location.href = `/report?session_id=${sel.value}`);
  }

  function savedBanner() {
    if (!BL.qs('saved')) return;
    const retrain = !!BL.qs('retrain');
    $('#saved-banner').innerHTML = `
      <div class="callout positive mb-16"><svg class="ic"><use href="#i-check-circle"/></svg><div><b>세션이 저장됐어요</b>수고했어요! 아래에서 이번 세션을 돌아보고 틀린 문항을 오답노트에 추가하세요.</div></div>
      ${retrain ? `<div class="callout violet mb-16" id="retrain-note"><span class="spinner" style="margin-top:2px"></span><div><b>개인화 모델을 다시 학습하고 있어요</b>방금 남긴 자가평가가 내 뇌파 기준에 반영됩니다.</div></div>` : ''}`;
    history.replaceState(null, '', `/report?session_id=${R.id}`);
    document.addEventListener('bl:model-updated', (e) => {
      const n = $('#retrain-note');
      if (n) n.innerHTML = `${icon('check-circle')}<div><b>개인화 모델 업데이트 완료</b>검증 정확도 ${fmt.pct(e.detail.cv_accuracy, 1)} · 다음 세션부터 적용돼요.</div>`;
    });
  }

  async function load() {
    try {
      const [d, smp, grades, overall] = await Promise.all([
        BL.api(`/api/session/${R.id}`),
        BL.api(`/api/session/${R.id}/samples`, { query: { max: 360 } }),
        BL.api('/api/grades'),
        BL.api('/api/analysis/overview', { query: { days: 90 } }),
      ]);
      Object.assign(R, { d, samples: smp.items, grades, overall });
      render();
    } catch (e) {
      if (e.status === 404) {
        $('#report-root').innerHTML = `<div class="card">${BL.emptyHTML('alert', '세션을 찾을 수 없어요', '삭제됐거나 다른 계정의 세션이에요', '<a class="btn" href="/report">최근 리포트 보기</a>')}</div>`;
      } else BL.handleError(e);
    }
  }

  /* -------------------------------------------------------------- 분석 */
  function analyze() {
    const s = R.samples;
    const valid = s.filter((x) => x.state !== 'unknown');
    const step = s.length > 1 ? Math.max(1, (s[s.length - 1].t - s[0].t) / (s.length - 1)) : 1;
    // 최장 연속 집중
    let best = { len: 0, start: null, end: null }, cur = null;
    s.forEach((x) => {
      if (x.state === 'focus') {
        if (!cur) cur = { start: x, n: 0, sum: 0 };
        cur.n++; cur.sum += x.attention; cur.end = x;
        if (cur.n > best.len) best = { len: cur.n, start: cur.start, end: cur.end, att: cur.sum / cur.n };
      } else if (x.state !== 'unknown') cur = null;
    });
    const goldenSec = Math.round(best.len * step);
    // 10구간
    const segs = Array.from({ length: 10 }, (_, i) => {
      const chunk = valid.slice(Math.floor((i * valid.length) / 10), Math.floor(((i + 1) * valid.length) / 10));
      return chunk.length ? Math.round((chunk.filter((x) => x.state === 'focus').length / chunk.length) * 100) : null;
    });
    // 피로도: 후반 졸음 비율 - 전반 졸음 비율
    const half = Math.floor(valid.length / 2);
    const dr = (arr) => (arr.length ? (arr.filter((x) => x.state === 'drowsy').length / arr.length) * 100 : 0);
    const fatigue = Math.round(dr(valid.slice(half)) - dr(valid.slice(0, half)));
    return { valid, step, golden: best, goldenSec, segs, fatigue };
  }

  /* -------------------------------------------------------------- 렌더 */
  function render() {
    const d = R.d, e = d.eeg, a = analyze();
    const mat = d.material;
    const rating = BL.rating(d.self_rating);
    const hasEEG = e.valid_samples > 0;
    const myAvgAtt = R.overall && R.overall.kpi.avg_attention;

    $('#report-root').innerHTML = `
      <section class="r-hero">
        <div class="r-hero-grid">
          <div style="min-width:0">
            <div class="eyebrow">세션 #${d.session_id} · ${fmt.full(d.started_at)}</div>
            <h2>${esc(mat ? mat.title : '자유 학습')}</h2>
            <div class="meta">
              ${mat ? `<span class="pill">${esc(mat.category)}</span>` : ''}
              <span class="pill">${icon('clock', 'sm')}${fmt.duration(d.duration_seconds)}</span>
              ${rating ? `<span class="pill">${rating.emoji} ${rating.label}</span>` : ''}
              <span class="pill">${e.label_source === 'ml' ? '🤖 개인화 모델 분류' : '📊 기본 규칙 분류'}</span>
            </div>
          </div>
          <div class="score-box" id="score-box">${scoreBoxHTML(d.score)}</div>
        </div>
        <div class="stats">
          <div><b>${fmt.pct(e.avg_attention, 1)}</b><span>평균 집중지수</span></div>
          <div><b>${fmt.pct(e.focus_ratio, 1)}</b><span>집중 상태 비율</span></div>
          <div><b>${a.goldenSec ? fmt.clock(a.goldenSec) : '—'}</b><span>최장 연속 집중</span></div>
          <div><b>${fmt.num(e.valid_samples)}개</b><span>유효 뇌파 샘플</span></div>
        </div>
      </section>

      <div class="row wrap mt-16 mb-18" style="gap:8px">
        <button class="btn" id="act-score">${icon('edit', 'sm')}${d.score ? '성적 수정' : '성적 입력'}</button>
        <button class="btn" id="act-wrong">${icon('target', 'sm')}틀린 문항 오답노트에 추가</button>
        ${mat ? `<a class="btn" href="/session?material_id=${mat.material_id}">${icon('refresh', 'sm')}이 자료 다시 학습</a>` : ''}
        <span style="flex:1"></span>
        <button class="btn ghost" id="act-del" style="color:var(--danger)">${icon('trash', 'sm')}세션 삭제</button>
      </div>

      ${hasEEG && e.valid_samples < 120 ? `<div class="callout info mb-18">${icon('info')}<div><b>짧은 세션이라 분석 신뢰도가 낮아요</b>유효 뇌파 ${e.valid_samples}초 분량이에요. 집중 패턴은 10분 이상 세션부터 의미 있게 보여요.</div></div>` : ''}
      ${!hasEEG ? `<div class="callout caution mb-18">${icon('alert')}<div><b>이 세션에는 유효한 뇌파 데이터가 없어요</b>헤드셋 연결 없이 진행됐거나 신호가 불안정했어요. 시간과 성적만 기록됐습니다.</div></div>` : ''}

      <div class="card mb-18">
        <div class="card-head">
          <div><div class="card-title">집중도 타임라인</div><div class="card-sub">배경색은 그 시점의 인지 상태예요 · 마우스를 올려 자세히 보기</div></div>
          <div class="dot-legend"><span><i style="background:#2563EB"></i>집중지수</span><span><i style="background:#94A3B8"></i>안정지수</span><span><i style="background:var(--focus)"></i>집중</span><span><i style="background:var(--relax)"></i>이완</span><span><i style="background:var(--drowsy)"></i>졸음</span></div>
        </div>
        <div id="tl" style="min-height:260px"></div>
      </div>

      <div class="grid g-2 mb-18">
        <div class="card">
          <div class="card-head"><div class="card-title">인지 상태 분포</div><span class="card-sub">${e.label_source === 'ml' ? '개인화 모델 기준' : '기본 규칙 기준'}</span></div>
          <div class="row" style="gap:24px;align-items:center;flex-wrap:wrap">
            <div id="donut" style="width:150px"></div>
            <table class="state-table" style="flex:1;min-width:200px">
              ${['focus', 'relax', 'drowsy'].map((k) => {
                const b = e.by_state[k] || {};
                return `<tr><td>${BL.stateTag(k)}</td><td class="num" style="font-weight:700">${fmt.pct(b.ratio, 1)}</td><td class="num muted" style="text-align:right">평균 집중 ${fmt.num(b.avg_attention)}</td></tr>`;
              }).join('')}
            </table>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><div><div class="card-title">구간별 집중 비율</div><div class="card-sub">세션을 10등분해서 본 집중 상태 비율</div></div></div>
          <div id="segs" style="height:150px"></div>
          <div class="callout ${a.fatigue > 12 ? 'caution' : a.fatigue < -10 ? 'positive' : 'info'} mt-12" style="padding:11px 13px">
            ${icon(a.fatigue > 12 ? 'coffee' : a.fatigue < -10 ? 'trend' : 'info', 'sm')}
            <span>${a.fatigue > 12 ? `후반부에 졸음이 <b>${a.fatigue}%p</b> 늘었어요. 세션을 나누거나 중간에 짧게 쉬어보세요.` : a.fatigue < -10 ? `시간이 갈수록 집중이 좋아졌어요. 워밍업 후 본 학습 패턴이 잘 맞아요.` : '전반과 후반의 집중이 고르게 유지됐어요.'}</span>
          </div>
        </div>
      </div>

      <div class="grid g-2 mb-18">
        <div class="card">
          <div class="card-head"><div class="card-title">나의 평균과 비교</div><a class="card-link" href="/grade">성적 분석 ${icon('chev-r', 'sm')}</a></div>
          <div id="compare"></div>
        </div>
        <div class="card">
          <div class="card-head"><div class="card-title">${icon('spark')}AI 인사이트</div></div>
          <div id="insights"></div>
        </div>
      </div>

      ${d.notes ? `<div class="card mb-18"><div class="card-head"><div class="card-title">${icon('pen')}세션 메모</div></div><p style="white-space:pre-wrap;color:var(--text-2)">${esc(d.notes)}</p></div>` : ''}

      <div class="card">
        <div class="card-head"><div class="card-title">${icon('target')}다음 세션 전략</div></div>
        <div class="grid g-3" id="strategies"></div>
        <div class="row mt-16" style="justify-content:center"><a class="btn primary lg" href="/session">${icon('play')}다음 학습 시작</a></div>
      </div>`;

    renderTimeline();
    BLChart.donut($('#donut'), {
      size: 150, thickness: 18,
      segments: ['focus', 'relax', 'drowsy'].map((k) => ({ label: BL.state(k).label, value: (e.by_state[k] || {}).count || 0, color: BL.state(k).color })),
      center: { value: fmt.pct(e.focus_ratio), label: '집중' },
    });
    BLChart.bars($('#segs'), {
      height: 150, labels: a.segs.map((_, i) => `${i + 1}`), values: a.segs, yMax: 100, hideAxis: true, padLeft: 4,
      colors: (v) => (v >= 60 ? '#16A34A' : v >= 35 ? '#0284C7' : '#F59E0B'),
      yFormat: (v) => `${Math.round(v)}`,
      tooltip: (i) => `<b>${i + 1}구간</b> (${i * 10}~${(i + 1) * 10}%)<br>집중 비율 ${a.segs[i] == null ? '—' : a.segs[i] + '%'}`,
    });
    renderCompare(myAvgAtt);
    renderInsights(a, myAvgAtt);
    renderStrategies(a);

    $('#act-score').onclick = openScore;
    $('#act-wrong').onclick = openWrong;
    $('#act-del').onclick = delSession;
  }

  function scoreBoxHTML(sc) {
    if (!sc) {
      return `<div style="flex:1"><div class="lbl">문제 풀이 결과</div><div style="font-size:15px;font-weight:700;margin-top:4px">아직 입력하지 않았어요</div>
        <button class="btn sm mt-12" id="hero-score" style="background:#fff;color:var(--primary);border-color:#fff">${icon('edit', 'sm')}성적 입력</button></div>`;
    }
    const pct = sc.accuracy;
    const C = 2 * Math.PI * 30;
    return `<svg width="76" height="76" viewBox="0 0 76 76" aria-hidden="true">
        <circle cx="38" cy="38" r="30" fill="none" stroke="rgba(255,255,255,.2)" stroke-width="8"/>
        <circle cx="38" cy="38" r="30" fill="none" stroke="#fff" stroke-width="8" stroke-linecap="round" stroke-dasharray="${(pct / 100) * C} ${C}" transform="rotate(-90 38 38)"/>
        <text x="38" y="43" text-anchor="middle" fill="#fff" font-size="15" font-weight="800">${Math.round(pct)}%</text></svg>
      <div><div class="lbl">정답 ${sc.correct_count} / ${sc.total_count}</div>
        <div class="big">${fmt.pct(sc.wrong_rate, 1)}</div><div class="lbl">오답률 · ${sc.wrong_count}문항 틀림</div></div>`;
  }

  function renderTimeline() {
    const s = R.samples;
    const el = $('#tl');
    if (!s.length) { el.innerHTML = BL.emptyHTML('activity', '기록된 뇌파 샘플이 없어요'); return; }
    const t0 = R.d.started_at;
    BLChart.line(el, {
      height: 260,
      labels: s.map((x) => x.t),
      xFormat: (t) => fmt.clock(t),
      series: [
        { name: '집중지수', values: s.map((x) => (x.state === 'unknown' ? null : x.attention)), color: '#2563EB', area: true },
        { name: '안정지수', values: s.map((x) => (x.state === 'unknown' ? null : x.meditation)), color: '#CBD5E1', width: 1.25 },
      ],
      yMax: 100,
      bands: BL.stateBands(s.map((x) => x.state)),
      tooltip: (i) => {
        const x = s[i], S = BL.state(x.state);
        const clock = new Date(new Date(t0.replace(' ', 'T')).getTime() + x.t * 1000);
        return `<b>${Math.floor(x.t / 60)}분 ${x.t % 60}초</b> <span style="opacity:.7">(${fmt.time(clock)})</span><br>${S.emoji} ${S.label}<br>집중 ${x.attention} · 안정 ${x.meditation}`;
      },
    });
  }

  function renderCompare(myAvgAtt) {
    const d = R.d, g = R.grades, sc = d.score;
    const catRow = d.material && g.by_category.find((c) => c.category === d.material.category);
    const rows = [];
    const meter = (label, v, color, note) =>
      `<div class="cmp-row"><span class="muted">${label}</span><div class="meter"><i style="width:${v == null ? 0 : BL.clamp(v, 0, 100)}%;background:${color}"></i></div><b class="num" style="text-align:right">${v == null ? '—' : fmt.pct(v, 1)}</b></div>`;
    rows.push(`<div class="card-sub mb-12">오답률 (낮을수록 좋아요)</div>`);
    rows.push(meter('이번 세션', sc ? sc.wrong_rate : null, sc ? BL.wrongTone(sc.wrong_rate) : 'var(--line)'));
    rows.push(meter('나의 평균', g.summary.avg_wrong_rate, '#CBD5E1'));
    if (catRow) rows.push(meter(`${d.material.category} 평균`, catRow.wrong_rate, '#CBD5E1'));
    rows.push(`<div class="card-sub mb-12 mt-16">평균 집중지수 (높을수록 좋아요)</div>`);
    rows.push(meter('이번 세션', d.eeg.avg_attention, BL.attTone(d.eeg.avg_attention)));
    rows.push(meter('최근 90일 평균', myAvgAtt, '#CBD5E1'));
    let verdict = '';
    if (sc && g.summary.avg_wrong_rate != null) {
      const diff = Math.round((sc.wrong_rate - g.summary.avg_wrong_rate) * 10) / 10;
      verdict = diff <= -3 ? `<div class="callout positive mt-12" style="padding:11px 13px">${icon('trend', 'sm')}<span>평소보다 오답률이 <b>${Math.abs(diff)}%p 낮았어요</b>. 잘했어요!</span></div>`
        : diff >= 3 ? `<div class="callout caution mt-12" style="padding:11px 13px">${icon('alert', 'sm')}<span>평소보다 오답률이 <b>${diff}%p 높았어요</b>. 틀린 문항을 오답노트에 추가해 복습하세요.</span></div>`
        : `<div class="callout info mt-12" style="padding:11px 13px">${icon('info', 'sm')}<span>평소와 비슷한 오답률이에요.</span></div>`;
    } else if (!sc) {
      verdict = `<div class="callout info mt-12" style="padding:11px 13px">${icon('info', 'sm')}<span>성적을 입력하면 평균과 비교할 수 있어요.</span></div>`;
    }
    $('#compare').innerHTML = rows.join('') + verdict;
  }

  function renderInsights(a, myAvgAtt) {
    const d = R.d, e = d.eeg, sc = d.score, out = [];
    const add = (type, ic, title, desc) => out.push({ type, ic, title, desc });
    const tint = { positive: 'tint-green', caution: 'tint-amber', info: 'tint-blue', violet: 'tint-violet' };
    if (!e.valid_samples) add('caution', 'headset', '뇌파 데이터 없음', '다음 세션은 헤드셋 신호(오른쪽 위 표시)가 초록색인지 확인하고 시작하세요.');
    else if (e.focus_ratio >= 55) add('positive', 'flame', '높은 집중력 유지', `세션의 ${fmt.pct(e.focus_ratio)}를 집중 상태로 보냈어요. 이 조건(시간대·자료 난이도)을 기억해두세요.`);
    else if (e.focus_ratio >= 35) add('info', 'activity', '보통 수준의 집중', `집중 비율 ${fmt.pct(e.focus_ratio)}. 시작 전 목표 문항 수를 정해두면 집중 유지에 도움이 돼요.`);
    else add('caution', 'alert', '집중도 개선이 필요해요', `집중 비율이 ${fmt.pct(e.focus_ratio)}로 낮아요. 20~25분 단위로 짧게 끊어보세요.`);

    if (a.goldenSec >= 120 && a.golden.start) add('positive', 'star', `${fmt.duration(a.goldenSec)} 연속 집중`, `${Math.floor(a.golden.start.t / 60)}분 무렵부터 가장 길게 집중했어요. 핵심 문제는 세션 이 지점에 배치해보세요.`);

    if (sc && e.drowsy_ratio >= 25 && sc.wrong_rate >= 25) add('caution', 'coffee', '졸음과 오답이 함께 높아요', `졸음 비율 ${fmt.pct(e.drowsy_ratio)} · 오답률 ${fmt.pct(sc.wrong_rate)}. 컨디션이 좋을 때 같은 자료로 다시 풀어보세요.`);
    else if (sc && e.focus_ratio >= 50 && sc.wrong_rate >= 30) add('info', 'book', '집중했는데 많이 틀렸어요', '집중 상태에서의 오답은 개념 이해 부족일 가능성이 커요. 본문학습 자료로 개념부터 다지세요.');
    else if (sc && sc.wrong_rate <= 15) add('positive', 'award', '정확도 우수', `오답률 ${fmt.pct(sc.wrong_rate)}. 한 단계 높은 난이도에 도전해볼 때예요.`);

    if (d.self_rating && e.valid_samples) {
      const felt = { good: 'focus', soso: 'relax', bad: 'drowsy' }[d.self_rating];
      if (felt !== e.dominant_state) add('violet', 'cpu', '체감과 뇌파가 달랐어요', `스스로는 "${BL.rating(d.self_rating).label}"라고 느꼈지만 뇌파는 ${BL.state(e.dominant_state).label} 상태가 가장 많았어요. 이런 차이를 개인화 모델이 학습해요.`);
      else add('violet', 'cpu', '체감과 뇌파가 일치해요', '자가평가와 뇌파 상태가 같은 방향이에요. 모델이 이 패턴을 확실한 학습 데이터로 사용해요.');
    }
    $('#insights').innerHTML = out.slice(0, 4).map((x) =>
      `<div class="insight"><div class="ico ${tint[x.type]}">${icon(x.ic, 'sm')}</div><div><b>${esc(x.title)}</b><span>${esc(x.desc)}</span></div></div>`).join('');
  }

  function renderStrategies(a) {
    const d = R.d, e = d.eeg, sc = d.score, st = [];
    const h = new Date(d.started_at.replace(' ', 'T')).getHours();
    if (e.focus_ratio >= 50) st.push(['clock', 'tint-blue', `${h}시대 유지`, `이번 세션처럼 ${h}시 무렵에 고난도 자료를 배치하세요.`]);
    else st.push(['clock', 'tint-blue', '시간대 바꿔보기', '집중 분석 페이지에서 내 집중 골든타임을 확인하고 그 시간에 공부해보세요.']);
    if (sc && sc.wrong_rate >= 30) st.push(['target', 'tint-red', '오답 복습 먼저', '다음 세션 시작 전 오답노트의 틀린 문항부터 다시 풀어보세요.']);
    else if (e.focus_ratio >= 55 && (!sc || sc.wrong_rate <= 20)) st.push(['award', 'tint-violet', '난이도 올리기', '최다오답·최상위 자료로 한 단계 높여 도전해보세요.']);
    else st.push(['book', 'tint-green', '중급 자료로 훈련', '최다빈출 자료로 집중 유지 시간을 조금씩 늘려가세요.']);
    if (a.fatigue > 12) st.push(['coffee', 'tint-amber', `${Math.max(15, Math.round(d.duration_seconds / 120 / 5) * 5)}분 단위로 나누기`, '후반 피로가 보였어요. 세션을 둘로 나누고 사이에 5분 쉬세요.']);
    else st.push(['refresh', 'tint-sky', '같은 패턴 유지', '집중이 고르게 유지됐어요. 지금 세션 길이가 잘 맞아요.']);
    $('#strategies').innerHTML = st.map(([ic, t, title, desc]) => `<div class="strat"><div class="ic-box ${t}">${icon(ic)}</div><b>${esc(title)}</b><p>${esc(desc)}</p></div>`).join('');
  }

  /* -------------------------------------------------------------- 성적 모달 */
  function openScore() {
    BLW.editScore({
      session_id: R.id, score: R.d.score,
      question_count: R.d.material && R.d.material.question_count,
      title: R.d.material ? `[${R.d.material.category}] ${R.d.material.title}` : '자유 학습',
      onChange: async (score) => { R.d.score = score; R.grades = await BL.api('/api/grades'); render(); },
    });
  }
  document.addEventListener('click', (e) => { if (e.target.closest('#hero-score')) openScore(); });

  /* -------------------------------------------------------------- 오답 모달 */
  const parseQs = (text) => BL.parseQuestions(text).nums;
  function openWrong() {
    const d = R.d;
    $('#wn-sub').textContent = `${d.material ? `[${d.material.category}] ${d.material.title}` : '자유 학습'} · ${fmt.datetime(d.started_at)}`;
    $('#wn-q').value = '';
    $('#wn-note').value = '';
    $('#wn-chips').innerHTML = '';
    $('#wn-save').disabled = false;
    const dom = d.eeg.valid_samples ? d.eeg.dominant_state : 'unknown';
    $('#wn-state').value = dom;
    $('#wn-state-hint').textContent = d.eeg.valid_samples ? `이 세션에서 가장 많았던 상태(${BL.state(dom).label})로 미리 골라뒀어요.` : '';
    BL.modal.open('wn-modal');
  }
  $('#wn-q').addEventListener('input', (e) => {
    const { nums: qs, bad } = BL.parseQuestions(e.target.value);
    const max = R.d.score ? R.d.score.wrong_count : null;
    $('#wn-chips').innerHTML = qs.map((q) => `<span>${q}번</span>`).join('') +
      (bad.length ? `<em class="hint err" style="margin:0;align-self:center">알 수 없는 번호: ${BL.esc(bad.join(', '))} (1~500, 예: 3, 7, 12-14)</em>` : '') +
      (max != null && qs.length > max ? `<em class="hint err" style="margin:0;align-self:center">입력한 오답 수(${max})보다 많아요</em>` : '');
    $('#wn-save').disabled = bad.length > 0;
  });
  $('#wn-save').addEventListener('click', async () => {
    const { nums: qs, bad } = BL.parseQuestions($('#wn-q').value);
    if (bad.length) return;
    const d = R.d;
    const btn = $('#wn-save'); BL.busy(btn, true);
    try {
      const r = await BL.api('/api/wrongnote', {
        method: 'POST',
        body: {
          material_id: d.material ? d.material.material_id : null, session_id: d.session_id,
          question_nums: qs, eeg_state: $('#wn-state').value,
          attention: Math.round(d.eeg.avg_attention || 0), note: $('#wn-note').value.trim(),
        },
      });
      BL.modal.close('wn-modal');
      BL.toast(`오답노트에 ${r.created.length}건 추가했어요`, 'success');
      BL.refreshWrongBadge();
    } catch (e) { BL.handleError(e); } finally { BL.busy(btn, false); }
  });

  /* -------------------------------------------------------------- 삭제 */
  async function delSession() {
    const ok = await BL.confirm({ title: '이 세션을 삭제할까요?', message: '뇌파 기록과 성적이 모두 삭제되고 되돌릴 수 없어요. 연결된 오답노트는 남아요.', confirmText: '삭제', danger: true });
    if (!ok) return;
    try {
      await BL.api(`/api/session/${R.id}`, { method: 'DELETE' });
      BL.toast('세션을 삭제했어요', 'info');
      setTimeout(() => (location.href = '/report'), 500);
    } catch (e) { BL.handleError(e); }
  }

  boot();
})();
