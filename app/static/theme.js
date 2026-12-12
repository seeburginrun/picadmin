// Admin pages: apply the saved theme before first paint (load this in <head>, without defer),
// keep <meta name="color-scheme"> in step, follow other tabs, and wire [data-theme-choice] buttons.
// Stored: "dark" (classic), "neon" or "light"; nothing stored means follow the device.
(function () {
  'use strict';
  var root = document.documentElement, KEY = 'fb-theme', THEMES = ['dark', 'neon', 'light'];
  function saved() { try { return localStorage.getItem(KEY); } catch (e) { return null; } }
  function apply(t) {
    if (THEMES.indexOf(t) >= 0) root.setAttribute('data-theme', t); else root.removeAttribute('data-theme');
    var meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.content = t === 'light' ? 'light' : (t === 'dark' || t === 'neon') ? 'dark' : 'light dark';
  }
  function mark() {
    var t = root.getAttribute('data-theme') || 'system';
    document.querySelectorAll('[data-theme-choice]').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.getAttribute('data-theme-choice') === t));
    });
  }
  root.classList.add('js');
  apply(saved());
  document.addEventListener('DOMContentLoaded', mark);
  window.addEventListener('storage', function (ev) { if (ev.key === KEY || ev.key === null) { apply(saved()); mark(); } });
  document.addEventListener('click', function (ev) {
    var b = ev.target.closest ? ev.target.closest('[data-theme-choice]') : null;
    if (!b) return;
    var t = b.getAttribute('data-theme-choice');
    try { if (THEMES.indexOf(t) >= 0) localStorage.setItem(KEY, t); else localStorage.removeItem(KEY); }
    catch (e) { /* storage blocked: the choice lasts for this page only */ }
    apply(t);
    mark();
  });
})();
