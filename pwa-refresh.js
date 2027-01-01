/* pwa-refresh.js: pull down to refresh, and a quiet refresh when the app comes back to the foreground,
   for a page running as an installed home-screen app. No dependencies, no build step.

   In a normal browser tab (or on desktop) install() returns null and does nothing at all: no listeners,
   no indicator, no CSS, so the browser's own pull-to-refresh and overscroll are untouched.

   Usage, after the page's first data load has started:
     PwaRefresh.install({
       refresh: () => loadData(),  // re-fetch and re-render; return a promise, reject on failure
       initial: firstLoadPromise   // optional: the first load, so resume throttling counts from it
     });
   Without `refresh` a completed pull falls back to location.reload().

   Theme the indicator with CSS custom properties on .pwa-ptr: --ptr-bg, --ptr-line, --ptr-track, --ptr-accent.
   Add data-no-ptr to any element whose touches should never start a pull. */
(function (root) {
  'use strict';

  var DEFAULTS = {
    minInterval: 60000, // resume refreshes: at most one per this many ms since the last successful load
    threshold: 100,     // finger travel (px) from the touch start past which a release refreshes
    resistance: 0.6,    // indicator travel per px of finger travel, up to the threshold
    overpull: 0.25,     // ... and per px beyond it
    maxPull: 96,        // cap on the indicator's travel (px)
    minSpin: 450        // keep the spinner up at least this long (ms) so a fast refresh still registers
  };

  var CSS =
    'html{overscroll-behavior-y:contain}' +
    '.pwa-ptr{position:fixed;z-index:2147483000;left:50%;top:calc(env(safe-area-inset-top, 0px) - 44px);' +
    'width:36px;height:36px;margin-left:-18px;box-sizing:border-box;border-radius:50%;display:grid;place-items:center;' +
    'background:var(--ptr-bg,#fff);border:1px solid var(--ptr-line,rgba(0,0,0,.15));box-shadow:0 4px 14px rgba(0,0,0,.35);' +
    'pointer-events:none;opacity:0;transform:translate3d(0,var(--ptr-y,0px),0);transition:transform .25s ease,opacity .2s ease}' +
    '.pwa-ptr:not([data-state=idle]){opacity:1}' +
    '.pwa-ptr[data-state=pulling],.pwa-ptr[data-state=armed]{transition:none}' +
    '.pwa-ptr-arc{width:18px;height:18px;box-sizing:border-box;border-radius:50%;' +
    'border:2.5px solid var(--ptr-track,rgba(0,0,0,.15));border-top-color:var(--ptr-accent,currentColor);transform:rotate(var(--ptr-turn,0deg))}' +
    '.pwa-ptr[data-state=armed] .pwa-ptr-arc,.pwa-ptr[data-state=refreshing] .pwa-ptr-arc{border-right-color:var(--ptr-accent,currentColor)}' +
    '.pwa-ptr[data-state=refreshing] .pwa-ptr-arc{animation:pwa-ptr-spin .8s linear infinite}' +
    '@keyframes pwa-ptr-spin{from{transform:rotate(0deg)}to{transform:rotate(360deg)}}' +
    '@media (prefers-reduced-motion: reduce){.pwa-ptr{transition:none}' +
    '.pwa-ptr-arc,.pwa-ptr[data-state=refreshing] .pwa-ptr-arc{transform:none;animation:none}}';

  // Installed app: an Android/desktop PWA reports display-mode standalone; iOS home-screen apps set navigator.standalone.
  function isStandalone(w) {
    w = w || root;
    try {
      if (w.matchMedia && w.matchMedia('(display-mode: standalone)').matches) return true;
    } catch (e) { /* very old engines */ }
    return !!(w.navigator && w.navigator.standalone === true);
  }

  function install(opts) {
    opts = opts || {};
    var w = opts.window || root, d = w && w.document;
    if (!d || !isStandalone(w)) return null;
    if (w.__pwaRefresh) return w.__pwaRefresh;

    var o = {};
    for (var k in DEFAULTS) o[k] = opts[k] != null ? opts[k] : DEFAULTS[k];
    var now = opts.now || function () { return Date.now(); };
    var reload = typeof opts.refresh !== 'function';
    var refreshFn = reload ? function () { w.location.reload(); return new Promise(function () {}); } : opts.refresh;
    var off = [];
    function on(target, type, fn, options) {
      target.addEventListener(type, fn, options);
      off.push(function () { target.removeEventListener(type, fn, options); });
    }

    // ---- Refreshing: one at a time, and resume refreshes throttled from the last successful load. ----
    var last = -Infinity, inflight = null;
    function track(p) {
      var t = Promise.resolve(p).then(function () { last = now(); return true; }, function () { return false; });
      inflight = t;
      t.then(function () { if (inflight === t) inflight = null; });
      return t;
    }
    // Resolves true when fresh data was loaded, false when the refresh failed (offline); never rejects.
    function refresh() {
      return inflight || track(new Promise(function (res) { res(refreshFn()); }));
    }
    if (opts.initial) track(opts.initial); else last = now();

    function resume() {
      if (d.visibilityState === 'hidden' || inflight || now() - last < o.minInterval) return;
      refresh();
    }
    on(d, 'visibilitychange', function () {
      if (d.visibilityState === 'visible') resume(); else cancel();
    });
    on(w, 'pageshow', function (e) { if (e.persisted) resume(); });

    // ---- Indicator ----
    var style = d.createElement('style');
    style.textContent = CSS;
    if (d.head) d.head.insertBefore(style, d.head.firstChild);
    var el = d.createElement('div');
    el.className = 'pwa-ptr';
    el.setAttribute('aria-hidden', 'true');
    el.innerHTML = '<span class="pwa-ptr-arc"></span>';
    (d.body || d.documentElement).appendChild(el);

    var hold = o.threshold * o.resistance;
    function travel(dy) {
      var y = dy <= o.threshold ? dy * o.resistance : hold + (dy - o.threshold) * o.overpull;
      return Math.round(Math.min(o.maxPull, Math.max(0, y)));
    }
    function show(state, y, turn) {
      el.setAttribute('data-state', state);
      el.style.setProperty('--ptr-y', y + 'px');
      el.style.setProperty('--ptr-turn', (turn || 0) + 'deg');
    }
    show('idle', 0);

    // ---- Pull gesture ----
    var pull = null; // {x, y, dy, active} for the current single-finger touch, if it may become a pull
    var busy = false; // a pull-triggered refresh is showing its spinner

    function atTop() {
      var se = d.scrollingElement || d.documentElement;
      return (w.scrollY || w.pageYOffset || 0) <= 0 && (!se || se.scrollTop <= 0);
    }
    function zoomed() {
      var vv = w.visualViewport;
      return !!vv && (vv.scale > 1.01 || vv.offsetTop > 0.5);
    }
    // Touches inside form fields, opted-out elements, or an inner scroller that isn't at its own top never pull.
    function blocked(n) {
      for (; n && n.nodeType === 1 && n !== d.body && n !== d.documentElement; n = n.parentNode) {
        if (n.scrollTop > 0 || n.isContentEditable) return true;
        if (n.hasAttribute && n.hasAttribute('data-no-ptr')) return true;
        if (/^(INPUT|TEXTAREA|SELECT)$/.test(n.tagName)) return true;
      }
      return false;
    }
    function cancel() {
      var was = pull && pull.active;
      pull = null;
      if (was && !busy) show('idle', 0);
    }

    function onStart(e) {
      cancel(); // a second finger ends a pull in progress
      if (busy || e.touches.length !== 1 || !atTop() || zoomed() || blocked(e.target)) return;
      var t = e.touches[0];
      pull = { x: t.clientX, y: t.clientY, dy: 0, active: false };
    }
    function onMove(e) {
      if (!pull) return;
      if (e.touches.length !== 1) { cancel(); return; }
      var t = e.touches[0], dx = t.clientX - pull.x, dy = t.clientY - pull.y;
      if (!pull.active) {
        if (!dx && !dy) return;
        // Only a mostly-downward first move at the very top becomes a pull; anything else is left to the browser.
        if (dy <= 0 || Math.abs(dx) >= dy || !atTop()) { pull = null; return; }
        pull.active = true;
      }
      // Stop the rubber band (iOS) or overscroll from fighting the pull. Only while a downward pull is live.
      if (e.cancelable) e.preventDefault();
      pull.dy = Math.max(0, dy);
      show(pull.dy >= o.threshold ? 'armed' : 'pulling', travel(pull.dy), Math.round(pull.dy / o.threshold * 270));
    }
    function onEnd(e) {
      if (!pull) return;
      var p = pull;
      pull = null;
      if (!p.active) return;
      var t = e.changedTouches && e.changedTouches[0];
      var dy = t ? Math.max(p.dy, t.clientY - p.y) : p.dy;
      if (dy < o.threshold) { show('idle', 0); return; }
      busy = true;
      show('refreshing', Math.round(hold), 0);
      var t0 = now();
      refresh().then(function (ok) {
        el.setAttribute('data-result', ok ? 'ok' : 'failed');
        w.setTimeout(function () { busy = false; show('idle', 0); }, Math.max(0, o.minSpin - (now() - t0)));
      });
    }

    on(d, 'touchstart', onStart, { passive: true });
    on(d, 'touchmove', onMove, { passive: false });
    on(d, 'touchend', onEnd, { passive: true });
    on(d, 'touchcancel', cancel, { passive: true });

    var api = {
      refresh: refresh,
      element: el,
      options: o,
      destroy: function () {
        off.forEach(function (f) { f(); });
        if (el.parentNode) el.parentNode.removeChild(el);
        if (style.parentNode) style.parentNode.removeChild(style);
        if (w.__pwaRefresh === api) w.__pwaRefresh = null;
      }
    };
    w.__pwaRefresh = api;
    return api;
  }

  var PwaRefresh = { install: install, isStandalone: isStandalone, defaults: DEFAULTS };
  if (typeof module === 'object' && module.exports) module.exports = PwaRefresh;
  if (root) root.PwaRefresh = PwaRefresh;
})(typeof window !== 'undefined' ? window : undefined);
