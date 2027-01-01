// Drives pwa-refresh.js through scenarios against a small fake window/document and prints the
// observations as JSON for tests/test_pwa_refresh.py. Run: node tests/pwa_refresh_harness.js
'use strict';
const path = require('path');
const PwaRefresh = require(path.join(__dirname, '..', 'pwa-refresh.js'));

function makeEnv({ displayStandalone = false, iosStandalone = false, scrollY = 0, scale = 1 } = {}) {
  const listeners = [];
  const target = name => ({
    addEventListener(type, fn, opts) { listeners.push({ target: name, type, fn, opts }); },
    removeEventListener(type, fn) {
      const i = listeners.findIndex(l => l.target === name && l.type === type && l.fn === fn);
      if (i >= 0) listeners.splice(i, 1);
    },
  });
  const el = tag => {
    const attrs = {}, props = {};
    return {
      tagName: tag.toUpperCase(), nodeType: 1, parentNode: null, children: [], scrollTop: 0, className: '', innerHTML: '', textContent: '',
      style: { setProperty(k, v) { props[k] = v; }, getPropertyValue(k) { return props[k]; } },
      setAttribute(k, v) { attrs[k] = String(v); }, getAttribute(k) { return k in attrs ? attrs[k] : null; },
      hasAttribute(k) { return k in attrs; },
      appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
      insertBefore(c) { this.children.unshift(c); c.parentNode = this; return c; },
      removeChild(c) { this.children.splice(this.children.indexOf(c), 1); c.parentNode = null; return c; },
    };
  };
  const doc = Object.assign(target('document'), { visibilityState: 'visible', createElement: el });
  doc.documentElement = el('html'); doc.head = el('head'); doc.body = el('body');
  doc.documentElement.appendChild(doc.head); doc.documentElement.appendChild(doc.body);
  doc.documentElement.parentNode = doc; doc.scrollingElement = doc.documentElement;
  doc.documentElement.scrollTop = scrollY;
  const media = [];
  const win = Object.assign(target('window'), {
    document: doc, scrollY, reloads: 0,
    navigator: iosStandalone ? { standalone: true } : {},
    matchMedia: q => { media.push(q); return { matches: displayStandalone && q === '(display-mode: standalone)' }; },
    visualViewport: { scale, offsetTop: 0 },
    setTimeout: (f, ms) => setTimeout(f, ms),
    location: { reload() { win.reloads++; } },
  });
  let clock = 1e6;
  const env = {
    win, doc, listeners, media,
    tick(ms) { clock += ms; }, now: () => clock,
    fire(tgt, type, ev = {}) {
      for (const l of listeners.slice()) if (l.target === tgt && l.type === type) l.fn(ev);
      return ev;
    },
    touch(type, pts, { target = doc.body, changed } = {}) {
      const touches = pts.map(([x, y]) => ({ clientX: x, clientY: y }));
      const ev = {
        type, target, cancelable: true, defaultPrevented: false,
        touches: type === 'touchend' || type === 'touchcancel' ? [] : touches,
        changedTouches: (changed || pts).map(([x, y]) => ({ clientX: x, clientY: y })),
        preventDefault() { this.defaultPrevented = true; },
      };
      return env.fire('document', type, ev);
    },
    indicator() {
      const e = doc.body.children.find(c => c.className === 'pwa-ptr');
      return e && { state: e.getAttribute('data-state'), y: e.style.getPropertyValue('--ptr-y'), result: e.getAttribute('data-result') };
    },
  };
  return env;
}

// A refresh function whose calls can be resolved or rejected by hand.
function deferredRefresh() {
  const calls = [];
  const fn = () => new Promise((resolve, reject) => calls.push({ resolve, reject }));
  return { fn, calls };
}
const settle = () => new Promise(r => setTimeout(r, 5));
const opts = (env, extra) => Object.assign({ window: env.win, now: env.now, minSpin: 0 }, extra);
const pull = (env, dys, { x = 200, y0 = 100, dxs } = {}) => {
  const start = env.touch('touchstart', [[x, y0]]);
  const moves = dys.map((dy, i) => env.touch('touchmove', [[x + (dxs ? dxs[i] : 0), y0 + dy]]));
  return { start, moves };
};

const scenarios = {
  async browser_tab() {
    const env = makeEnv();
    const ctl = PwaRefresh.install(opts(env, { refresh: () => Promise.resolve() }));
    return { ctl: ctl === null, listeners: env.listeners.length, head: env.doc.head.children.length, body: env.doc.body.children.length, media: env.media };
  },

  async display_mode_standalone() {
    const env = makeEnv({ displayStandalone: true });
    const ctl = PwaRefresh.install(opts(env, { refresh: () => Promise.resolve() }));
    const again = PwaRefresh.install(opts(env, { refresh: () => Promise.resolve() }));
    const l = env.listeners.map(x => ({ target: x.target, type: x.type, passive: x.opts ? x.opts.passive : undefined }));
    const css = env.doc.head.children[0].textContent;
    const out = { ctl: !!ctl, same: again === ctl, listeners: l, indicator: env.indicator(), css };
    ctl.destroy();
    out.after_destroy = { listeners: env.listeners.length, body: env.doc.body.children.length, head: env.doc.head.children.length };
    return out;
  },

  async ios_standalone() {
    const env = makeEnv({ iosStandalone: true });
    const ctl = PwaRefresh.install(opts(env, { refresh: () => Promise.resolve() }));
    return { ctl: !!ctl, listeners: env.listeners.length, indicator: env.indicator() };
  },

  async resume_throttle() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); }, initial: Promise.resolve() }));
    await settle();
    const seen = {};
    env.tick(30000); env.fire('document', 'visibilitychange'); await settle(); seen.at30s = n;
    env.tick(29000); env.doc.visibilityState = 'hidden'; env.fire('document', 'visibilitychange'); await settle(); seen.hidden_at59s = n;
    env.tick(2000); env.fire('window', 'pageshow', { persisted: false }); await settle(); seen.pageshow_not_persisted_at61s = n;
    env.doc.visibilityState = 'visible'; env.fire('document', 'visibilitychange'); await settle(); seen.visible_at61s = n;
    env.tick(1000); env.fire('document', 'visibilitychange'); await settle(); seen.visible_1s_after_refresh = n;
    env.tick(60000); env.fire('window', 'pageshow', { persisted: true }); await settle(); seen.pageshow_persisted_60s_later = n;
    return seen;
  },

  async resume_after_failed_initial_load() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); }, initial: Promise.reject(new Error('offline')) }));
    await settle();
    env.tick(1000); env.fire('document', 'visibilitychange'); await settle();
    return { calls: n };
  },

  async dedupe() {
    const env = makeEnv({ displayStandalone: true });
    const r = deferredRefresh();
    const ctl = PwaRefresh.install(opts(env, { refresh: r.fn }));
    env.tick(61000);
    env.fire('document', 'visibilitychange');
    env.fire('window', 'pageshow', { persisted: true });
    const a = ctl.refresh(), b = ctl.refresh();
    pull(env, [5, 60, 130]); env.touch('touchend', [], { changed: [[200, 230]] });
    const calls_while_pending = r.calls.length;
    r.calls[0].resolve();
    const results = await Promise.all([a, b]);
    await settle();
    const c = ctl.refresh(); const calls_after = r.calls.length; r.calls[1].resolve(); await c;
    return { calls_while_pending, same_promise: a === b, results, calls_after };
  },

  async pull_past_threshold() {
    const env = makeEnv({ displayStandalone: true });
    const r = deferredRefresh();
    PwaRefresh.install(opts(env, { refresh: r.fn }));
    const start = env.touch('touchstart', [[200, 100]]);
    const prevented = [], trace = [];
    for (const dy of [4, 50, 99, 100, 140]) {
      prevented.push(env.touch('touchmove', [[200, 100 + dy]]).defaultPrevented);
      trace.push(env.indicator());
    }
    env.touch('touchend', [], { changed: [[200, 240]] });
    const out = { start_prevented: start.defaultPrevented, prevented, trace, on_release: env.indicator(), calls: r.calls.length };
    r.calls[0].resolve();
    await settle();
    out.after_refresh = env.indicator();
    return out;
  },

  async pull_below_threshold() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    pull(env, [30, 99]);
    const mid = env.indicator();
    env.touch('touchend', [], { changed: [[200, 199]] });
    await settle();
    return { calls: n, mid, after: env.indicator() };
  },

  async pull_back_up_before_release() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    pull(env, [60, 150, 20]);
    env.touch('touchend', [], { changed: [[200, 120]] });
    await settle();
    return { calls: n, after: env.indicator() };
  },

  async touchcancel_while_armed() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    pull(env, [60, 150]);
    const armed = env.indicator();
    env.touch('touchcancel', []);
    const after = env.indicator();
    env.touch('touchend', [], { changed: [[200, 250]] });
    await settle();
    return { armed, after, calls: n };
  },

  async scrolled_down() {
    const env = makeEnv({ displayStandalone: true, scrollY: 240 });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    const { moves } = pull(env, [40, 150]);
    env.touch('touchend', [], { changed: [[200, 250]] });
    await settle();
    return { prevented: moves.map(m => m.defaultPrevented), calls: n, indicator: env.indicator() };
  },

  async upward_swipe() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    const { moves } = pull(env, [-20, 150]);
    env.touch('touchend', [], { changed: [[200, 250]] });
    await settle();
    return { prevented: moves.map(m => m.defaultPrevented), calls: n, indicator: env.indicator() };
  },

  async horizontal_swipe() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    const { moves } = pull(env, [10, 40, 130], { dxs: [40, 120, 160] });
    env.touch('touchend', [], { changed: [[360, 230]] });
    await settle();
    return { prevented: moves.map(m => m.defaultPrevented), calls: n, indicator: env.indicator() };
  },

  async multi_touch() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    // Two fingers from the start (pinch): ignored.
    env.touch('touchstart', [[100, 100], [200, 100]]);
    const pinch = env.touch('touchmove', [[90, 160], [210, 160]]);
    // One finger pulling, then a second lands: the pull ends without refreshing.
    pull(env, [60, 150]);
    const armed = env.indicator();
    env.touch('touchstart', [[200, 250], [300, 250]]);
    const second = env.touch('touchmove', [[200, 260], [300, 260]]);
    env.touch('touchend', [], { changed: [[200, 260]] });
    await settle();
    return { pinch_prevented: pinch.defaultPrevented, armed, after_second_finger: env.indicator(), second_prevented: second.defaultPrevented, calls: n };
  },

  async zoomed_in() {
    const env = makeEnv({ displayStandalone: true, scale: 2 });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    const { moves } = pull(env, [60, 150]);
    env.touch('touchend', [], { changed: [[200, 250]] });
    await settle();
    return { prevented: moves.map(m => m.defaultPrevented), calls: n };
  },

  async inner_scroller() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    const box = env.doc.createElement('div'); env.doc.body.appendChild(box);
    const item = env.doc.createElement('p'); box.appendChild(item);
    box.scrollTop = 80;
    env.touch('touchstart', [[200, 100]], { target: item });
    const scrolled = env.touch('touchmove', [[200, 250]], { target: item });
    env.touch('touchend', [], { changed: [[200, 250]], target: item });
    box.scrollTop = 0;
    env.touch('touchstart', [[200, 100]], { target: item });
    const at_top = env.touch('touchmove', [[200, 250]], { target: item });
    env.touch('touchend', [], { changed: [[200, 250]], target: item });
    await settle();
    const field = env.doc.createElement('textarea'); env.doc.body.appendChild(field);
    env.touch('touchstart', [[200, 100]], { target: field });
    const in_field = env.touch('touchmove', [[200, 250]], { target: field });
    env.touch('touchend', [], { changed: [[200, 250]], target: field });
    await settle();
    return { scrolled_prevented: scrolled.defaultPrevented, at_top_prevented: at_top.defaultPrevented, field_prevented: in_field.defaultPrevented, calls: n };
  },

  async refresh_fails() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    const ctl = PwaRefresh.install(opts(env, { refresh: () => { n++; return n === 1 ? Promise.reject(new Error('offline')) : Promise.resolve(); } }));
    pull(env, [60, 150]);
    env.touch('touchend', [], { changed: [[200, 250]] });
    const spinning = env.indicator();
    await settle();
    const after = env.indicator();
    // A failed refresh doesn't count as a fresh load: the next resume tries again straight away.
    env.tick(61000); await ctl.refresh(); // establish a successful load ...
    const okAt = n;
    env.tick(1000); env.fire('document', 'visibilitychange'); await settle();
    return { spinning, after, calls_after_fail_then_ok: okAt, throttled_after_ok: n };
  },

  async failed_resume_retries() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.reject(new Error('offline')); }, initial: Promise.resolve() }));
    await settle();
    env.tick(61000); env.fire('document', 'visibilitychange'); await settle();
    env.tick(1000); env.fire('document', 'visibilitychange'); await settle();
    return { calls: n };
  },

  async reload_fallback() {
    const env = makeEnv({ displayStandalone: true });
    PwaRefresh.install(opts(env, {}));
    pull(env, [60, 150]);
    env.touch('touchend', [], { changed: [[200, 250]] });
    await settle();
    return { reloads: env.win.reloads, indicator: env.indicator() };
  },

  async hidden_mid_pull() {
    const env = makeEnv({ displayStandalone: true });
    let n = 0;
    PwaRefresh.install(opts(env, { refresh: () => { n++; return Promise.resolve(); } }));
    pull(env, [60, 150]);
    env.doc.visibilityState = 'hidden'; env.fire('document', 'visibilitychange');
    const after = env.indicator();
    env.touch('touchend', [], { changed: [[200, 250]] });
    await settle();
    return { after, calls: n };
  },
};

(async () => {
  const out = {};
  for (const [name, fn] of Object.entries(scenarios)) {
    try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e && e.stack || e) }; }
  }
  process.stdout.write(JSON.stringify(out));
})();
