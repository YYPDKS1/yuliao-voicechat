/* ==========================================================================
   语聊 VoiceChat — site interactions
   theme · menu · reveal · camera pan/zoom · horizontal rail · lightbox
   ========================================================================== */

(() => {
  'use strict';

  const root = document.documentElement;
  const $ = (selector, context = document) => context.querySelector(selector);
  const $$ = (selector, context = document) => Array.from(context.querySelectorAll(selector));
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
  const pad2 = (value) => String(value).padStart(2, '0');
  const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  let reduced = motionQuery.matches;

  /* ---------- theme ---------- */

  const themeMeta = $('meta[name="theme-color"]');
  const themeButtons = $$('[data-theme-toggle]');

  function syncThemeUi() {
    const isDark = root.getAttribute('data-theme') !== 'light';
    themeButtons.forEach((button) => {
      const label = isDark ? '切换到浅色主题' : '切换到深色主题';
      button.setAttribute('aria-label', label);
      button.setAttribute('title', label);
    });
    if (themeMeta) themeMeta.setAttribute('content', isDark ? '#06060a' : '#f2f1ec');
  }

  function applyTheme(theme) {
    root.setAttribute('data-theme', theme === 'light' ? 'light' : 'dark');
    try { localStorage.setItem('vc-theme', theme); } catch (_) { /* ignore */ }
    syncThemeUi();
  }

  syncThemeUi();
  themeButtons.forEach((button) => {
    button.addEventListener('click', () => {
      const next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      if (document.startViewTransition && !reduced) {
        document.startViewTransition(() => applyTheme(next));
      } else {
        applyTheme(next);
      }
    });
  });

  /* ---------- scroll progress + header state ---------- */

  const bar = document.createElement('div');
  bar.className = 'scroll-progress';
  bar.setAttribute('aria-hidden', 'true');
  bar.innerHTML = '<span></span>';
  document.body.prepend(bar);
  const barFill = bar.firstElementChild;
  const header = $('[data-header]');
  let scrollQueued = false;

  function syncChrome() {
    const y = window.scrollY || 0;
    if (header) header.classList.toggle('is-scrolled', y > 24);
    const max = document.documentElement.scrollHeight - window.innerHeight;
    const progress = max > 0 ? clamp(y / max, 0, 1) : 0;
    barFill.style.transform = `scaleX(${progress.toFixed(4)})`;
  }

  /* ---------- mobile menu ---------- */

  const menu = $('[data-mobile-menu]');
  const menuButton = $('[data-menu-toggle]');

  function setMenu(open, moveFocus = true) {
    if (!menu || !menuButton) return;
    menu.classList.toggle('is-open', open);
    menu.setAttribute('aria-hidden', String(!open));
    if ('inert' in menu) menu.inert = !open;
    menuButton.setAttribute('aria-expanded', String(open));
    menuButton.setAttribute('aria-label', open ? '关闭导航菜单' : '打开导航菜单');
    root.classList.toggle('menu-open', open);
    if (open && moveFocus) {
      const first = $('a, button', menu);
      if (first) first.focus({ preventScroll: true });
    }
  }

  if (menu && menuButton) {
    menuButton.addEventListener('click', () => setMenu(!menu.classList.contains('is-open')));
    $$('a', menu).forEach((link) => link.addEventListener('click', () => setMenu(false, false)));
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && menu.classList.contains('is-open')) {
        setMenu(false);
        menuButton.focus();
      }
    });
    document.addEventListener('pointerdown', (event) => {
      if (!menu.classList.contains('is-open')) return;
      if (menu.contains(event.target) || menuButton.contains(event.target)) return;
      setMenu(false);
    });
  }

  /* ---------- reveal ---------- */

  const revealEls = $$('.reveal');
  $$('[data-stagger]').forEach((group) => {
    let order = 0;
    Array.from(group.children).forEach((child) => {
      if (child.classList.contains('reveal')) {
        child.style.setProperty('--d', `${Math.min(order * 70, 420)}ms`);
        order += 1;
      }
    });
  });

  function revealAll() {
    revealEls.forEach((el) => el.classList.add('is-visible'));
  }

  if (reduced || !('IntersectionObserver' in window)) {
    revealAll();
  } else {
    const revealObserver = new IntersectionObserver((entries, observer) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('is-visible');
        observer.unobserve(entry.target);
      });
    }, { threshold: 0.08, rootMargin: '0px 0px -8% 0px' });
    revealEls.forEach((el) => revealObserver.observe(el));
  }

  /* ---------- scroll-driven motion: cameras, rail, tilt, lightbox ---------- */

  const cameras = $$('[data-camera]').map((el) => ({ el, s: 1.02, ts: 1.02, y: 0, ty: 0 }));
  const tilts = $$('[data-tilt]').map((el) => ({
    el,
    frame: $('.hero-shot', el) || el,
    rx: 0, ry: 0, trx: 0, try: 0,
  }));
  const rails = $$('[data-rail]').map((rail) => {
    const viewport = $('.rail-viewport', rail);
    const track = $('[data-rail-track]', rail);
    const cards = $$('.rail-card', rail);
    return {
      rail,
      viewport,
      track,
      cards,
      indexEl: $('[data-rail-index]', rail),
      meter: $('[data-rail-meter]', rail),
      totalEl: $('.rail-total', rail),
      p: 0, tp: 0, shift: 0, padLeft: 0, desktop: false, centers: [],
    };
  });

  rails.forEach((r) => {
    if (r.totalEl) r.totalEl.textContent = pad2(r.cards.length);
  });

  function layoutRails(initial = false) {
    const desktopOk = window.innerWidth > 900 && !reduced;
    rails.forEach((r) => {
      r.rail.classList.toggle('is-static', !desktopOk);
      r.desktop = desktopOk;
      if (!desktopOk) {
        r.track.style.transform = '';
        r.cards.forEach((card) => { card.style.transform = ''; card.style.opacity = ''; });
        r.shift = 0;
        return;
      }
      const viewportStyle = getComputedStyle(r.viewport);
      const padLeft = parseFloat(viewportStyle.paddingLeft) || 0;
      const padRight = parseFloat(viewportStyle.paddingRight) || 0;
      r.padLeft = padLeft;
      r.shift = Math.max(0, padLeft + r.track.scrollWidth - (r.viewport.clientWidth - padRight));
      r.centers = r.cards.map((card) => card.offsetLeft + card.offsetWidth / 2);
      if (initial) { r.p = 0; r.tp = 0; }
    });
  }

  function updateTargets(initial = false) {
    const vh = window.innerHeight || 1;
    if (!reduced) {
      cameras.forEach((camera) => {
        const rect = camera.el.getBoundingClientRect();
        const t = clamp((vh - rect.top) / (vh + rect.height), 0, 1);
        const off = Math.abs(t - 0.5) * 2;
        camera.ts = 1.02 + 0.055 * Math.pow(off, 1.4);
        camera.ty = (t - 0.5) * -16;
        if (initial) { camera.s = camera.ts; camera.y = camera.ty; }
      });
      rails.forEach((r) => {
        if (!r.desktop) return;
        const rect = r.rail.getBoundingClientRect();
        const span = r.rail.offsetHeight - vh;
        r.tp = span > 0 ? clamp(-rect.top / span, 0, 1) : 0;
        if (initial) r.p = r.tp;
      });
      tilts.forEach((tilt) => {
        if (initial) { tilt.rx = 0; tilt.ry = 0; }
      });
    }
  }

  function applyRail(r) {
    if (!r.desktop) return;
    const x = -r.shift * r.p;
    r.track.style.transform = `translate3d(${x.toFixed(2)}px, 0, 0)`;
    const viewCenter = r.viewport.clientWidth / 2;
    r.centers.forEach((center, index) => {
      const card = r.cards[index];
      const relative = Math.abs(r.padLeft + center + x - viewCenter) / Math.max(1, viewCenter);
      const distance = clamp(relative, 0, 1);
      const scale = 1 - distance * 0.085;
      const opacity = 1 - distance * 0.35;
      card.style.transform = `scale(${scale.toFixed(4)})`;
      card.style.opacity = opacity.toFixed(3);
    });
    if (r.meter) r.meter.style.transform = `scaleX(${r.p.toFixed(4)})`;
    if (r.indexEl) {
      const current = Math.round(r.p * (r.cards.length - 1)) + 1;
      r.indexEl.textContent = pad2(current);
    }
  }

  let rafId = 0;

  function scheduleTick() {
    if (rafId) return;
    rafId = requestAnimationFrame(tick);
  }

  function tick() {
    rafId = 0;
    if (reduced) return;
    let active = false;

    cameras.forEach((camera) => {
      const ds = camera.ts - camera.s;
      const dy = camera.ty - camera.y;
      if (Math.abs(ds) > 0.0002 || Math.abs(dy) > 0.02) active = true;
      camera.s += ds * 0.12;
      camera.y += dy * 0.14;
      camera.el.style.transform = `translate3d(0, ${camera.y.toFixed(2)}px, 0) scale(${camera.s.toFixed(4)})`;
    });

    tilts.forEach((tilt) => {
      const dx = tilt.trx - tilt.rx;
      const dy = tilt.try - tilt.ry;
      if (Math.abs(dx) > 0.004 || Math.abs(dy) > 0.004) active = true;
      tilt.rx += dx * 0.1;
      tilt.ry += dy * 0.1;
      tilt.frame.style.transform = `rotateX(${tilt.rx.toFixed(3)}deg) rotateY(${tilt.ry.toFixed(3)}deg)`;
    });

    rails.forEach((r) => {
      if (!r.desktop) return;
      const dp = r.tp - r.p;
      if (Math.abs(dp) > 0.0004) active = true;
      r.p += dp * 0.09;
      applyRail(r);
    });

    if (active) scheduleTick();
  }

  function updateScrollDriven() {
    syncChrome();
    if (reduced) return;
    updateTargets(false);
    scheduleTick();
  }

  /* pointer tilt on the hero visual */
  const finePointer = window.matchMedia('(hover: hover) and (pointer: fine)').matches;
  if (finePointer && tilts.length) {
    tilts.forEach((tilt) => {
      tilt.el.addEventListener('pointermove', (event) => {
        if (reduced) return;
        const rect = tilt.el.getBoundingClientRect();
        const px = (event.clientX - rect.left) / Math.max(1, rect.width) - 0.5;
        const py = (event.clientY - rect.top) / Math.max(1, rect.height) - 0.5;
        tilt.try = clamp(px * 5.2, -3, 3);
        tilt.trx = clamp(-py * 5.2, -3, 3);
        scheduleTick();
      });
      tilt.el.addEventListener('pointerleave', () => {
        tilt.trx = 0;
        tilt.try = 0;
        scheduleTick();
      });
    });
  }

  /* ---------- lightbox ---------- */

  const figures = $$('figure.shot, figure.rail-card');
  const items = [];

  if (figures.length) {
    const dialog = document.createElement('dialog');
    dialog.className = 'lightbox';
    dialog.setAttribute('aria-label', '图片查看器');
    dialog.innerHTML = `
      <div class="lb-top">
        <div class="lb-title" data-lb-title></div>
        <div class="lb-tools">
          <button class="lb-btn" type="button" data-lb-zoom-out aria-label="缩小">−</button>
          <button class="lb-btn" type="button" data-lb-zoom-in aria-label="放大">+</button>
          <button class="lb-btn" type="button" data-lb-reset aria-label="重置缩放">1:1</button>
          <button class="lb-btn" type="button" data-lb-close aria-label="关闭图片查看器">✕</button>
        </div>
      </div>
      <div class="lb-stage" data-lb-stage>
        <img class="lb-image" data-lb-image alt="">
        <button class="lb-btn lb-prev" type="button" data-lb-prev aria-label="上一张">‹</button>
        <button class="lb-btn lb-next" type="button" data-lb-next aria-label="下一张">›</button>
      </div>
      <div class="lb-bottom">
        <span class="lb-counter" data-lb-counter aria-live="polite"></span>
        <span class="lb-hint">拖动平移 · 滚轮或双指缩放 · 双击放大</span>
      </div>`;
    document.body.appendChild(dialog);

    const stage = $('[data-lb-stage]', dialog);
    const imageEl = $('[data-lb-image]', dialog);
    const titleEl = $('[data-lb-title]', dialog);
    const counterEl = $('[data-lb-counter]', dialog);
    const closeBtn = $('[data-lb-close]', dialog);

    const view = { scale: 1, x: 0, y: 0, ts: 1, tx: 0, ty: 0, baseW: 0, baseH: 0, stageW: 0, stageH: 0 };
    const pointers = new Map();
    let drag = null;
    let pinch = null;
    let current = 0;
    let isOpen = false;
    let previousFocus = null;
    let loadToken = 0;
    let lbRaf = 0;

    figures.forEach((fig, index) => {
      const img = $('img', fig);
      if (!img) return;
      const caption = (($('figcaption', fig)?.textContent) || '').replace(/\s+/g, ' ').trim();
      const item = { fig, img, src: img.currentSrc || img.src, alt: img.alt || '', caption };
      items.push(item);
      fig.classList.add('zoomable');
      fig.setAttribute('role', 'button');
      fig.setAttribute('tabindex', '0');
      fig.setAttribute('aria-label', `放大查看：${caption || item.alt || '界面截图'}`);
      fig.addEventListener('click', () => openLightbox(items.indexOf(item)));
      fig.addEventListener('keydown', (event) => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        openLightbox(items.indexOf(item));
      });
    });

    function applyView() {
      imageEl.style.transform = `translate3d(${view.x.toFixed(2)}px, ${view.y.toFixed(2)}px, 0) scale(${view.scale.toFixed(4)})`;
    }

    function measure() {
      view.stageW = stage.clientWidth;
      view.stageH = stage.clientHeight;
      view.baseW = imageEl.offsetWidth;
      view.baseH = imageEl.offsetHeight;
    }

    function clampViewTarget() {
      const maxX = Math.max(0, (view.baseW * view.ts - view.stageW) / 2);
      const maxY = Math.max(0, (view.baseH * view.ts - view.stageH) / 2);
      view.tx = clamp(view.tx, -maxX, maxX);
      view.ty = clamp(view.ty, -maxY, maxY);
    }

    function scheduleLightbox() {
      if (lbRaf) return;
      lbRaf = requestAnimationFrame(stepLightbox);
    }

    function stepLightbox() {
      lbRaf = 0;
      if (!isOpen) return;
      const k = reduced ? 1 : 0.22;
      view.scale += (view.ts - view.scale) * k;
      view.x += (view.tx - view.x) * k;
      view.y += (view.ty - view.y) * k;
      applyView();
      if (!reduced && (Math.abs(view.ts - view.scale) > 0.0005 || Math.abs(view.tx - view.x) > 0.05 || Math.abs(view.ty - view.y) > 0.05)) {
        scheduleLightbox();
      }
    }

    function resetView(immediate = false) {
      view.ts = 1;
      view.tx = 0;
      view.ty = 0;
      if (immediate || reduced) {
        view.scale = 1;
        view.x = 0;
        view.y = 0;
        applyView();
      }
      scheduleLightbox();
    }

    function zoomAt(nextScale, clientX, clientY) {
      if (!view.baseW) return;
      const rect = stage.getBoundingClientRect();
      const mx = clientX - rect.left - rect.width / 2;
      const my = clientY - rect.top - rect.height / 2;
      const target = clamp(nextScale, 1, 6);
      const factor = target / view.ts;
      view.tx = mx - (mx - view.tx) * factor;
      view.ty = my - (my - view.ty) * factor;
      view.ts = target;
      if (target <= 1.001) {
        view.ts = 1;
        view.tx = 0;
        view.ty = 0;
      }
      clampViewTarget();
      scheduleLightbox();
    }

    function zoomCenter(factor) {
      const rect = stage.getBoundingClientRect();
      zoomAt(view.ts * factor, rect.left + rect.width / 2, rect.top + rect.height / 2);
    }

    function showItem(index, immediate = false) {
      const total = items.length;
      current = ((index % total) + total) % total;
      const item = items[current];
      const token = ++loadToken;
      imageEl.src = item.src;
      imageEl.alt = item.alt;
      titleEl.textContent = item.caption || item.alt || '';
      counterEl.textContent = `${pad2(current + 1)} / ${pad2(total)}`;
      view.ts = 1;
      view.tx = 0;
      view.ty = 0;
      if (immediate) { view.scale = 1; view.x = 0; view.y = 0; }
      applyView();
      const afterLoad = () => {
        if (token !== loadToken || !isOpen) return;
        requestAnimationFrame(() => {
          if (token !== loadToken || !isOpen) return;
          measure();
          clampViewTarget();
          if (reduced) { view.scale = view.ts; view.x = view.tx; view.y = view.ty; applyView(); }
          scheduleLightbox();
        });
      };
      if (imageEl.complete && imageEl.naturalWidth) afterLoad();
      else imageEl.addEventListener('load', afterLoad, { once: true });
    }

    function openLightbox(index) {
      if (!items.length) return;
      previousFocus = document.activeElement;
      isOpen = true;
      document.documentElement.classList.add('lightbox-open');
      if (typeof dialog.showModal === 'function') dialog.showModal();
      else dialog.setAttribute('open', '');
      showItem(index, true);
      requestAnimationFrame(() => closeBtn.focus({ preventScroll: true }));
    }

    function closeLightbox() {
      if (!isOpen) return;
      if (typeof dialog.close === 'function') dialog.close();
      else {
        dialog.removeAttribute('open');
        onDialogClose();
      }
    }

    function onDialogClose() {
      isOpen = false;
      document.documentElement.classList.remove('lightbox-open');
      if (lbRaf) cancelAnimationFrame(lbRaf);
      lbRaf = 0;
      pointers.clear();
      drag = null;
      pinch = null;
      stage.classList.remove('is-dragging');
      imageEl.removeAttribute('src');
      imageEl.alt = '';
      titleEl.textContent = '';
      if (previousFocus && typeof previousFocus.focus === 'function') {
        previousFocus.focus({ preventScroll: true });
      }
    }

    dialog.addEventListener('close', onDialogClose);
    dialog.addEventListener('cancel', (event) => {
      event.preventDefault();
      closeLightbox();
    });

    closeBtn.addEventListener('click', closeLightbox);
    $('[data-lb-prev]', dialog).addEventListener('click', () => showItem(current - 1));
    $('[data-lb-next]', dialog).addEventListener('click', () => showItem(current + 1));
    $('[data-lb-zoom-in]', dialog).addEventListener('click', () => zoomCenter(1.3));
    $('[data-lb-zoom-out]', dialog).addEventListener('click', () => zoomCenter(1 / 1.3));
    $('[data-lb-reset]', dialog).addEventListener('click', () => resetView());

    dialog.addEventListener('wheel', (event) => {
      if (!isOpen) return;
      event.preventDefault();
      const delta = event.deltaMode === 1 ? event.deltaY * 16 : event.deltaY;
      zoomAt(view.ts * Math.exp(-delta * 0.0014), event.clientX, event.clientY);
    }, { passive: false });

    stage.addEventListener('dblclick', (event) => {
      if (!isOpen || event.target.closest('button')) return;
      if (view.ts > 1.15) resetView();
      else zoomAt(2.2, event.clientX, event.clientY);
    });

    function beginPinch() {
      const points = Array.from(pointers.values());
      if (points.length < 2) { pinch = null; return; }
      const [a, b] = points;
      pinch = {
        dist: Math.hypot(a.x - b.x, a.y - b.y) || 1,
        mid: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 },
      };
    }

    stage.addEventListener('pointerdown', (event) => {
      if (!isOpen) return;
      if (event.pointerType === 'mouse' && event.button !== 0) return;
      if (event.target.closest('button')) return;
      event.preventDefault();
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      try { stage.setPointerCapture(event.pointerId); } catch (_) { /* ignore */ }
      if (pointers.size === 1) {
        drag = { sx: event.clientX, sy: event.clientY, stx: view.tx, sty: view.ty };
        pinch = null;
      } else if (pointers.size === 2) {
        drag = null;
        beginPinch();
      }
      stage.classList.add('is-dragging');
    });

    stage.addEventListener('pointermove', (event) => {
      if (!isOpen || !pointers.has(event.pointerId)) return;
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pointers.size === 1 && drag) {
        view.tx = drag.stx + (event.clientX - drag.sx);
        view.ty = drag.sty + (event.clientY - drag.sy);
        clampViewTarget();
        scheduleLightbox();
      } else if (pointers.size >= 2 && pinch) {
        const points = Array.from(pointers.values());
        const [a, b] = points;
        const dist = Math.hypot(a.x - b.x, a.y - b.y) || 1;
        const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        const rect = stage.getBoundingClientRect();
        const cx = rect.left + rect.width / 2;
        const cy = rect.top + rect.height / 2;
        const nextScale = clamp(view.ts * (dist / pinch.dist), 1, 6);
        const factor = nextScale / view.ts;
        const mx = mid.x - cx;
        const my = mid.y - cy;
        view.tx = mx - (mx - view.tx) * factor + (mid.x - pinch.mid.x);
        view.ty = my - (my - view.ty) * factor + (mid.y - pinch.mid.y);
        view.ts = nextScale;
        if (nextScale <= 1.001) { view.ts = 1; view.tx = 0; view.ty = 0; }
        clampViewTarget();
        pinch.dist = dist;
        pinch.mid = mid;
        scheduleLightbox();
      }
    });

    function endPointer(event) {
      if (!pointers.has(event.pointerId)) return;
      pointers.delete(event.pointerId);
      try { stage.releasePointerCapture(event.pointerId); } catch (_) { /* ignore */ }
      if (pointers.size === 1) {
        const point = Array.from(pointers.values())[0];
        drag = { sx: point.x, sy: point.y, stx: view.tx, sty: view.ty };
        pinch = null;
      } else if (pointers.size === 0) {
        drag = null;
        pinch = null;
        stage.classList.remove('is-dragging');
      } else {
        beginPinch();
      }
    }

    stage.addEventListener('pointerup', endPointer);
    stage.addEventListener('pointercancel', endPointer);

    dialog.addEventListener('keydown', (event) => {
      if (!isOpen) return;
      const key = event.key;
      if (key === 'ArrowLeft' || key === 'ArrowRight') {
        event.preventDefault();
        if (view.ts > 1.05) {
          view.tx += key === 'ArrowLeft' ? 64 : -64;
          clampViewTarget();
          scheduleLightbox();
        } else {
          showItem(current + (key === 'ArrowLeft' ? -1 : 1));
        }
      } else if (key === '+' || key === '=') {
        event.preventDefault();
        zoomCenter(1.25);
      } else if (key === '-' || key === '_') {
        event.preventDefault();
        zoomCenter(0.8);
      } else if (key === '0') {
        event.preventDefault();
        resetView();
      }
    });

    window.addEventListener('resize', () => {
      if (!isOpen) return;
      measure();
      clampViewTarget();
      scheduleLightbox();
    });

    /* expose opening to the outside if ever needed */
    window.__voicechatOpenLightbox = openLightbox;
  }

  /* ---------- copy buttons ---------- */

  $$('[data-copy]').forEach((button) => {
    let timer = 0;
    const original = button.textContent;
    button.addEventListener('click', async () => {
      const text = button.getAttribute('data-copy') || '';
      let copied = false;
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(text);
          copied = true;
        }
      } catch (_) { copied = false; }
      if (!copied) {
        try {
          const area = document.createElement('textarea');
          area.value = text;
          area.setAttribute('readonly', '');
          area.style.position = 'fixed';
          area.style.opacity = '0';
          document.body.appendChild(area);
          area.select();
          copied = document.execCommand('copy');
          document.body.removeChild(area);
        } catch (_) { copied = false; }
      }
      clearTimeout(timer);
      button.textContent = copied ? '已复制' : '复制失败';
      timer = window.setTimeout(() => { button.textContent = original; }, 1700);
    });
  });

  /* ---------- boot motion ---------- */

  function refreshMotionPreference() {
    reduced = motionQuery.matches;
    if (reduced) {
      revealAll();
      cameras.forEach((camera) => { camera.el.style.transform = ''; });
      tilts.forEach((tilt) => {
        tilt.rx = tilt.ry = tilt.trx = tilt.try = 0;
        tilt.frame.style.transform = '';
      });
    }
    layoutRails(reduced);
    updateTargets(true);
    if (reduced) {
      if (rafId) cancelAnimationFrame(rafId);
      rafId = 0;
    } else {
      scheduleTick();
    }
  }

  layoutRails(true);
  updateTargets(true);
  syncChrome();
  if (!reduced) scheduleTick();
  if (motionQuery.addEventListener) motionQuery.addEventListener('change', refreshMotionPreference);

  let resizeRaf = 0;
  window.addEventListener('resize', () => {
    if (resizeRaf) cancelAnimationFrame(resizeRaf);
    resizeRaf = requestAnimationFrame(() => {
      resizeRaf = 0;
      layoutRails();
      updateTargets(false);
      scheduleTick();
      syncChrome();
    });
  }, { passive: true });

  window.addEventListener('scroll', () => {
    if (scrollQueued) return;
    scrollQueued = true;
    requestAnimationFrame(() => {
      scrollQueued = false;
      updateScrollDriven();
    });
  }, { passive: true });

  window.addEventListener('load', () => {
    layoutRails();
    updateTargets(false);
    scheduleTick();
    syncChrome();
  });

  if (menu) setMenu(false, false);
})();
