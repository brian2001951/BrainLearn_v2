(function () {
  'use strict';
  const { $, $$, fmt, esc, icon } = BL;

  const now = new Date();
  $('#today-label').textContent = `${fmt.date(now)} · 오늘의 학습 현황입니다.`;
  BL.whenMe((me) => {
    const h = now.getHours();
    const hi = h < 6 ? '늦은 밤이에요' : h < 12 ? '좋은 아침이에요' : h < 18 ? '좋은 오후예요' : '좋은 저녁이에요';
    $('#greet').textContent = `${hi}, ${me.display}님 👋`;
  });

  const unit = (v, u) => `${v}<small>${u}</small>`;

  async function load() {
    try {
      const [d, wrong, active] = await Promise.all([
        BL.api('/api/dashboard'),
        BL.api('/api/wrongnote', { query: { status: 'open' } }),
        BL.api('/api/session/active'),
      ]);
      renderKpis(d.stats);
      BL.whenMe(() => renderChecklist(d, wrong));
      renderTimeline(d.today);
      BLW.sessionRows($('#recent-list'), d.recent);
      renderWeek(d.weekly);
      BLW.model($('#model-body'), d.model, { top: 3 });
      BLW.wrongSummary($('#wrong-body'), wrong);
      if (active.active) {
        $('#active-banner').classList.remove('hidden');
        $('#active-text').textContent = `${fmt.clock(active.elapsed_seconds)} 째 기록 중이에요. 세션으로 돌아가 이어서 학습하거나 종료하세요.`;
      }
    } catch (e) { BL.handleError(e); }
    loadRecommend();
  }

  function renderKpis(s) {
    $('#k-att').innerHTML = s.avg_attention == null ? '—' : unit(fmt.num(s.avg_attention, 1), '%');
    $('#k-att').style.color = BL.attTone(s.avg_attention);
    $('#k-att-f').textContent = s.total_sessions ? `${s.total_sessions}개 세션 평균` : '첫 세션을 마치면 표시돼요';

    $('#k-wrong').innerHTML = s.avg_wrong_rate == null ? '—' : unit(fmt.num(s.avg_wrong_rate, 1), '%');
    $('#k-wrong').style.color = BL.wrongTone(s.avg_wrong_rate);
    $('#k-wrong-f').textContent = s.scored_sessions ? `채점 ${s.scored_sessions}회 · 미해결 오답 ${s.wrongnote_open}개` : '세션 종료 시 맞은 개수를 입력하세요';

    const goal = s.daily_goal_minutes || 60, today = Math.round(s.today_minutes || 0);
    const pct = Math.min(100, Math.round((today / goal) * 100));
    $('#k-time').innerHTML = `${today}<small>분</small> <span style="font-size:15px;color:var(--text-4);font-weight:600">/ ${goal}분</span>`;
    $('#k-goal-bar').style.width = pct + '%';
    $('#k-goal-bar').style.background = pct >= 100 ? 'var(--focus)' : 'var(--primary)';
    $('#k-time-f').innerHTML = pct >= 100 ? '🎉 오늘 목표 달성!' : today ? `목표까지 ${fmt.minutes(goal - today)} 남았어요` : `누적 ${fmt.minutes(s.total_minutes)} · 오늘은 아직 학습 전이에요`;

    $('#k-streak').innerHTML = unit(s.streak_days, '일');
    $('#k-streak-f').textContent = s.streak_days >= 3 ? '좋은 흐름이에요, 계속 이어가세요!' : s.streak_days ? '연속 학습 중' : '오늘 학습을 시작해보세요';
  }

  /* 새 사용자 시작 체크리스트 — 모두 끝나거나 숨기면 사라짐 */
  const CL_KEY = 'bl:checklist-hidden';
  function renderChecklist(d, wrong) {
    let hidden = false;
    try { hidden = localStorage.getItem(CL_KEY) === '1'; } catch (e) { /* ignore */ }
    const s = d.stats, m = d.model, me = BL.me || {};
    const eegSeen = (d.recent || []).some((x) => x.eeg.valid_samples > 0) || BL.eeg.isLive(BL.eeg.last);
    const items = [
      { done: !!me.onboarded, title: '시작 가이드 완료', desc: '이름·목표·장비 연결을 설정해요', href: '/welcome', cta: '가이드 열기' },
      { done: eegSeen, title: '헤드셋 연결 확인', desc: '신호 막대가 초록색이면 준비 끝', href: '/settings#device', cta: '장비 확인' },
      { done: s.total_sessions > 0, title: '첫 학습 세션 완료', desc: '자료를 열고 세션을 시작·종료해요', href: '/session', cta: '학습 시작' },
      { done: s.scored_sessions > 0, title: '성적 입력해보기', desc: '세션 종료 때 맞은 개수를 입력해요', href: s.total_sessions ? '/history?scored=0' : '/session', cta: s.total_sessions ? '기록에서 입력' : '학습 시작' },
      { done: (wrong.counts.open + wrong.counts.resolved) > 0, title: '오답노트 써보기', desc: '리포트에서 틀린 문항을 추가해요', href: '/history', cta: '리포트 열기' },
      { done: !!m.active, title: `개인화 모델 만들기 (${m.progress.labeled_sessions}/${m.progress.required_sessions})`, desc: '자가평가 세션이 쌓이면 자동 생성돼요', href: '/session', cta: '학습 계속' },
    ];
    const done = items.filter((x) => x.done).length;
    const box = $('#checklist');
    if (hidden || done === items.length) { box.classList.add('hidden'); return; }
    box.classList.remove('hidden');
    $('#cl-sub').textContent = `${items.length}개 중 ${done}개 완료 — 하나씩 해보면서 익숙해져요`;
    $('#cl-bar').style.width = `${(done / items.length) * 100}%`;
    $('#cl-items').innerHTML = items.map((x) => `<div class="row" style="gap:12px;padding:12px;border-radius:12px;border:1px solid var(--line);${x.done ? 'background:var(--surface-2)' : ''}">
      <span class="kpi-icon ${x.done ? 'tint-green' : 'tint-blue'}" style="flex-shrink:0">${icon(x.done ? 'check' : 'chev-r', 'sm')}</span>
      <div style="flex:1;min-width:0"><div style="font-weight:700;font-size:13px;${x.done ? 'color:var(--text-4);text-decoration:line-through' : ''}">${esc(x.title)}</div><div class="card-sub">${esc(x.desc)}</div></div>
      ${x.done ? '' : `<a class="btn soft sm" href="${x.href}">${esc(x.cta)}</a>`}</div>`).join('');
  }
  $('#cl-hide').addEventListener('click', () => {
    try { localStorage.setItem(CL_KEY, '1'); } catch (e) { /* ignore */ }
    $('#checklist').classList.add('hidden');
    BL.toast('체크리스트를 숨겼어요. 도움말에서 언제든 사용법을 볼 수 있어요.', 'info');
  });

  function renderTimeline(today) {
    const el = $('#tl-chart');
    if (!today || !today.samples || !today.samples.length) {
      el.innerHTML = BL.emptyHTML('activity', '오늘 학습 기록이 없어요', '세션을 진행하면 집중도 흐름이 여기에 그려져요', `<a class="btn primary sm" href="/session">학습 시작</a>`);
      return;
    }
    const s = today.samples;
    $('#tl-link').href = `/report?session_id=${today.session_id}`;
    $('#tl-link').classList.remove('hidden');
    $('#tl-sub').textContent = `세션 #${today.session_id} · ${fmt.clock(s[s.length - 1].t)} 분량`;
    BLChart.line(el, {
      height: 220,
      labels: s.map((x) => x.t),
      xFormat: (t) => fmt.clock(t),
      series: [{ name: '집중지수', values: s.map((x) => x.attention), color: '#2563EB', area: true }],
      yMax: 100,
      bands: BL.stateBands(s.map((x) => x.state)),
      tooltip: (i) => `<b>${Math.floor(s[i].t / 60)}분 ${s[i].t % 60}초</b><br>집중지수 ${s[i].attention}<br>${BL.state(s[i].state).emoji} ${BL.state(s[i].state).label}`,
    });
  }

  function renderWeek(rows) {
    BLChart.bars($('#week-chart'), {
      height: 150,
      labels: rows.map((r) => r.weekday),
      values: rows.map((r) => r.avg_attention),
      colors: (v, i) => (i === rows.length - 1 ? '#2563EB' : '#BFDBFE'),
      yMax: 100, hideAxis: true, padLeft: 4,
      tooltip: (i) => `<b>${fmt.date(rows[i].date)}</b><br>집중 ${fmt.pct(rows[i].avg_attention, 1)} · ${fmt.minutes(rows[i].minutes)}${rows[i].wrong_rate != null ? `<br>오답률 ${fmt.pct(rows[i].wrong_rate, 1)}` : ''}`,
      yFormat: (v) => Math.round(v),
    });
    const studied = rows.filter((r) => r.sessions);
    const mins = rows.reduce((a, r) => a + (r.minutes || 0), 0);
    const att = studied.length ? studied.reduce((a, r) => a + (r.avg_attention || 0), 0) / studied.length : null;
    const wr = rows.filter((r) => r.wrong_rate != null);
    $('#w-min').textContent = fmt.minutes(mins);
    $('#w-att').textContent = fmt.pct(att);
    $('#w-wrong').textContent = wr.length ? fmt.pct(wr.reduce((a, r) => a + r.wrong_rate, 0) / wr.length) : '—';
    $('#w-wrong').style.color = wr.length ? BL.wrongTone(wr.reduce((a, r) => a + r.wrong_rate, 0) / wr.length) : '';
  }

  let lastRecState = null;
  async function loadRecommend() {
    try {
      const d = await BL.api('/api/materials/recommend', { query: { limit: 4 } });
      BLW.recommend($('#rec-list'), $('#rec-reason'), d, { limit: 4 });
    } catch (e) { $('#rec-list').innerHTML = BL.emptyHTML('alert', '추천 자료를 불러오지 못했어요'); }
  }

  // 실시간 EEG
  const spark = [];
  BL.eeg.on((f) => {
    const live = BL.eeg.isLive(f);
    const st = live ? f.stableState || f.ruleState || 'unknown' : 'unknown';
    const S = BL.state(st);
    $('#live-state').className = `state-card state-${st}`;
    $('#live-emoji').textContent = S.emoji;
    $('#live-name').textContent = live ? S.label : f.connected ? '신호 확인 중' : '장비 대기';
    $('#live-desc').textContent = live ? S.desc : f.connected ? '헤드셋 착용 위치를 조정해주세요' : 'ThinkGear Connector를 실행하고 헤드셋을 켜세요';
    $('#live-att').style.width = (f.attention || 0) + '%';
    $('#live-att-v').textContent = f.attention || 0;
    $('#live-med').style.width = (f.meditation || 0) + '%';
    $('#live-med-v').textContent = f.meditation || 0;
    $('#live-sig').innerHTML = BL.signalHTML(BL.eeg.quality(f));
    if (live) {
      spark.push(f.attention);
      if (spark.length > 60) spark.shift();
      BLChart.sparkline($('#live-spark'), spark.slice(), { max: 100, color: S.color });
    }
    if (live && st !== lastRecState && st !== 'unknown' && f.sessionId) { lastRecState = st; loadRecommend(); }
  });

  load();
})();
