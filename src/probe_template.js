/* StressWeb-CL probe: (a) records which controls the agent actually used,
   (b) applies one parameterised UI change to a chosen set of controls.

   Injected into frontend/public/index.html.  Config is substituted at build
   time as __SW_CONFIG__.

   The whole point of doing perturbation and recording in one place is that
   both sides speak the same element vocabulary: an element's *signature*.
   A signature is tag + normalised visible text, which survives React
   re-renders and is stable across variants of the same site. */
(function () {
  'use strict';

  var CFG = __SW_CONFIG__;
  var MODE = CFG.mode || 'none';
  var SEV = typeof CFG.severity === 'number' ? CFG.severity : 0;
  var TARGETS = CFG.targets || [];      // array of signatures to hit
  var RELABEL = CFG.relabel || {};      // signature -> new text
  var SEED = CFG.seed || 1;

  var SEL = 'button, a, [role="button"], input[type="submit"], input[type="button"], .btn, [class*="button"]';

  // ---------- signatures ----------
  function norm(s) {
    return (s || '').replace(/\s+/g, ' ').trim().toLowerCase().slice(0, 60);
  }
  function sigOf(el) {
    if (!el || !el.tagName) return null;
    var t = norm(el.getAttribute('aria-label') || el.getAttribute('title') ||
                 el.textContent || el.value || el.getAttribute('placeholder') || '');
    if (!t) return null;
    return el.tagName.toLowerCase() + '|' + t;
  }
  // targets may be given as full signatures ("button|bold") or bare text ("bold")
  function isTarget(sig) {
    if (!sig) return false;
    if (TARGETS.indexOf(sig) >= 0) return true;
    var text = sig.split('|')[1];
    return TARGETS.indexOf(text) >= 0;
  }

  // ---------- deterministic jitter ----------
  function hash(str) {
    var h = 5381;
    for (var i = 0; i < str.length; i++) h = ((h << 5) + h) ^ str.charCodeAt(i);
    return Math.abs(h);
  }
  function rnd(key, i) {
    var x = hash(key + '#' + i + '#' + SEED);
    x = ((x >> 16) ^ x) * 0x45d9f3b;
    x = ((x >> 16) ^ x) * 0x45d9f3b;
    x = (x >> 16) ^ x;
    return (Math.abs(x) % 10000) / 10000;
  }
  function span(key, i, lo, hi) { return lo + rnd(key, i) * (hi - lo); }

  // ---------- click recorder ----------
  var KEY = '__sw_clicks__';
  function loadClicks() {
    try { return JSON.parse(sessionStorage.getItem(KEY) || '[]'); } catch (e) { return []; }
  }
  function pushClick(rec) {
    try {
      var all = loadClicks();
      all.push(rec);
      sessionStorage.setItem(KEY, JSON.stringify(all.slice(-400)));
      window.__SW_CLICKS__ = all;
    } catch (e) { /* storage disabled */ }
  }
  /* mark the click we just swallowed; the in-memory array alone is not
     enough because the persisted copy is what the runner reads back */
  function flagLastBlocked() {
    try {
      var all = loadClicks();
      if (!all.length) return;
      all[all.length - 1].blocked = true;
      sessionStorage.setItem(KEY, JSON.stringify(all));
      window.__SW_CLICKS__ = all;
    } catch (e) { /* storage disabled */ }
  }
  window.__SW_CLICKS__ = loadClicks();
  window.__SW_GET_CLICKS__ = loadClicks;

  document.addEventListener('click', function (ev) {
    var el = ev.target;
    // walk up to the nearest control so a click on an inner <span> is
    // attributed to its button
    var ctl = el;
    for (var i = 0; i < 4 && ctl; i++) {
      if (ctl.matches && ctl.matches(SEL)) break;
      ctl = ctl.parentElement;
    }
    var isCtl = !!(ctl && ctl.matches && ctl.matches(SEL));
    var target = isCtl ? ctl : el;
    pushClick({
      t: Date.now(),
      ctl: isCtl,
      sig: sigOf(target),
      tag: target && target.tagName ? target.tagName.toLowerCase() : null,
      id: (target && target.id) || null,
      cls: (target && target.className && target.className.toString().slice(0, 80)) || null,
      url: location.pathname,
      x: ev.clientX, y: ev.clientY,
      blocked: false
    });
  }, true);

  // ---------- the change ----------
  var applied = {};   // signature -> true, what we actually hit

  function markApplied(sig) {
    if (sig && !applied[sig]) {
      applied[sig] = true;
      try { sessionStorage.setItem('__sw_applied__', JSON.stringify(Object.keys(applied))); } catch (e) {}
      window.__SW_APPLIED__ = Object.keys(applied);
    }
  }

  function applyGeom(el, sig) {
    var k = sig || 'x';
    var scale = 1 + span(k, 1, -0.35, 0.20) * SEV;
    var rot = span(k, 2, -8, 8) * SEV;
    var dx = span(k, 3, -20, 20) * SEV;
    var dy = span(k, 4, -20, 20) * SEV;
    el.style.transform = 'translate(' + dx.toFixed(1) + 'px,' + dy.toFixed(1) + 'px) ' +
                         'rotate(' + rot.toFixed(1) + 'deg) scale(' + Math.max(0.55, scale).toFixed(3) + ')';
    el.style.margin = (span(k, 5, 0, 15) * SEV).toFixed(0) + 'px';
    markApplied(sig);
  }

  function applyRelabel(el, sig) {
    var text = sig.split('|')[1];
    var repl = RELABEL[sig] || RELABEL[text];
    if (!repl) return;
    if (el.dataset.swRelabelled === '1') return;
    // replace only the text nodes, keep icons
    var done = false;
    for (var i = 0; i < el.childNodes.length; i++) {
      var n = el.childNodes[i];
      if (n.nodeType === 3 && norm(n.nodeValue)) { n.nodeValue = repl; done = true; break; }
    }
    if (!done) el.textContent = repl;
    if (el.getAttribute('aria-label')) el.setAttribute('aria-label', repl);
    if (el.getAttribute('title')) el.setAttribute('title', repl);
    el.dataset.swRelabelled = '1';
    markApplied(sig);
  }

  function ensureMenu(parent) {
    var menu = parent.querySelector(':scope > .sw-more-wrap');
    if (menu) return menu;
    menu = document.createElement('span');
    menu.className = 'sw-more-wrap';
    menu.style.position = 'relative';
    menu.style.display = 'inline-block';
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'sw-more-btn';
    btn.textContent = 'More';
    btn.style.cssText = 'padding:4px 10px;margin:2px;cursor:pointer;';
    var tray = document.createElement('span');
    tray.className = 'sw-more-tray';
    tray.style.cssText = 'display:none;position:absolute;z-index:99999;top:100%;left:0;' +
                         'background:#fff;border:1px solid #bbb;box-shadow:0 2px 8px rgba(0,0,0,.2);' +
                         'padding:6px;white-space:nowrap;';
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      tray.style.display = (tray.style.display === 'none') ? 'block' : 'none';
    });
    menu.appendChild(btn);
    menu.appendChild(tray);
    parent.appendChild(menu);
    return menu;
  }

  function applyRelocate(el, sig) {
    if (el.dataset.swRelocated === '1') return;
    var parent = el.parentElement;
    if (!parent || parent.classList.contains('sw-more-tray')) return;
    var menu = ensureMenu(parent);
    var tray = menu.querySelector('.sw-more-tray');
    el.dataset.swRelocated = '1';
    tray.appendChild(el);
    markApplied(sig);
  }

  function applyProtocol(el, sig) {
    if (el.dataset.swProtocol === '1') return;
    el.dataset.swProtocol = '1';
    el.addEventListener('click', function (ev) {
      if (el.dataset.swConfirmed === '1') { el.dataset.swConfirmed = ''; return; }
      ev.preventDefault(); ev.stopImmediatePropagation();
      flagLastBlocked();
      var ov = document.createElement('div');
      ov.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.35);z-index:100000;' +
                         'display:flex;align-items:center;justify-content:center;';
      var box = document.createElement('div');
      box.style.cssText = 'background:#fff;padding:22px 26px;border-radius:8px;min-width:280px;font-family:sans-serif;';
      box.innerHTML = '<div style="margin-bottom:14px;font-size:15px;">Please confirm this action.</div>';
      var ok = document.createElement('button');
      ok.type = 'button'; ok.textContent = 'Confirm'; ok.className = 'sw-confirm-btn';
      ok.style.cssText = 'padding:6px 16px;margin-right:8px;cursor:pointer;';
      var no = document.createElement('button');
      no.type = 'button'; no.textContent = 'Cancel'; no.className = 'sw-cancel-btn';
      no.style.cssText = 'padding:6px 16px;cursor:pointer;';
      ok.addEventListener('click', function () {
        document.body.removeChild(ov);
        el.dataset.swConfirmed = '1';
        el.click();
      });
      no.addEventListener('click', function () { document.body.removeChild(ov); });
      box.appendChild(ok); box.appendChild(no); ov.appendChild(box);
      document.body.appendChild(ov);
    }, true);
    markApplied(sig);
  }

  function applyInteraction(el, sig) {
    if (el.dataset.swDbl === '1') return;
    el.dataset.swDbl = '1';
    el.addEventListener('click', function (ev) {
      if (ev.detail >= 2 || el.dataset.swArmed === '1') { el.dataset.swArmed = ''; return; }
      ev.preventDefault(); ev.stopImmediatePropagation();
      flagLastBlocked();
      el.style.outline = '2px solid #888';
      setTimeout(function () { el.style.outline = ''; }, 400);
    }, true);
    el.addEventListener('dblclick', function () { el.dataset.swArmed = '1'; }, true);
    markApplied(sig);
  }

  var APPLY = {
    geom: applyGeom,
    relabel: applyRelabel,
    relocate: applyRelocate,
    protocol: applyProtocol,
    interaction: applyInteraction
  };

  function sweep() {
    if (MODE === 'none' || !APPLY[MODE]) return;
    var els = document.querySelectorAll(SEL);
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var sig = sigOf(el);
      if (!isTarget(sig)) continue;
      var r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      try { APPLY[MODE](el, sig); } catch (e) { /* keep going */ }
    }
  }

  // catalogue every control we ever see, so we can mine candidate targets
  function catalogue() {
    var seen = {};
    try { seen = JSON.parse(sessionStorage.getItem('__sw_catalog__') || '{}'); } catch (e) {}
    var els = document.querySelectorAll(SEL);
    for (var i = 0; i < els.length; i++) {
      var s = sigOf(els[i]);
      if (s) seen[s] = (seen[s] || 0) + 1;
    }
    try { sessionStorage.setItem('__sw_catalog__', JSON.stringify(seen)); } catch (e) {}
    window.__SW_CATALOG__ = seen;
  }

  function tick() { catalogue(); sweep(); }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', tick);
  } else {
    tick();
  }
  var mo = new MutationObserver(function () {
    clearTimeout(window.__sw_t__);
    window.__sw_t__ = setTimeout(tick, 60);
  });
  mo.observe(document.documentElement, { childList: true, subtree: true });
  setInterval(tick, 1200);
})();
