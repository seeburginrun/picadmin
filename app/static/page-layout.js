// Picade page: Edit layout. Cards in #board can be reordered (drag by the handle, or the
// arrow buttons for keyboard and touch) and made wide. Saved on the Picade; a copy in this
// browser applies at once on the next load so the page doesn't jump.
(function () {
  'use strict';
  const board = document.getElementById('board');
  if (!board) return;
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
  const cards = () => [...board.children].filter(c => c.dataset.card);
  const title = c => (c.querySelector('h2') || {}).firstChild ? c.querySelector('h2').firstChild.textContent.trim() : c.dataset.card;
  const CACHE = 'picade-layout';
  const DEFAULT = { order: cards().map(c => c.dataset.card), wide: cards().filter(c => c.classList.contains('wide')).map(c => c.dataset.card) };
  const msg = t => { $('#layoutMsg').textContent = t; };
  const api = (method, url, body) => fetch(url, { method, credentials: 'same-origin', headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined })
    .then(r => r.json().catch(() => ({})).then(j => { if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status); return j; }));

  function current() {
    return { order: cards().map(c => c.dataset.card), wide: cards().filter(c => c.classList.contains('wide')).map(c => c.dataset.card) };
  }
  function apply(layout) {
    const l = layout || DEFAULT, byId = Object.fromEntries(cards().map(c => [c.dataset.card, c]));
    [...l.order, ...DEFAULT.order.filter(id => !l.order.includes(id))].forEach(id => { if (byId[id]) board.append(byId[id]); });
    cards().forEach(c => { c.classList.toggle('wide', l.wide.includes(c.dataset.card)); syncTools(c); });
  }
  function cache(layout) { try { layout ? localStorage.setItem(CACHE, JSON.stringify(layout)) : localStorage.removeItem(CACHE); } catch (e) { /* storage blocked */ } }
  function save(layout) {
    return api('POST', '/api/picade/page-layout', { layout }).then(() => { cache(layout); })
      .catch(e => msg('Not saved: ' + e.message));
  }

  // ── per-card tools (only shown while editing) ──
  function syncTools(c) {
    const t = c.querySelector('.card-tools'); if (!t) return;
    const i = cards().indexOf(c), n = cards().length;
    t.querySelector('.up').disabled = i === 0;
    t.querySelector('.down').disabled = i === n - 1;
    const w = t.querySelector('.width'), wide = c.classList.contains('wide');
    w.setAttribute('aria-pressed', String(wide)); w.textContent = wide ? 'Narrow' : 'Wide';
  }
  function addTools(c) {
    if (c.querySelector('.card-tools')) return;
    const name = title(c), t = document.createElement('div'); t.className = 'card-tools'; t.hidden = true;
    const mk = (cls, text, label) => { const b = document.createElement('button'); b.type = 'button'; b.className = 'sm ' + cls; b.textContent = text; b.setAttribute('aria-label', label); return b; };
    const drag = mk('drag', '⠿', `Drag ${name}`), up = mk('up', '↑', `Move ${name} up`), down = mk('down', '↓', `Move ${name} down`), width = mk('width', 'Wide', `${name}: span the full width`);
    t.append(drag, up, down, width);
    c.prepend(t);
    up.addEventListener('click', () => { const prev = c.previousElementSibling; if (prev) { board.insertBefore(c, prev); moved(c, up); } });
    down.addEventListener('click', () => { const next = c.nextElementSibling; if (next) { board.insertBefore(next, c); moved(c, down); } });
    width.addEventListener('click', () => { c.classList.toggle('wide'); syncTools(c); msg(`${name} is now ${c.classList.contains('wide') ? 'wide' : 'narrow'}.`); });
    // drag only from the handle, so text in the card can still be selected
    drag.addEventListener('pointerdown', () => { c.draggable = true; });
    c.addEventListener('dragstart', e => { c.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', c.dataset.card); });
    c.addEventListener('dragend', () => { c.draggable = false; c.classList.remove('dragging'); clearMarks(); cards().forEach(syncTools); });
  }
  function moved(c, btn) {
    cards().forEach(syncTools);
    const i = cards().indexOf(c) + 1;
    msg(`${title(c)} moved to position ${i} of ${cards().length}.`);
    if (btn.disabled) (btn.classList.contains('up') ? c.querySelector('.down') : c.querySelector('.up')).focus(); else btn.focus();
  }
  const clearMarks = () => cards().forEach(x => x.classList.remove('drop-before', 'drop-after'));
  board.addEventListener('dragover', e => {
    const dragging = board.querySelector('.dragging'), over = e.target.closest('[data-card]');
    if (!dragging || !over || over === dragging) return;
    e.preventDefault();
    const r = over.getBoundingClientRect(), before = e.clientY < r.top + r.height / 2;
    clearMarks(); over.classList.add(before ? 'drop-before' : 'drop-after');
  });
  board.addEventListener('drop', e => {
    const dragging = board.querySelector('.dragging'), over = e.target.closest('[data-card]');
    if (!dragging || !over || over === dragging) return;
    e.preventDefault();
    board.insertBefore(dragging, over.classList.contains('drop-before') ? over : over.nextElementSibling);
    clearMarks(); msg(`${title(dragging)} moved to position ${cards().indexOf(dragging) + 1} of ${cards().length}.`);
  });

  // ── edit mode ──
  let before = null;
  function setEditing(on) {
    board.classList.toggle('editing', on);
    $('#layoutBar').hidden = !on;
    $('#layoutEdit').setAttribute('aria-pressed', String(on));
    $('#layoutEdit').textContent = on ? 'Editing layout' : 'Edit layout';
    cards().forEach(c => { addTools(c); c.querySelector('.card-tools').hidden = !on; syncTools(c); });
    if (on) { before = current(); msg(''); $('#layoutDone').focus(); }
  }
  $('#layoutEdit').addEventListener('click', () => {
    if (board.classList.contains('editing')) { save(current()); setEditing(false); } else setEditing(true);
  });
  $('#layoutDone').addEventListener('click', () => { save(current()).then(() => { setEditing(false); $('#layoutEdit').focus(); }); });
  $('#layoutReset').addEventListener('click', () => { apply(DEFAULT); api('POST', '/api/picade/page-layout', { layout: null }).catch(() => {}); cache(null); msg('Back to the default layout.'); });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && board.classList.contains('editing')) { save(current()); setEditing(false); $('#layoutEdit').focus(); }
  });

  // ── load: the cached copy at once, then the Picade's saved layout ──
  try { const c = JSON.parse(localStorage.getItem(CACHE) || 'null'); if (c) apply(c); } catch (e) { /* ignore */ }
  api('GET', '/api/picade/page-layout').then(r => { apply(r.layout); cache(r.layout); }).catch(() => {});
})();
