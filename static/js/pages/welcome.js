(function () {
  'use strict';
  const { $, $$ } = BL;
  const W = { step: 1, grade: null, goal: 60, sess: 30, saved: false };

  function pick(groupSel, value, key) {
    $$(`${groupSel} button`).forEach((b) => b.classList.toggle('on', String(b.dataset.v) === String(value)));
    $$(`${groupSel} button`).forEach((b) => (b.onclick = () => {
      W[key] = key === 'grade' && W.grade === +b.dataset.v ? null : +b.dataset.v;
      pick(groupSel, W[key], key);
    }));
  }

  BL.whenMe((me) => {
    $('#w-name').value = me.display_name || '';
    $('#w-school').value = me.school || '';
    W.grade = me.grade; W.goal = me.daily_goal_minutes || 60; W.sess = me.session_minutes || 30;
    pick('#w-grade', W.grade, 'grade');
    pick('#w-goal', W.goal, 'goal');
    pick('#w-sess', W.sess, 'sess');
    setTimeout(() => $('#w-name').focus(), 50);
  });

  function show(n) {
    W.step = n;
    $$('[data-step]').forEach((s) => s.classList.toggle('hidden', +s.dataset.step !== n));
    $$('#steps .wl-step').forEach((s, i) => { s.classList.toggle('on', i + 1 === n); s.classList.toggle('done', i + 1 < n); });
    window.scrollTo({ top: 0, behavior: 'smooth' });
    if (n === 4) finish();
  }

  async function saveProfile() {
    const name = $('#w-name').value.trim();
    const r = await BL.api('/api/me', { method: 'PATCH', body: { display_name: name, school: $('#w-school').value.trim(), grade: W.grade } });
    BL.$$('[data-me=initial]').forEach((el) => (el.textContent = (r.user.display_name || r.user.username).slice(0, 1)));
    BL.$$('[data-me=display]').forEach((el) => (el.textContent = r.user.display_name || r.user.username));
  }

  async function finish() {
    if (W.saved) return;
    try {
      const r = await BL.api('/api/me', { method: 'PATCH', body: { daily_goal_minutes: W.goal, session_minutes: W.sess, onboarded: true } });
      W.saved = true;
      const n = r.user.display_name || r.user.username;
      $('#done-title').textContent = `${n}님, 준비 완료! 🎉`;
      $('#skip').textContent = '대시보드';
    } catch (e) { BL.handleError(e); }
  }

  $$('[data-next]').forEach((b) => b.addEventListener('click', async () => {
    if (W.step === 1) {
      if (!$('#w-name').value.trim()) { BL.toast('이름(닉네임)을 입력해주세요', 'warn'); $('#w-name').focus(); return; }
      BL.busy(b, true);
      try { await saveProfile(); } catch (e) { BL.busy(b, false); return BL.handleError(e); }
      BL.busy(b, false);
    }
    show(W.step + 1);
  }));
  $$('[data-prev]').forEach((b) => b.addEventListener('click', () => show(W.step - 1)));
  $('#w-name').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('[data-step="1"] [data-next]').click(); });

  // 건너뛰기 → 시작 가이드 완료로 표시
  $('#skip').addEventListener('click', async (e) => {
    if (W.saved) return;
    e.preventDefault();
    try { await BL.api('/api/me', { method: 'PATCH', body: { onboarded: true } }); } catch (err) { /* ignore */ }
    location.href = '/dashboard';
  });

  // 장비 상태
  BL.eeg.on((f) => {
    const q = BL.eeg.quality(f), ok = BL.eeg.isLive(f);
    $('#dev-box').classList.toggle('ok', ok);
    $('#dev-sig').innerHTML = BL.signalHTML(q);
    $('#dev-title').textContent = ok ? '연결됐어요! 신호가 잘 잡혀요 ✅' : f.connected ? '헤드셋을 찾았어요 — 착용 위치를 조정해주세요' : '신호를 기다리는 중…';
    $('#dev-desc').textContent = ok ? `현재 집중지수 ${f.attention} · 안정지수 ${f.meditation}` : f.connected ? '센서가 이마 피부에 닿도록 머리카락을 정리해보세요.' : '아래 순서대로 연결해주세요.';
    const next = $('#dev-next');
    next.innerHTML = ok ? '다음 <svg class="ic"><use href="#i-arrow-r"/></svg>' : '나중에 연결할게요 <svg class="ic"><use href="#i-arrow-r"/></svg>';
  });

  show(1);
})();
