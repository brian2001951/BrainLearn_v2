/* ==========================================================================
   BLChart — 의존성 없는 경량 SVG 차트
   line / bars / donut / scatter / sparkline / strip
   모든 차트는 컨테이너 크기에 맞춰 다시 그려진다 (ResizeObserver)
   ========================================================================== */
(function () {
  'use strict';

  const NS = 'http://www.w3.org/2000/svg';
  const esc = (v) => (window.BL ? BL.esc(v) : String(v));

  /* ---------------------------------------------------------- tooltip */
  let tipEl = null;
  function tip(html, x, y) {
    if (!tipEl) {
      tipEl = document.createElement('div');
      tipEl.className = 'chart-tip';
      document.body.appendChild(tipEl);
    }
    if (html == null) { tipEl.classList.remove('show'); return; }
    tipEl.innerHTML = html;
    tipEl.classList.add('show');
    const r = tipEl.getBoundingClientRect();
    let left = x + 14, top = y - r.height - 10;
    if (left + r.width > window.innerWidth - 8) left = x - r.width - 14;
    if (top < 8) top = y + 16;
    tipEl.style.left = left + 'px';
    tipEl.style.top = top + 'px';
  }
  const hideTip = () => tip(null);
  window.addEventListener('scroll', hideTip, { passive: true });

  /* ---------------------------------------------------------- helpers */
  function svg(w, h) {
    const s = document.createElementNS(NS, 'svg');
    s.setAttribute('viewBox', `0 0 ${w} ${h}`);
    s.setAttribute('width', w);
    s.setAttribute('height', h);
    s.setAttribute('role', 'img');
    return s;
  }
  function node(tag, attrs = {}, parent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function niceMax(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    const n = v / p;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
  }
  function mount(el, cfg, draw) {
    if (typeof el === 'string') el = document.querySelector(el);
    if (!el) return;
    el.classList.add('chart');
    el.__blcfg = cfg;
    el.__bldraw = draw;
    const render = () => {
      const w = Math.max(120, Math.floor(el.clientWidth));
      el.innerHTML = '';
      draw(el, el.__blcfg, w);
    };
    render();
    if (!el.__blro && 'ResizeObserver' in window) {
      let last = el.clientWidth;
      el.__blro = new ResizeObserver(() => {
        if (Math.abs(el.clientWidth - last) < 2) return;
        last = el.clientWidth;
        render();
      });
      el.__blro.observe(el);
    }
    return { update(next) { el.__blcfg = Object.assign({}, el.__blcfg, next); render(); } };
  }
  function emptyState(el, h, text) {
    el.innerHTML = `<div class="empty" style="height:${h}px;display:flex;align-items:center;justify-content:center;padding:0">${esc(text)}</div>`;
  }

  /* ---------------------------------------------------------- LINE */
  /**
   * cfg: { labels, series:[{name, values, color, area, dash, width}], height=220,
   *        yMin=0, yMax(auto), yTicks=4, yFormat, xFormat, tooltip(i)->html,
   *        bands:[{from, to, color}] (x index 범위 배경), empty }
   */
  function line(el, cfg) {
    return mount(el, cfg, (root, c, W) => {
      const H = c.height || 220;
      const labels = c.labels || [];
      const series = (c.series || []).filter((s) => s && s.values);
      const hasData = series.some((s) => s.values.some((v) => v != null));
      if (!labels.length || !hasData) return emptyState(root, H, c.empty || '데이터가 없습니다');

      const padL = c.padLeft ?? 36, padR = 12, padT = 12, padB = 26;
      const iw = W - padL - padR, ih = H - padT - padB;
      const all = series.flatMap((s) => s.values.filter((v) => v != null));
      const yMin = c.yMin ?? 0;
      const yMax = c.yMax ?? niceMax(Math.max(...all, 1));
      const n = labels.length;
      const x = (i) => padL + (n === 1 ? iw / 2 : (i / (n - 1)) * iw);
      const y = (v) => padT + ih - ((v - yMin) / (yMax - yMin || 1)) * ih;
      const yf = c.yFormat || ((v) => v);

      const s = svg(W, H);

      // bands
      (c.bands || []).forEach((b) => {
        const x0 = x(Math.max(0, b.from - 0.5)), x1 = x(Math.min(n - 1, b.to + 0.5));
        node('rect', { x: Math.max(padL, x0), y: padT, width: Math.max(1, Math.min(padL + iw, x1) - Math.max(padL, x0)), height: ih, fill: b.color, opacity: b.opacity ?? 0.13 }, s);
      });

      // grid + y axis
      const ticks = c.yTicks ?? 4;
      const g = node('g', { class: 'grid' }, s);
      const ax = node('g', { class: 'axis' }, s);
      for (let i = 0; i <= ticks; i++) {
        const v = yMin + ((yMax - yMin) * i) / ticks;
        const yy = y(v);
        node('line', { x1: padL, x2: padL + iw, y1: yy, y2: yy, 'stroke-dasharray': i === 0 ? null : '3 4' }, g).setAttribute('class', i === 0 ? 'baseline' : '');
        const t = node('text', { x: padL - 8, y: yy + 4, 'text-anchor': 'end' }, ax);
        t.textContent = yf(Math.round(v * 10) / 10);
      }
      // x labels
      const maxLabels = Math.max(2, Math.floor(iw / (c.xLabelWidth || 56)));
      const every = c.xEvery || Math.max(1, Math.ceil(n / maxLabels));
      labels.forEach((lb, i) => {
        if (i % every !== 0 && i !== n - 1) return;
        if (i !== n - 1 && n - 1 - i < every * 0.95) return;
        const t = node('text', { x: x(i), y: H - 6, 'text-anchor': n === 1 ? 'middle' : i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle' }, ax);
        t.textContent = c.xFormat ? c.xFormat(lb, i) : lb;
      });

      // series
      series.forEach((sr, si) => {
        const color = sr.color || '#2563EB';
        const segs = [];
        let cur = [];
        sr.values.forEach((v, i) => {
          if (v == null) { if (cur.length) segs.push(cur); cur = []; }
          else cur.push([x(i), y(v)]);
        });
        if (cur.length) segs.push(cur);
        if (sr.area) {
          const gid = `g${Math.random().toString(36).slice(2, 8)}`;
          const defs = node('defs', {}, s);
          const lg = node('linearGradient', { id: gid, x1: 0, x2: 0, y1: 0, y2: 1 }, defs);
          node('stop', { offset: '0%', 'stop-color': color, 'stop-opacity': 0.22 }, lg);
          node('stop', { offset: '100%', 'stop-color': color, 'stop-opacity': 0 }, lg);
          segs.forEach((pts) => {
            if (pts.length < 2) return;
            const d = `M${pts[0][0]},${padT + ih} ` + pts.map((p) => `L${p[0]},${p[1]}`).join(' ') + ` L${pts[pts.length - 1][0]},${padT + ih} Z`;
            node('path', { d, fill: `url(#${gid})` }, s);
          });
        }
        segs.forEach((pts) => {
          if (pts.length === 1) { node('circle', { cx: pts[0][0], cy: pts[0][1], r: 3.5, fill: color }, s); return; }
          node('path', {
            d: 'M' + pts.map((p) => p.join(',')).join(' L'),
            fill: 'none', stroke: color, 'stroke-width': sr.width || 2.25,
            'stroke-linejoin': 'round', 'stroke-linecap': 'round',
            'stroke-dasharray': sr.dash ? '5 5' : null,
          }, s);
        });
        if (sr.markers || (c.markers && n <= 40)) {
          sr.values.forEach((v, i) => { if (v != null) node('circle', { cx: x(i), cy: y(v), r: 3.2, fill: '#fff', stroke: color, 'stroke-width': 2 }, s); });
        }
      });

      // hover
      const guide = node('line', { y1: padT, y2: padT + ih, stroke: '#94A3B8', 'stroke-dasharray': '3 3', opacity: 0 }, s);
      const dots = series.map((sr) => node('circle', { r: 4.5, fill: sr.color || '#2563EB', stroke: '#fff', 'stroke-width': 2, opacity: 0 }, s));
      const hit = node('rect', { x: padL, y: padT, width: iw, height: ih, fill: 'transparent', style: 'cursor:crosshair' }, s);
      const move = (ev) => {
        const rect = s.getBoundingClientRect();
        const px = ((ev.clientX - rect.left) / rect.width) * W;
        const i = Math.round(((px - padL) / (iw || 1)) * (n - 1));
        const idx = Math.max(0, Math.min(n - 1, isNaN(i) ? 0 : i));
        guide.setAttribute('x1', x(idx)); guide.setAttribute('x2', x(idx)); guide.setAttribute('opacity', 1);
        series.forEach((sr, si) => {
          const v = sr.values[idx];
          if (v == null) dots[si].setAttribute('opacity', 0);
          else { dots[si].setAttribute('cx', x(idx)); dots[si].setAttribute('cy', y(v)); dots[si].setAttribute('opacity', 1); }
        });
        const html = c.tooltip ? c.tooltip(idx) :
          `<b>${esc(c.xFormat ? c.xFormat(labels[idx], idx) : labels[idx])}</b><br>` +
          series.map((sr) => `<span class="sw" style="background:${sr.color}"></span>${esc(sr.name || '')} ${sr.values[idx] == null ? '—' : esc(yf(sr.values[idx]))}`).join('<br>');
        if (html) tip(html, ev.clientX, ev.clientY);
      };
      hit.addEventListener('mousemove', move);
      hit.addEventListener('mouseleave', () => { guide.setAttribute('opacity', 0); dots.forEach((d) => d.setAttribute('opacity', 0)); hideTip(); });
      root.appendChild(s);
    });
  }

  /* ---------------------------------------------------------- BARS */
  /**
   * cfg: { labels, values, colors (array|fn(v,i)), height=200, yMax, yFormat,
   *        showValues=true, tooltip(i), horizontal=false, barMax=36, empty, onClick(i) }
   */
  function bars(el, cfg) {
    return mount(el, cfg, (root, c, W) => {
      const labels = c.labels || [], values = c.values || [];
      const horizontal = !!c.horizontal;
      const H = c.height || (horizontal ? Math.max(60, labels.length * 34 + 8) : 200);
      if (!values.length || values.every((v) => v == null)) return emptyState(root, H, c.empty || '데이터가 없습니다');
      const yf = c.yFormat || ((v) => v);
      const colorOf = (v, i) => (typeof c.colors === 'function' ? c.colors(v, i) : Array.isArray(c.colors) ? c.colors[i] : c.colors || '#2563EB');
      const max = c.yMax ?? niceMax(Math.max(...values.filter((v) => v != null), 1));
      const s = svg(W, H);
      const ax = node('g', { class: 'axis' }, s);

      if (horizontal) {
        const padL = c.padLeft ?? 72, padR = 46, rowH = (H - 8) / labels.length, bh = Math.min(18, rowH * 0.56);
        labels.forEach((lb, i) => {
          const v = values[i];
          const cy = 4 + rowH * i + rowH / 2;
          const t = node('text', { x: padL - 10, y: cy + 4, 'text-anchor': 'end' }, ax); t.textContent = lb;
          node('rect', { x: padL, y: cy - bh / 2, width: W - padL - padR, height: bh, rx: bh / 2, fill: '#EEF1F5' }, s);
          if (v != null) {
            const w = Math.max(v > 0 ? 4 : 0, ((W - padL - padR) * v) / max);
            const r = node('rect', { x: padL, y: cy - bh / 2, width: w, height: bh, rx: bh / 2, fill: colorOf(v, i) }, s);
            r.addEventListener('mousemove', (ev) => tip(c.tooltip ? c.tooltip(i) : `<b>${esc(lb)}</b> ${esc(yf(v))}`, ev.clientX, ev.clientY));
            r.addEventListener('mouseleave', hideTip);
          }
          const vt = node('text', { x: W - padR + 8, y: cy + 4, 'text-anchor': 'start', style: 'font-weight:700;fill:#334155' }, ax);
          vt.textContent = v == null ? '—' : yf(v);
        });
        root.appendChild(s);
        return;
      }

      const padL = c.padLeft ?? (c.hideAxis ? 4 : 34), padR = 4, padT = c.showValues === false ? 8 : 20, padB = 24;
      const iw = W - padL - padR, ih = H - padT - padB;
      const n = labels.length, slot = iw / n, bw = Math.min(c.barMax || 36, slot * 0.62);
      const g = node('g', { class: 'grid' }, s);
      if (!c.hideAxis) {
        const ticks = c.yTicks ?? 4;
        for (let i = 0; i <= ticks; i++) {
          const v = (max * i) / ticks, yy = padT + ih - (v / max) * ih;
          const ln = node('line', { x1: padL, x2: padL + iw, y1: yy, y2: yy, 'stroke-dasharray': i ? '3 4' : null }, g);
          if (!i) ln.setAttribute('class', 'baseline');
          const t = node('text', { x: padL - 8, y: yy + 4, 'text-anchor': 'end' }, ax); t.textContent = yf(Math.round(v * 10) / 10);
        }
      } else {
        node('line', { x1: padL, x2: padL + iw, y1: padT + ih, y2: padT + ih, class: 'baseline' }, g);
      }
      const maxLabels = Math.max(2, Math.floor(iw / (c.xLabelWidth || 34)));
      const every = Math.max(1, Math.ceil(n / maxLabels));
      labels.forEach((lb, i) => {
        const v = values[i], cx = padL + slot * i + slot / 2;
        if (v != null) {
          const h = Math.max(v > 0 ? 3 : 0, (v / max) * ih);
          const r = node('rect', { x: cx - bw / 2, y: padT + ih - h, width: bw, height: h, rx: Math.min(6, bw / 3), fill: colorOf(v, i), style: c.onClick ? 'cursor:pointer' : null }, s);
          r.addEventListener('mousemove', (ev) => tip(c.tooltip ? c.tooltip(i) : `<b>${esc(lb)}</b> ${esc(yf(v))}`, ev.clientX, ev.clientY));
          r.addEventListener('mouseleave', hideTip);
          if (c.onClick) r.addEventListener('click', () => c.onClick(i));
          if (c.showValues !== false && v > 0) {
            const t = node('text', { x: cx, y: padT + ih - h - 6, 'text-anchor': 'middle', style: 'font-weight:700;fill:#475569' }, ax);
            t.textContent = yf(v);
          }
        } else if (c.nullMark !== false) {
          node('rect', { x: cx - bw / 2, y: padT + ih - 3, width: bw, height: 3, rx: 1.5, fill: '#E5E9F0' }, s);
        }
        if (i % every === 0) {
          const t = node('text', { x: cx, y: H - 6, 'text-anchor': 'middle' }, ax); t.textContent = lb;
        }
      });
      root.appendChild(s);
    });
  }

  /* ---------------------------------------------------------- DONUT */
  /** cfg: { segments:[{label, value, color}], size=150, thickness=18, center:{value, label}, gap=2 } */
  function donut(el, cfg) {
    return mount(el, cfg, (root, c) => {
      const size = c.size || 150, th = c.thickness || 18, r = (size - th) / 2, cx = size / 2;
      const segs = (c.segments || []).filter((sg) => sg.value > 0);
      const total = segs.reduce((a, b) => a + b.value, 0);
      const s = svg(size, size);
      s.style.width = size + 'px';
      s.style.margin = '0 auto';
      node('circle', { cx, cy: cx, r, fill: 'none', stroke: '#EEF1F5', 'stroke-width': th }, s);
      const C = 2 * Math.PI * r;
      let off = 0;
      const gap = total && segs.length > 1 ? (c.gap ?? 2) : 0;
      segs.forEach((sg) => {
        const len = (sg.value / total) * C;
        const arc = node('circle', {
          cx, cy: cx, r, fill: 'none', stroke: sg.color, 'stroke-width': th,
          'stroke-dasharray': `${Math.max(0, len - gap)} ${C}`, 'stroke-dashoffset': -off,
          transform: `rotate(-90 ${cx} ${cx})`, 'stroke-linecap': 'butt', style: 'cursor:default',
        }, s);
        arc.addEventListener('mousemove', (ev) => tip(`<span class="sw" style="background:${sg.color}"></span><b>${esc(sg.label)}</b> ${Math.round((sg.value / total) * 1000) / 10}%`, ev.clientX, ev.clientY));
        arc.addEventListener('mouseleave', hideTip);
        off += len;
      });
      root.style.position = 'relative';
      root.appendChild(s);
      if (c.center) {
        const ce = document.createElement('div');
        ce.style.cssText = `position:absolute;left:0;right:0;top:${size / 2}px;transform:translateY(-50%);text-align:center;pointer-events:none`;
        ce.innerHTML = `<div class="num" style="font-size:${Math.round(size / 6.2)}px;font-weight:800;letter-spacing:-.04em;line-height:1.1">${esc(c.center.value)}</div><div style="font-size:11px;color:#94A3B8;margin-top:2px">${esc(c.center.label || '')}</div>`;
        root.appendChild(ce);
      }
    });
  }

  /* ---------------------------------------------------------- SCATTER */
  /** cfg: { points:[{x,y,color,label}], xMin,xMax,yMin,yMax, xLabel,yLabel, trend:{slope,intercept}, height=240, xFormat,yFormat, onClick(p) } */
  function scatter(el, cfg) {
    return mount(el, cfg, (root, c, W) => {
      const H = c.height || 240;
      const pts = c.points || [];
      if (!pts.length) return emptyState(root, H, c.empty || '데이터가 없습니다');
      const padL = 40, padR = 14, padT = 12, padB = 38;
      const iw = W - padL - padR, ih = H - padT - padB;
      const xMin = c.xMin ?? 0, xMax = c.xMax ?? 100, yMin = c.yMin ?? 0, yMax = c.yMax ?? 100;
      const X = (v) => padL + ((v - xMin) / (xMax - xMin)) * iw;
      const Y = (v) => padT + ih - ((v - yMin) / (yMax - yMin)) * ih;
      const xf = c.xFormat || ((v) => v), yf = c.yFormat || ((v) => v);
      const s = svg(W, H);
      const g = node('g', { class: 'grid' }, s), ax = node('g', { class: 'axis' }, s);
      for (let i = 0; i <= 4; i++) {
        const yv = yMin + ((yMax - yMin) * i) / 4, xv = xMin + ((xMax - xMin) * i) / 4;
        node('line', { x1: padL, x2: padL + iw, y1: Y(yv), y2: Y(yv), 'stroke-dasharray': i ? '3 4' : null, class: i ? '' : 'baseline' }, g);
        node('line', { y1: padT, y2: padT + ih, x1: X(xv), x2: X(xv), 'stroke-dasharray': '3 4', opacity: i ? 1 : 0 }, g);
        const ty = node('text', { x: padL - 8, y: Y(yv) + 4, 'text-anchor': 'end' }, ax); ty.textContent = yf(Math.round(yv));
        const tx = node('text', { x: X(xv), y: padT + ih + 16, 'text-anchor': 'middle' }, ax); tx.textContent = xf(Math.round(xv));
      }
      if (c.xLabel) { const t = node('text', { x: padL + iw / 2, y: H - 2, 'text-anchor': 'middle', style: 'font-weight:600' }, ax); t.textContent = c.xLabel; }
      if (c.yLabel) { const t = node('text', { x: 12, y: padT + ih / 2, 'text-anchor': 'middle', transform: `rotate(-90 12 ${padT + ih / 2})`, style: 'font-weight:600' }, ax); t.textContent = c.yLabel; }
      if (c.trend && isFinite(c.trend.slope)) {
        const y0 = c.trend.intercept + c.trend.slope * xMin, y1 = c.trend.intercept + c.trend.slope * xMax;
        const clip = node('clipPath', { id: 'sc-clip' }, node('defs', {}, s));
        node('rect', { x: padL, y: padT, width: iw, height: ih }, clip);
        node('line', { x1: X(xMin), y1: Y(y0), x2: X(xMax), y2: Y(y1), stroke: '#7C3AED', 'stroke-width': 2, 'stroke-dasharray': '6 5', 'clip-path': 'url(#sc-clip)' }, s);
      }
      pts.forEach((p) => {
        const dot = node('circle', { cx: X(p.x), cy: Y(p.y), r: p.r || 6, fill: p.color || '#2563EB', 'fill-opacity': 0.78, stroke: '#fff', 'stroke-width': 1.5, style: c.onClick ? 'cursor:pointer' : null }, s);
        dot.addEventListener('mousemove', (ev) => tip(p.label || `${xf(p.x)}, ${yf(p.y)}`, ev.clientX, ev.clientY));
        dot.addEventListener('mouseleave', hideTip);
        if (c.onClick) dot.addEventListener('click', () => c.onClick(p));
      });
      root.appendChild(s);
    });
  }

  /* ---------------------------------------------------------- SPARKLINE */
  function sparkline(el, values, opts = {}) {
    return mount(el, { values, ...opts }, (root, c, W) => {
      const H = c.height || 44, vals = c.values || [];
      const s = svg(W, H);
      if (vals.length < 2) { root.appendChild(s); return; }
      const max = c.max ?? Math.max(...vals, 1), min = c.min ?? 0;
      const x = (i) => (i / (vals.length - 1)) * W;
      const y = (v) => 3 + (H - 6) - ((v - min) / (max - min || 1)) * (H - 6);
      const d = vals.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
      const color = c.color || '#2563EB';
      node('path', { d: `${d} L${W},${H} L0,${H} Z`, fill: color, opacity: 0.1 }, s);
      node('path', { d, fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linejoin': 'round' }, s);
      node('circle', { cx: x(vals.length - 1), cy: y(vals[vals.length - 1]), r: 3, fill: color }, s);
      root.appendChild(s);
    });
  }

  /* ---------------------------------------------------------- STATE STRIP */
  /** 상태 배열을 색 띠로: states = ['focus','relax',...] */
  function strip(el, states, opts = {}) {
    if (typeof el === 'string') el = document.querySelector(el);
    if (!el) return;
    const colors = opts.colors || { focus: '#16A34A', relax: '#0284C7', drowsy: '#D97706', unknown: '#E2E8F0' };
    const h = opts.height || 10;
    if (!states || !states.length) { el.innerHTML = `<div style="height:${h}px;border-radius:99px;background:#EEF1F5"></div>`; return; }
    // 연속 구간 압축
    const runs = [];
    states.forEach((st) => { const l = runs[runs.length - 1]; if (l && l.s === st) l.n++; else runs.push({ s: st, n: 1 }); });
    el.innerHTML = `<div style="display:flex;height:${h}px;border-radius:99px;overflow:hidden;gap:0">${runs.map((r) => `<i style="flex:${r.n};background:${colors[r.s] || colors.unknown}"></i>`).join('')}</div>`;
  }

  window.BLChart = { line, bars, donut, scatter, sparkline, strip, tip, hideTip };
})();
