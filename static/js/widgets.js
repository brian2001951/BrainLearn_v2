/* ==========================================================================
   여러 페이지에서 공유하는 도메인 위젯
   ========================================================================== */
(function () {
  'use strict';
  const W = (window.BLW = {});
  const { esc, icon, fmt } = BL;

  /** 개인화 모델 상태 카드 본문 */
  W.model = function (el, m, opts = {}) {
    if (!el) return;
    const p = m.progress || {};
    if (!m.active) {
      const pct = Math.min(100, Math.round(((p.labeled_sessions || 0) / (p.required_sessions || 1)) * 100));
      el.innerHTML = `
        <div class="row between"><span style="font-weight:700">모델 생성까지</span><span class="num" style="font-weight:800">${p.labeled_sessions || 0} / ${p.required_sessions} 세션</span></div>
        <div class="meter mt-8"><i style="width:${pct}%;background:linear-gradient(90deg,var(--primary),var(--violet))"></i></div>
        <p class="muted mt-12" style="font-size:13px">${esc(p.message || '')}</p>
        ${ratingsRow(p.ratings)}
        ${m.training ? `<div class="callout violet mt-12"><span class="spinner"></span><span>모델을 학습하는 중이에요…</span></div>` : ''}`;
      return;
    }
    const a = m.active;
    const imp = (m.importance || []).slice(0, opts.top || 4);
    const max = imp.length ? imp[0].value : 1;
    const inUse = a.in_use !== false;   // 예전 서버(필드 없음)는 적용 중으로 간주
    const sub = ['세션 단위 교차검증', a.baseline_accuracy != null ? `기준선 ${fmt.pct(a.baseline_accuracy)}` : null,
      a.window_accuracy != null ? `윈도우 ${fmt.pct(a.window_accuracy)}` : null].filter(Boolean).join(' · ');
    el.innerHTML = `
      <div class="row" style="gap:16px;align-items:stretch">
        <div style="flex:1;padding:14px;border-radius:12px;background:${inUse ? 'var(--violet-50)' : 'var(--unknown-bg)'}">
          <div class="card-sub" style="color:${inUse ? 'var(--violet)' : 'var(--text-3)'}">검증 정확도</div>
          <div class="num" style="font-size:26px;font-weight:800;color:${inUse ? 'var(--violet)' : 'var(--text-2)'};letter-spacing:-.04em">${fmt.pct(a.cv_accuracy, 1)}</div>
          <div class="card-sub" title="기준선 = 항상 같은 답을 할 때의 정확도 · 윈도우 = 10초 구간 단위 정확도">${esc(sub)}</div>
        </div>
        <div style="flex:1.2;display:grid;gap:6px;font-size:13px;align-content:center">
          <div class="row between"><span class="muted">실시간 적용</span>${inUse ? '<span class="tag st-focus">적용 중</span>' : '<span class="tag gray">기본 분류 사용</span>'}</div>
          <div class="row between"><span class="muted">학습 세션</span><b class="num">${fmt.num(a.sessions)}개</b></div>
          <div class="row between"><span class="muted">학습 샘플</span><b class="num">${fmt.num(a.samples)}개</b></div>
          <div class="row between"><span class="muted">마지막 학습</span><b>${fmt.relative(a.trained_at)}</b></div>
        </div>
      </div>
      ${!inUse && a.reason ? `<div class="callout caution mt-12">${icon('info', 'sm')}<span>${esc(a.reason)}. 실시간 상태는 기본 분류를 쓰고, 세션이 더 쌓이면 자동으로 다시 학습해요.</span></div>` : ''}
      ${m.training ? `<div class="callout violet mt-12"><span class="spinner"></span><span>새 데이터로 다시 학습하는 중이에요…</span></div>` : ''}
      ${imp.length ? `<div class="mt-16"><div class="card-sub mb-12">상태 판단에 많이 쓰이는 뇌파 특징</div>
        ${imp.map((f) => `<div class="meter-row"><span class="lbl" style="width:96px">${esc(f.label)}</span><div class="meter thin"><i style="width:${Math.round((f.value / max) * 100)}%;background:var(--violet)"></i></div><span class="val">${Math.round(f.value * 100)}%</span></div>`).join('')}</div>` : ''}`;
  };

  function ratingsRow(r) {
    if (!r) return '';
    return `<div class="row mt-12" style="gap:8px">${['good', 'soso', 'bad'].map((k) => {
      const R = BL.rating(k);
      return `<span class="tag gray">${R.emoji} ${R.short} <b class="num" style="margin-left:2px">${r[k] || 0}</b></span>`;
    }).join('')}</div>`;
  }

  /** 세션 행 리스트 */
  W.sessionRows = function (el, items, opts = {}) {
    if (!el) return;
    if (!items || !items.length) {
      el.innerHTML = BL.emptyHTML('play', '아직 학습 세션이 없어요', '헤드셋을 쓰고 첫 세션을 시작해보세요', `<a class="btn primary sm" href="/session">학습 시작</a>`);
      return;
    }
    el.innerHTML = items.map((s) => {
      const R = BL.rating(s.self_rating);
      const title = s.material ? s.material.title : '자유 학습';
      return `<div class="list-row clickable" data-href="/report?session_id=${s.session_id}" tabindex="0">
        <div style="font-size:20px;width:26px;text-align:center" title="${R ? esc(R.label) : '자가평가 없음'}">${R ? R.emoji : '·'}</div>
        <div class="grow">
          <div class="title" title="${esc(title)}">${esc(title)}</div>
          <div class="meta">${fmt.datetime(s.started_at)} · ${fmt.duration(s.duration_seconds)} · 집중 ${fmt.pct(s.eeg.avg_attention)}</div>
        </div>
        <div style="text-align:right;display:flex;flex-direction:column;gap:2px;align-items:flex-end">${BL.scoreChip(s.score)}</div>
      </div>`;
    }).join('');
    el.querySelectorAll('[data-href]').forEach((row) => {
      const go = () => (location.href = row.dataset.href);
      row.addEventListener('click', go);
      row.addEventListener('keydown', (e) => e.key === 'Enter' && go());
    });
  };

  /** 추천 자료 리스트 */
  W.recommend = function (listEl, reasonEl, data, opts = {}) {
    if (reasonEl) reasonEl.textContent = data.reason || '추천 자료';
    if (!listEl) return;
    const items = (data.items || []).slice(0, opts.limit || 4);
    if (!items.length) { listEl.innerHTML = BL.emptyHTML('book', '추천할 자료가 없어요'); return; }
    const tagHTML = { wrong: '<span class="tag red">오답 복습</span>', review: '<span class="tag gray">복습</span>' };
    listEl.innerHTML = items.map((m) => BL.materialRow(m, {
      sub: m.reason,
      right: tagHTML[m.tag] || BL.levelTag(m.difficulty),
    })).join('');
    listEl.querySelectorAll('[data-mid]').forEach((row) => {
      const go = () => (location.href = `/session?material_id=${row.dataset.mid}`);
      row.addEventListener('click', go);
      row.addEventListener('keydown', (e) => e.key === 'Enter' && go());
    });
  };

  /**
   * 성적 입력/수정 모달 (_score_modal.html 필요)
   * BLW.editScore({ session_id, score, question_count, title, onChange(score|null) })
   */
  W.editScore = (function () {
    let ctx = null, wired = false;
    const parse = () => {
      const cv = BL.$('#sm-c').value.trim(), tv = BL.$('#sm-t').value.trim();
      if ((cv && !/^\d+$/.test(cv)) || (tv && !/^\d+$/.test(tv))) return { ok: false, msg: '정수로 입력하세요' };
      const c = parseInt(cv, 10), t = parseInt(tv, 10);
      if (isNaN(c) || isNaN(t)) return { ok: false, msg: '맞은 개수와 전체 문항을 입력하세요' };
      if (t < 1 || t > 500) return { ok: false, msg: '전체 문항은 1~500 사이로 입력하세요' };
      if (c > t) return { ok: false, msg: '맞은 개수가 전체 문항보다 많아요' };
      return { ok: true, c, t, wr: ((t - c) / t) * 100 };
    };
    const preview = () => {
      const p = parse(), h = BL.$('#sm-preview');
      const typed = BL.$('#sm-c').value && BL.$('#sm-t').value;
      h.className = 'hint' + (!p.ok && typed ? ' err' : '');
      h.innerHTML = p.ok ? `오답 <b>${p.t - p.c}</b>문항 · 오답률 <b style="color:${BL.wrongTone(p.wr)}">${fmt.pct(p.wr, 1)}</b>` : p.msg;
      BL.$('#sm-save').disabled = !p.ok;
    };
    function wire() {
      wired = true;
      ['#sm-c', '#sm-t'].forEach((s) => BL.$(s).addEventListener('input', preview));
      BL.$('#score-modal').addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.tagName === 'INPUT' && !BL.$('#sm-save').disabled) { e.preventDefault(); BL.$('#sm-save').click(); } });
      BL.$('#sm-save').addEventListener('click', async () => {
        const p = parse(); if (!p.ok || !ctx) return;
        const btn = BL.$('#sm-save'); BL.busy(btn, true);
        try {
          const r = await BL.api(`/api/session/${ctx.session_id}/score`, { method: 'PUT', body: { correct_count: p.c, total_count: p.t } });
          BL.modal.close('score-modal');
          BL.toast(`성적을 저장했어요 · 오답률 ${fmt.pct(r.score.wrong_rate, 1)}`, 'success');
          if (ctx.onChange) await Promise.resolve(ctx.onChange(r.score)).catch(BL.handleError);
        } catch (e) { BL.handleError(e); } finally { BL.busy(btn, false); }
      });
      BL.$('#sm-del').addEventListener('click', async () => {
        if (!ctx) return;
        const ok = await BL.confirm({ title: '성적 기록을 삭제할까요?', message: '이 세션의 맞은 개수·오답률만 지워지고 뇌파 기록은 남아요.', confirmText: '삭제', danger: true });
        if (!ok) return;
        try {
          await BL.api(`/api/session/${ctx.session_id}/score`, { method: 'DELETE' });
          BL.modal.close('score-modal');
          BL.toast('성적 기록을 삭제했어요', 'info');
          if (ctx.onChange) await Promise.resolve(ctx.onChange(null)).catch(BL.handleError);
        } catch (e) { BL.handleError(e); }
      });
    }
    return function open(opts) {
      if (!wired) wire();
      ctx = opts;
      const sc = opts.score;
      BL.$('#sm-c').value = sc ? sc.correct_count : '';
      BL.$('#sm-t').value = sc ? sc.total_count : opts.question_count || '';
      BL.$('#sm-sub').textContent = opts.title || '맞은 개수와 전체 문항 수를 입력하면 오답률이 다시 계산돼요.';
      BL.$('#sm-del').classList.toggle('hidden', !sc);
      preview();
      BL.modal.open('score-modal');
      setTimeout(() => (BL.$('#sm-t').value ? BL.$('#sm-c') : BL.$('#sm-t')).focus(), 60);
    };
  })();

  /** 미해결 오답 요약 */
  W.wrongSummary = function (el, data) {
    const c = data.counts || { open: 0, by_state: {} };
    if (!c.open) {
      el.innerHTML = BL.emptyHTML('check-circle', '복습할 오답이 없어요', '세션 리포트에서 틀린 문항을 오답노트에 추가할 수 있어요');
      return;
    }
    const states = ['drowsy', 'relax', 'focus', 'unknown'].filter((k) => c.by_state[k]);
    const top = (data.items || []).slice(0, 3);
    el.innerHTML = `
      <div class="row" style="gap:18px;align-items:flex-end">
        <div><div class="num" style="font-size:34px;font-weight:800;color:var(--wrong);letter-spacing:-.04em;line-height:1">${c.open}</div><div class="card-sub mt-8">미해결 문항</div></div>
        <div style="flex:1">
          <div style="display:flex;height:10px;border-radius:99px;overflow:hidden">${states.map((k) => `<i style="flex:${c.by_state[k]};background:${BL.state(k).color}" title="${BL.state(k).label} ${c.by_state[k]}"></i>`).join('')}</div>
          <div class="dot-legend mt-8">${states.map((k) => `<span><i style="background:${BL.state(k).color}"></i>${BL.state(k).label} ${c.by_state[k]}</span>`).join('')}</div>
        </div>
      </div>
      <div class="mt-16">${top.map((w) => `<div class="list-row">
        ${BL.stateTag(w.eeg_state)}
        <div class="grow"><div class="title">${esc(w.material ? w.material.title : '직접 추가')}${w.question_num ? ` · ${w.question_num}번` : ''}</div>
        <div class="meta">${esc(w.note || (w.material ? w.material.category : ''))}</div></div>
        <span class="card-sub">${fmt.relative(w.created_at)}</span></div>`).join('')}</div>`;
  };
})();
