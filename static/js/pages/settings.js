(function () {
  'use strict';
  const { $, $$, fmt } = BL;

  BL.whenMe((me) => {
    $('#joined').textContent = me.created_at ? fmt.date(me.created_at) : '—';
    $('#pf-name').value = me.display_name || '';
    $('#pf-school').value = me.school || '';
    $('#pf-grade').value = me.grade || '';
    $('#pf-goal').value = me.daily_goal_minutes;
    $('#pf-sess').value = me.session_minutes;
  });

  /* ------------------------------------------------------------ 프로필 */
  $('#pf-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = $('#pf-save');
    BL.busy(btn, true);
    try {
      const r = await BL.api('/api/me', { method: 'PATCH', body: {
        display_name: $('#pf-name').value.trim(), school: $('#pf-school').value.trim(),
        grade: $('#pf-grade').value ? +$('#pf-grade').value : null,
        daily_goal_minutes: +$('#pf-goal').value, session_minutes: +$('#pf-sess').value,
      } });
      BL.me = { ...r.user, display: r.user.display_name || r.user.username };
      BL.$$('[data-me=display]').forEach((el) => (el.textContent = BL.me.display));
      BL.$$('[data-me=initial]').forEach((el) => (el.textContent = BL.me.display.slice(0, 1)));
      BL.toast('프로필을 저장했어요', 'success');
    } catch (err) { BL.handleError(err); } finally { BL.busy(btn, false); }
  });

  /* ------------------------------------------------------------ 탈퇴 */
  $('#del-open').addEventListener('click', () => { $('#del-pw').value = ''; BL.modal.open('del-modal'); });
  $('#del-go').addEventListener('click', async () => {
    const btn = $('#del-go');
    if (!$('#del-pw').value) return BL.toast('비밀번호를 입력하세요', 'warn');
    BL.busy(btn, true);
    try {
      await BL.api('/api/me', { method: 'DELETE', body: { password: $('#del-pw').value } });
      location.href = '/?bye=1';
    } catch (err) { BL.busy(btn, false); BL.handleError(err); }
  });

  /* ------------------------------------------------------------ 비밀번호 */
  const pwHint = $('#pw-hint');
  $('#pw-new2').addEventListener('input', () => {
    const a = $('#pw-new').value, b = $('#pw-new2').value;
    pwHint.className = 'hint' + (b ? (a === b ? ' ok' : ' err') : '');
    pwHint.textContent = b ? (a === b ? '비밀번호가 일치해요' : '비밀번호가 일치하지 않아요') : '';
  });
  $('#pw-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const cur = $('#pw-cur').value, nw = $('#pw-new').value, nw2 = $('#pw-new2').value;
    if (!cur) return BL.toast('현재 비밀번호를 입력하세요', 'warn');
    if (nw.length < 8) return BL.toast('새 비밀번호는 8자 이상이어야 해요', 'warn');
    if (nw !== nw2) return BL.toast('새 비밀번호 확인이 일치하지 않아요', 'warn');
    const btn = $('#pw-save');
    BL.busy(btn, true);
    try {
      await BL.api('/api/me/password', { method: 'POST', body: { current_password: cur, new_password: nw } });
      e.target.reset(); pwHint.textContent = '';
      BL.toast('비밀번호를 변경했어요', 'success');
    } catch (err) { BL.handleError(err); } finally { BL.busy(btn, false); }
  });

  /* ------------------------------------------------------------ 장비 */
  $('#d-bands').innerHTML = BL.bandBarsHTML('db');
  BL.eeg.on((f) => {
    const q = BL.eeg.quality(f);
    const big = BL.signalHTML(q).replace(/height:(\d+(\.\d+)?)px/g, (m, h) => `height:${Math.round(h * 1.8)}px`).replace('height:14px', 'height:26px');
    $('#sig-icon').innerHTML = big;
    const t = !f.connected ? ['장비가 연결되지 않았어요', 'ThinkGear Connector가 실행 중인지, 헤드셋 전원이 켜져 있는지 확인하세요.']
      : q >= 4 ? ['신호 아주 좋음', '바로 학습을 시작해도 돼요.']
      : q === 3 ? ['신호 양호', '측정에 문제없어요.']
      : q === 2 ? ['신호 약함', '센서가 이마 피부에 잘 닿도록 머리카락을 정리해보세요.']
      : q === 1 ? ['신호 불량', '헤드셋 위치와 귀 클립을 다시 확인하세요. 이 구간은 분석에서 제외돼요.']
      : ['헤드셋 미착용', '헤드셋을 착용해주세요.'];
    $('#sig-title').textContent = t[0];
    $('#sig-desc').textContent = t[1];
    $('#sig-poor').textContent = f.connected ? f.poorSignalLevel : '—';
    $('#d-att').style.width = (f.attention || 0) + '%'; $('#d-att-v').textContent = f.attention || 0;
    $('#d-med').style.width = (f.meditation || 0) + '%'; $('#d-med-v').textContent = f.meditation || 0;
    BL.updateBandBars('db', f.eegPower);
  });

  /* ------------------------------------------------------------ 시스템/시뮬레이터 */
  async function loadSystem() {
    try {
      const s = await BL.api('/api/system');
      const src = { simulator: '시뮬레이터', tgc: 'TGC', none: '서버 헤드셋 없음 · 브리지' }[s.eeg.source] || s.eeg.source;
      $('#sys-mode').textContent = `${s.mode === 'mock' ? '목 서버' : '운영 서버'} · v${s.version} · ${src}`;
      if (s.simulator && s.simulator.available) {
        $('#dev').classList.remove('hidden');
        $('#dev-link').classList.remove('hidden');
        markSim(s.simulator.mode);
        // 실제 백엔드(DB)에서는 전체 초기화가 없다 — 다른 사람 기록까지 지울 수 있어서. 목 서버에서만 보여준다
        $('#dev-reset-row').classList.toggle('hidden', s.mode !== 'mock');
      }
    } catch (e) { /* ignore */ }
  }
  const markSim = (m) => $$('#sim-mode button').forEach((b) => b.classList.toggle('on', b.dataset.m === m));
  $$('#sim-mode button').forEach((b) => b.addEventListener('click', async () => {
    try {
      const r = await BL.api('/api/dev/eeg', { method: 'POST', body: { mode: b.dataset.m } });
      markSim(r.mode);
      BL.toast(`시뮬레이터: ${b.textContent.trim()}`, 'info', 1800);
    } catch (e) { BL.handleError(e); }
  }));

  $('#dev-seed').addEventListener('click', async () => {
    const btn = $('#dev-seed');
    BL.busy(btn, true, '생성 중');
    try {
      const r = await BL.api('/api/dev/seed', { method: 'POST' });
      BL.toast(`데모 기록 ${r.sessions}개 세션을 넣었어요`, 'success');
      setTimeout(() => (location.href = '/dashboard'), 800);
    } catch (e) { BL.busy(btn, false); BL.handleError(e); }
  });
  $('#dev-reset').addEventListener('click', async () => {
    const ok = await BL.confirm({ title: '목 서버를 전체 초기화할까요?', message: '모든 계정과 학습 기록이 삭제되고 로그아웃돼요.', confirmText: '전체 초기화', danger: true });
    if (!ok) return;
    try { await BL.api('/api/dev/reset', { method: 'POST' }); location.href = '/'; } catch (e) { BL.handleError(e); }
  });

  /* ------------------------------------------------------------ EEG 브리지 토큰 */
  function renderBridge(st) {
    const tag = $('#br-state');
    tag.className = 'tag ' + (st.connected ? 'st-focus' : st.issued ? 'gray' : 'gray');
    tag.textContent = st.connected ? '브리지 연결됨' : st.issued ? '토큰 발급됨 · 연결 대기' : '미사용';
    $('#br-meta').textContent = !st.issued ? '아직 발급하지 않았어요. 서버가 내 PC에서 직접 돌고 있다면 필요 없어요.'
      : `발급 ${fmt.datetime(st.created_at)}${st.last_seen ? ` · 마지막 수신 ${fmt.relative(st.last_seen)}` : ' · 아직 수신 없음'}`;
    $('#br-issue').textContent = st.issued ? '다시 발급' : '토큰 발급';
    $('#br-revoke').classList.toggle('hidden', !st.issued);
  }
  async function loadBridge() {
    try { renderBridge(await BL.api('/api/device/token')); } catch (e) { $('#br-state').textContent = '—'; }
  }
  $('#br-issue').addEventListener('click', async () => {
    const btn = $('#br-issue');
    if (btn.textContent.includes('다시')) {
      const ok = await BL.confirm({ title: '토큰을 다시 발급할까요?', message: '이전 토큰은 바로 무효가 돼요. 실행 중인 브리지는 새 토큰으로 다시 실행해야 해요.', confirmText: '다시 발급' });
      if (!ok) return;
    }
    BL.busy(btn, true);
    let r = null;
    try {
      r = await BL.api('/api/device/token', { method: 'POST' });
    } catch (e) { BL.handleError(e); } finally { BL.busy(btn, false); }   // busy 해제가 라벨을 되돌리므로 그 뒤에 렌더
    if (!r) return;
    $('#br-token').textContent = r.token;
    $('#br-cmd').textContent = `python eeg/bridge_client.py --server ${location.origin} --token ${r.token}`;
    $('#br-token-box').classList.remove('hidden');
    renderBridge(r);
    BL.toast('토큰을 발급했어요. 이 화면을 벗어나면 다시 볼 수 없어요', 'success', 5000);
  });
  $('#br-copy').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText($('#br-cmd').textContent); BL.toast('실행 명령을 복사했어요', 'success', 1800); }
    catch (e) { BL.toast('복사가 안 되면 직접 드래그해서 복사하세요', 'warn'); }
  });
  $('#br-revoke').addEventListener('click', async () => {
    const ok = await BL.confirm({ title: '토큰을 무효화할까요?', message: '연결된 브리지가 있으면 바로 끊겨요.', confirmText: '무효화', danger: true });
    if (!ok) return;
    try { await BL.api('/api/device/token', { method: 'DELETE' }); $('#br-token-box').classList.add('hidden'); loadBridge(); BL.toast('토큰을 무효화했어요', 'info'); }
    catch (e) { BL.handleError(e); }
  });
  BL.eeg.on(() => { if (document.visibilityState === 'visible' && !loadBridge.t) { loadBridge.t = setTimeout(() => { loadBridge.t = null; }, 15000); loadBridge(); } });

  /* ------------------------------------------------------------ 모델 */
  async function loadModel() {
    try {
      const m = await BL.api('/api/model');
      BLW.model($('#model-body'), m, { top: 8 });
      $('#retrain').disabled = !m.progress.ready || m.training;
      $('#retrain').title = m.progress.ready ? '' : m.progress.message;
    } catch (e) { BL.handleError(e); }
  }
  $('#retrain').addEventListener('click', async () => {
    const btn = $('#retrain');
    BL.busy(btn, true, '요청 중');
    try {
      await BL.api('/api/model/retrain', { method: 'POST' });
      BL.toast('모델 학습을 시작했어요. 완료되면 알려드릴게요.', 'info');
    } catch (e) { BL.handleError(e); }
    BL.busy(btn, false);
    loadModel();
  });
  document.addEventListener('bl:model-updated', loadModel);

  loadSystem();
  loadModel();
  loadBridge();
})();
