(function () {
  'use strict';
  const { $, esc, fmt, icon } = BL;
  const TINT = { positive: 'tint-green', info: 'tint-blue', caution: 'tint-amber' };
  const ICONS = { trend: 'trend', clock: 'clock', target: 'target', brain: 'brain', coffee: 'coffee', book: 'book', alert: 'alert', star: 'star', flame: 'flame' };
  const LEVEL = { easy: '🌱 기초', mid: '📘 중급', hard: '🔥 고난도' };

  async function load() {
    try {
      const [c, d] = await Promise.all([BL.api('/api/coaching'), BL.api('/api/dashboard')]);
      renderHero(c, d.stats);
      renderPlan(c.plan);
      renderTips(c.tips);
      $('#rec-min').textContent = `${c.recommended_minutes}분`;
      BLW.model($('#model'), d.model, { top: 5 });
    } catch (e) { BL.handleError(e); }
    loadRecommend();
  }

  function renderHero(c, s) {
    const hero = $('#hero');
    hero.classList.toggle('caution', c.tone === 'caution');
    hero.classList.toggle('positive', c.tone === 'positive');
    BL.whenMe((me) => { $('.c-hero .kicker').textContent = `${me.display}님을 위한 우왕 코치의 오늘 한마디`; });
    $('#headline').textContent = c.headline;
    $('#message').textContent = c.message;
    $('#hero-stats').innerHTML = [
      [fmt.pct(s.avg_attention, 1), '평균 집중지수'],
      [fmt.pct(s.avg_wrong_rate, 1), '평균 오답률'],
      [c.best_hour != null ? `${c.best_hour}시대` : '—', '집중 골든타임'],
      [`${s.streak_days}일`, '연속 학습'],
    ].map(([v, l]) => `<div><b>${v}</b><span>${l}</span></div>`).join('');
  }

  function renderPlan(plan) {
    $('#plan').innerHTML = plan.map((p) => `<div class="plan-step ${p.done ? 'done' : ''}">
      <div class="plan-num">${p.done ? icon('check', 'sm') : p.step}</div>
      <div style="flex:1"><div class="pt">${esc(p.title)}</div><div class="pd">${esc(p.desc)}</div>
        ${p.action && !p.done ? `<a class="btn soft sm mt-8" href="${esc(p.action.href)}">${esc(p.action.label)} ${icon('arrow-r', 'sm')}</a>` : ''}</div>
    </div>`).join('');
  }

  function renderTips(tips) {
    $('#tips').innerHTML = tips.length ? tips.map((t) => `<div class="tip"><div class="ic-box ${TINT[t.type] || 'tint-blue'}">${icon(ICONS[t.icon] || 'info')}</div><b>${esc(t.title)}</b><p>${esc(t.desc)}</p></div>`).join('')
      : BL.emptyHTML('spark', '세션이 쌓이면 맞춤 팁을 드릴게요');
  }

  async function loadRecommend() {
    try {
      const r = await BL.api('/api/materials/recommend', { query: { limit: 4 } });
      BLW.recommend($('#rec'), $('#rec-reason'), r, { limit: 4 });
    } catch (e) { $('#rec').innerHTML = BL.emptyHTML('alert', '추천을 불러오지 못했어요'); }
  }

  BL.eeg.on((f) => {
    const live = BL.eeg.isLive(f);
    const st = live ? f.stableState || f.ruleState : 'unknown';
    const S = BL.state(st);
    $('#live-box').className = `live-coach state-${st}`;
    $('#live-e').textContent = S.emoji;
    $('#live-name').textContent = live ? `지금은 ${S.label} 상태` : f.connected ? '신호 확인 중' : '측정 대기';
    $('#live-msg').textContent = live ? f.coachingMessage : f.connected ? '헤드셋 착용 위치를 조정해주세요.' : '헤드셋을 연결하면 지금 상태에 맞는 코칭을 해드려요.';
    $('#live-att').textContent = live ? f.attention : '—';
    $('#live-level').textContent = live ? LEVEL[f.recommendation] || '—' : '—';
    $('#live-sig').innerHTML = BL.signalHTML(BL.eeg.quality(f));
  });

  document.addEventListener('bl:model-updated', () => BL.api('/api/model').then((m) => BLW.model($('#model'), m, { top: 5 })).catch(BL.handleError));
  load();
})();
