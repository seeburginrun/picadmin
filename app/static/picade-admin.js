(function () {
  'use strict';
  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  const api = (method, url, body) => fetch(url, {
    method, credentials: 'same-origin',
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  }).then(r => r.json().catch(() => ({})).then(j => { if (!r.ok) throw new Error(j.error || j.output || 'HTTP ' + r.status); return j; }));
  const fmtBytes = n => { const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return n.toFixed(n >= 10 || i === 0 ? 0 : 1) + ' ' + u[i]; };
  const fmtDur = s => { s = Math.floor(s); const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`; };
  const logEl = $('#log');
  const log = t => { logEl.textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) + '  ' + t; };

  // a button that acts on the second press, within 4 seconds
  function twice(btn, ask, act) {
    const label = btn.textContent; let to;
    const reset = () => { clearTimeout(to); btn.classList.remove('armed'); btn.textContent = label; };
    btn.addEventListener('click', () => {
      if (btn.classList.contains('armed')) { reset(); act(); return; }
      btn.classList.add('armed'); btn.textContent = ask; to = setTimeout(reset, 4000);
    });
  }

  // ── ROMs ──
  let systems = [];
  const sysSel = $('#sysSel');
  function renderSystems(list) {
    systems = list;
    const keep = sysSel.value || localStorage.getItem('picade-sys') || '';
    sysSel.replaceChildren(...list.map(s => new Option(`${s.system} (${s.count})`, s.system)));
    if (list.some(s => s.system === keep)) sysSel.value = keep;
    else if (list.length) sysSel.value = list.reduce((a, s) => (s.count > a.count ? s : a)).system;   // the biggest collection
    const total = list.reduce((a, s) => a + s.count, 0), bytes = list.reduce((a, s) => a + s.bytes, 0);
    $('#romTotal').textContent = `${total} in ${list.length} systems · ${fmtBytes(bytes)}`;
    $('#upSys').textContent = sysSel.value || '…';
  }
  function loadRoms() {
    const sys = sysSel.value; if (!sys) return Promise.resolve();
    try { localStorage.setItem('picade-sys', sys); } catch (e) { /* storage blocked */ }
    $('#upSys').textContent = sys;
    $('#sysIcon').replaceChildren(PixelIcons.svg(sys, 32));
    const url = encodeURIComponent(sys);
    return Promise.all([api('GET', '/api/picade/roms/' + url), api('GET', '/api/picade/marks/' + url).catch(e => { log(e.message); return { marks: null }; })]).then(([r, m]) => {
      if (sysSel.value !== sys) return;                          // another system was picked meanwhile
      marks = m.marks; changes = {}; renderMarkBar();
      const ul = $('#romList'); ul.replaceChildren();
      if (!r.files.length) { const li = document.createElement('li'); li.innerHTML = '<span class="idx">–</span><div class="t"><b>No ROMs yet</b><div>Add some with the form above.</div></div>'; ul.append(li); return; }
      r.files.forEach((f, i) => {
        const li = document.createElement('li');
        const idx = document.createElement('span'); idx.className = 'idx'; idx.textContent = i + 1;
        const t = document.createElement('div'); t.className = 't';
        const b = document.createElement('b'); b.textContent = f.name;
        const d = document.createElement('div'); d.textContent = `${fmtBytes(f.bytes)} · added ${new Date(f.modified * 1000).toLocaleDateString()}`;
        t.append(b, d);
        const meta = document.createElement('div'); meta.className = 'meta';
        if (marks) meta.append(markBox(f.name, 'favorite', 'Favourite'), markBox(f.name, 'kidgame', 'Kids'));
        const del = document.createElement('button'); del.className = 'danger sm'; del.textContent = 'Delete';
        del.setAttribute('aria-label', `Delete ${f.name}`);
        twice(del, 'Confirm delete?', () => api('DELETE', `/api/picade/roms/${encodeURIComponent(sys)}/${encodeURIComponent(f.name)}`)
          .then(() => { log(`Moved ${f.name} to the recycle bin`); refreshRoms(); }).catch(e => log('Delete failed: ' + e.message)));
        meta.append(del);
        li.append(idx, t, meta);
        ul.append(li);
      });
    });
  }
  // favourites and children's games: tick several, then save them in one go, because EmulationStation restarts
  let marks = null, changes = {};
  function markBox(name, tag, text) {
    const lab = document.createElement('label'), cb = document.createElement('input'), was = !!(marks[name] || {})[tag];
    lab.className = 'check'; cb.type = 'checkbox'; cb.checked = was;
    cb.setAttribute('aria-label', `${text}: ${name}`);
    cb.addEventListener('change', () => {
      const c = changes[name] || (changes[name] = {});
      if (cb.checked === was) delete c[tag]; else c[tag] = cb.checked;
      if (!Object.keys(c).length) delete changes[name];
      renderMarkBar();
    });
    lab.append(cb, ' ' + text); return lab;
  }
  function renderMarkBar() {
    const n = Object.keys(changes).length;
    $('#markBar').hidden = !n;
    $('#markMsg').textContent = `${n} ${n === 1 ? 'game' : 'games'} changed. Saving restarts EmulationStation.`;
  }
  $('#markUndo').addEventListener('click', loadRoms);
  $('#markSave').addEventListener('click', () => {
    const b = $('#markSave'); b.setAttribute('aria-busy', 'true');
    api('POST', '/api/picade/marks/' + encodeURIComponent(sysSel.value), { changes })
      .then(r => { log(`Saved marks on ${r.saved} game(s)`); loadRoms(); loadKids(); })
      .catch(e => { $('#markMsg').textContent = 'Not saved: ' + e.message; }).finally(() => b.removeAttribute('aria-busy'));
  });

  // ── every system: search and duplicates ──
  function row(first, title, sub, end) {
    const li = document.createElement('li'), idx = document.createElement('span'), t = document.createElement('div'), b = document.createElement('b'), d = document.createElement('div');
    idx.className = 'idx icon'; t.className = 't';
    if (first instanceof Node) idx.append(first); else idx.textContent = first;
    b.textContent = title; d.textContent = sub; t.append(b, d); li.append(idx, t);
    if (end) { const m = document.createElement('div'), k = document.createElement('span'); m.className = 'meta'; k.className = 'kind'; k.textContent = end; m.append(k); li.append(m); }
    return li;
  }
  function showFound(rows, text, bad) {
    $('#findList').replaceChildren(...rows); $('#findList').hidden = !rows.length;
    const m = $('#findMsg'); m.className = 'msgline' + (bad ? ' err' : ''); m.textContent = text;
  }
  const found = (f, end) => row(PixelIcons.svg(f.system, 20), f.name, `${f.system} · ${fmtBytes(f.bytes)}`, end);
  $('#findForm').addEventListener('submit', e => {
    e.preventDefault();
    api('GET', '/api/picade/roms-search?q=' + encodeURIComponent($('#findQ').value))
      .then(r => showFound(r.found.map(f => found(f)), r.total ? `${r.total} found${r.total > r.found.length ? `, the first ${r.found.length} shown` : ''}.` : 'Nothing found.'))
      .catch(err => showFound([], err.message, true));
  });
  $('#dupBtn').addEventListener('click', e => {
    const b = e.currentTarget; b.setAttribute('aria-busy', 'true');
    api('GET', '/api/picade/roms-duplicates').then(r => {
      const rows = [...r.same.flatMap((g, i) => g.map(f => found(f, `Same file ${i + 1}`))), ...r.versions.flatMap((g, i) => g.map(f => found(f, `Same game ${i + 1}`)))];
      showFound(rows, rows.length ? `Files there more than once: ${r.same.length}. Games with several versions: ${r.versions.length}. Arcade systems often share files on purpose. Delete what you don't want from its system's list above.` : 'No duplicates.');
    }).catch(err => showFound([], err.message, true)).finally(() => b.removeAttribute('aria-busy'));
  });

  // ── recycle bin ──
  function binSay(text, ok) { const m = $('#binMsg'); m.className = 'msgline ' + (ok ? 'ok' : 'err'); m.textContent = text; }
  function loadBin() {
    return api('GET', '/api/picade/bin').then(r => {
      $('#bin').hidden = !r.files.length;
      $('#binInfo').textContent = `${r.files.length} ${r.files.length === 1 ? 'file' : 'files'}, ${fmtBytes(r.files.reduce((a, f) => a + f.bytes, 0))}. Kept for ${r.days} days, up to ${fmtBytes(r.limit)}, then the oldest go for good.`;
      $('#binList').replaceChildren(...r.files.map(f => {
        const li = found(f), m = document.createElement('div'), b = document.createElement('button');
        li.querySelector('.t div').textContent += ` · deleted ${new Date(f.deleted * 1000).toLocaleDateString()}`;
        m.className = 'meta'; b.type = 'button'; b.className = 'sm'; b.textContent = 'Put back'; b.setAttribute('aria-label', `Put back ${f.name}`);
        b.addEventListener('click', () => api('POST', `/api/picade/bin/${encodeURIComponent(f.system)}/${encodeURIComponent(f.id)}`)
          .then(() => { binSay('', true); log(`Put back ${f.name}`); refreshRoms(); }).catch(e => binSay(e.message)));
        m.append(b); li.append(m); return li;
      }));
    }).catch(e => log('Recycle bin: ' + e.message));
  }
  twice($('#binEmpty'), 'Delete all for good?', () => api('DELETE', '/api/picade/bin')
    .then(r => { log(`Recycle bin emptied: ${r.deleted} deleted for good`); loadBin(); }).catch(e => binSay(e.message)));

  // ── kids' mode, bedtime, saves, BIOS files and play counts ──
  const say = (id, text, ok) => { const m = $(id); m.className = 'msgline ' + (ok ? 'ok' : 'err'); m.textContent = text; };
  function renderBed(b) {
    $('#bedStop').hidden = b.left == null;
    if (b.left != null) say('#bedMsg', b.left > 90 ? `${Math.round(b.left / 60)} minutes left.` : `${b.left} seconds left.`, true);
    else if (b.result) say('#bedMsg', b.result, true);
  }
  function loadKids() {
    return api('GET', '/api/picade/kids').then(k => {
      const b = $('#kidsBtn'); b.setAttribute('aria-pressed', String(k.on)); b.textContent = k.on ? "Turn kids' mode off" : "Turn kids' mode on";
      $('#kidsState').textContent = `${k.on ? "kids' mode on · " : ''}${k.games} ${k.games === 1 ? 'game' : 'games'} for kids`;
      renderBed(k.bedtime);
    }).catch(e => log('Kids: ' + e.message));
  }
  $('#kidsBtn').addEventListener('click', e => {
    const b = e.currentTarget, on = b.getAttribute('aria-pressed') !== 'true'; b.setAttribute('aria-busy', 'true');
    api('POST', '/api/picade/kids', { on }).then(() => { say('#kidsMsg', on ? "Kids' mode is on." : "Kids' mode is off.", true); return loadKids(); })
      .catch(err => say('#kidsMsg', err.message)).finally(() => b.removeAttribute('aria-busy'));
  });
  const bed = minutes => api('POST', '/api/picade/bedtime', { minutes, screen_off: $('#bedOff').checked })
    .then(r => { if (!minutes) say('#bedMsg', 'Timer cancelled.', true); renderBed(r.bedtime); }).catch(err => say('#bedMsg', err.message));
  $('#bedForm').addEventListener('submit', e => { e.preventDefault(); bed(+$('#bedMin').value); });
  $('#bedStop').addEventListener('click', () => bed(0));
  $('#savesForm').addEventListener('submit', e => {
    e.preventDefault();
    const b = $('#savesBtn'), fd = new FormData(); fd.append('file', $('#savesFile').files[0]); b.setAttribute('aria-busy', 'true');
    fetch('/api/picade/saves' + ($('#savesReplace').checked ? '?replace=1' : ''), { method: 'POST', body: fd, credentials: 'same-origin' })
      .then(r => r.json().then(j => { if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status); return j; }))
      .then(r => { say('#savesMsg', `${r.restored} put back.` + (r.kept ? ` ${r.kept} already there, so they stayed as they were.` : ''), true); $('#savesFile').value = ''; loadStatus(); })
      .catch(err => say('#savesMsg', err.message)).finally(() => b.removeAttribute('aria-busy'));
  });
  function loadBios() {
    return api('GET', '/api/picade/bios').then(r => {
      $('#biosDir').textContent = r.folder;
      const word = { ok: 'right', found: 'found (not checked)', wrong: 'wrong file', missing: 'missing' };
      $('#biosList').replaceChildren(...(r.systems.length ? r.systems.map(s => row(PixelIcons.svg(s.system, 20), s.system, s.files.map(f => `${f.name}: ${word[f.state]}`).join(' · ') + (s.ready ? '' : ` (${s.need})`), s.ready ? 'Ready' : 'Not ready'))
        : [row('–', 'Nothing to check', 'None of the systems you have games for is on the list.')]));
    }).catch(e => log('BIOS: ' + e.message));
  }
  function loadPlayed() {
    return api('GET', '/api/picade/played').then(r => $('#playedList').replaceChildren(...(r.games.length
      ? r.games.map((g, i) => row(i + 1, g.name, g.system + (g.last ? ` · last played ${new Date(g.last + 'T12:00').toLocaleDateString()}` : ''), `${g.count}×`))
      : [row('–', 'Nothing yet', 'Play a game, then restart EmulationStation.')]))).catch(e => log('Most played: ' + e.message));
  }

  // filter the shown system's list as you type (the list itself scrolls inside the card)
  $('#romFilter').addEventListener('input', () => {
    const q = $('#romFilter').value.trim().toLowerCase();
    $$('#romList li').forEach(li => { li.hidden = !!q && !li.textContent.toLowerCase().includes(q); });
  });
  function refreshRoms() { return api('GET', '/api/picade/roms').then(r => { renderSystems(r.systems); loadBin(); return loadRoms(); }); }
  sysSel.addEventListener('change', () => { $('#romFilter').value = ''; loadRoms(); });

  $('#upForm').addEventListener('submit', e => {
    e.preventDefault();
    const files = $('#upFiles').files, sys = sysSel.value, msg = $('#upMsg'), btn = $('#upBtn');
    if (!files.length || !sys) return;
    const fd = new FormData(); [...files].forEach(f => fd.append('files', f));
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `/api/picade/roms/${encodeURIComponent(sys)}${$('#upReplace').checked ? '?replace=1' : ''}`);
    btn.setAttribute('aria-busy', 'true');
    msg.className = 'msgline'; msg.textContent = 'Uploading…';
    xhr.upload.onprogress = ev => { if (ev.lengthComputable) msg.textContent = `Uploading… ${Math.round(ev.loaded / ev.total * 100)}%`; };
    xhr.onload = () => {
      btn.removeAttribute('aria-busy');
      let r = {}; try { r = JSON.parse(xhr.responseText); } catch (err) { /* not JSON */ }
      if (xhr.status !== 200) { msg.className = 'msgline err'; msg.textContent = 'Upload failed: ' + (r.error || 'HTTP ' + xhr.status); return; }
      const skipped = (r.skipped || []).map(s => `${s.name} (${s.why})`).join(', ');
      msg.className = 'msgline ' + (r.saved.length ? 'ok' : 'err');
      msg.textContent = `${r.saved.length} added to ${sys}.` + (skipped ? ` Skipped: ${skipped}.` : '') + (r.saved.length ? ' Restart EmulationStation to see them.' : '');
      $('#upFiles').value = ''; refreshRoms();
    };
    xhr.onerror = () => { btn.removeAttribute('aria-busy'); msg.className = 'msgline err'; msg.textContent = 'Upload failed: network error'; };
    xhr.send(fd);
  });

  // ── sound ──
  const vol = $('#vol'), volOut = $('#volOut'), muteBtn = $('#muteBtn');
  function renderVolume(v) {
    vol.value = v.volume; volOut.textContent = v.volume + '%';
    muteBtn.setAttribute('aria-pressed', String(v.muted)); muteBtn.textContent = v.muted ? 'Unmute' : 'Mute';
    const p = $('#volState'); p.hidden = false; p.className = 'pill' + (v.muted ? ' bad' : '');
    p.textContent = v.muted ? 'Muted' : `Volume ${v.volume}%`;
  }
  let volTimer;
  vol.addEventListener('input', () => {
    volOut.textContent = vol.value + '%';
    clearTimeout(volTimer);
    volTimer = setTimeout(() => api('POST', '/api/picade/volume', { volume: +vol.value }).then(renderVolume).catch(e => log('Volume: ' + e.message)), 150);
  });
  muteBtn.addEventListener('click', () => api('POST', '/api/picade/volume', { muted: muteBtn.getAttribute('aria-pressed') !== 'true' })
    .then(renderVolume).catch(e => log('Mute: ' + e.message)));

  // ── status ──
  function stat(k, v, s, pct) {
    const d = document.createElement('div'); d.className = 'stat';
    d.innerHTML = '<span class="k"></span><span class="v"></span><span class="s"></span>';
    d.querySelector('.k').textContent = k; d.querySelector('.v').textContent = v; d.querySelector('.s').textContent = s || '';
    if (pct != null) { const b = document.createElement('div'); b.className = 'bar'; const i = document.createElement('i'); i.style.width = Math.max(0, Math.min(100, pct)) + '%'; b.append(i); d.append(b); }
    return d;
  }
  let sys = null, pic = null;
  function renderStatus() {
    if (!sys || !pic) return;
    $('#host').textContent = `${sys.hostname}.local · ${sys.ip}`;
    $('#ver').textContent = 'v' + sys.app_version;
    const es = $('#esState'); es.className = 'pill ' + (pic.es_running ? 'ok' : 'bad');
    es.textContent = pic.es_running ? 'EmulationStation running' : 'EmulationStation stopped';
    $('#esRestart').disabled = !pic.es_running;
    const thr = sys.throttled === 'throttled=0x0' ? 'OK' : (sys.throttled === 'n/a' ? 'n/a' : sys.throttled.replace('throttled=', ''));
    const saves = pic.saves.count;
    $('#savesCount').textContent = `${saves} ${saves === 1 ? 'file' : 'files'}`;
    $('#stats').replaceChildren(
      stat('CPU temp', sys.cpu_temp != null ? sys.cpu_temp + '°C' : '?', 'Load ' + sys.load[0].toFixed(2), sys.cpu_temp),
      stat('Disk', fmtBytes(sys.disk_used), 'of ' + fmtBytes(sys.disk_total), sys.disk_used / sys.disk_total * 100),
      stat('Saves', String(saves), saves ? 'in ~/RetroPie/saves' : 'none yet'),
      stat('Uptime', fmtDur(sys.uptime), sys.model.replace('Raspberry Pi ', 'Pi ')),
      stat('Power', thr, thr === 'OK' ? 'No under-voltage' : thr === 'n/a' ? 'Not available' : 'Under-voltage seen: check the supply'),
      stat('RetroPie-Setup', pic.retropie_setup || '?', 'last updated'),
    );
    const u = pic.update;
    if (u.state === 'working') log(`${u.what === 'os' ? 'OS' : 'Emulator'} update: ${u.step}…`);
    else if (u.state === 'failed') log(`Update not started: ${u.error}`);
    $$('[data-update]').forEach(b => { b.disabled = u.state === 'working'; });
    $('#updNote').textContent = pic.backup_first
      ? 'Each update makes a lite backup in Pi backups first, then runs in the background; follow it in the update log below.'
      : 'Each update runs in the background; follow it in the update log below.';
  }
  function loadStatus() {
    return Promise.all([api('GET', '/api/status'), api('GET', '/api/picade/status')])
      .then(([s, p]) => { sys = s; pic = p; renderStatus(); renderVolume(p); })
      .catch(e => { const es = $('#esState'); es.className = 'pill bad'; es.textContent = 'Cannot reach the Picade'; log(e.message); });
  }

  $('#esRestart').addEventListener('click', () => api('POST', '/api/picade/es-restart').then(r => { log(r.output); setTimeout(loadStatus, 4000); }).catch(e => log(e.message)));

  // ── updates and maintenance ──
  $$('[data-update]').forEach(b => b.addEventListener('click', () => {
    b.setAttribute('aria-busy', 'true');
    api('POST', '/api/picade/update', { what: b.dataset.update })
      .then(() => { log('Update starting…'); $('#logUnit').value = 'update'; })
      .catch(e => log(e.message)).finally(() => { b.removeAttribute('aria-busy'); setTimeout(loadStatus, 1500); });
  }));
  $$('[data-act]').forEach(b => {
    const orig = b.textContent; let to;
    b.addEventListener('click', () => {
      if (b.dataset.confirm && !b.classList.contains('armed')) {
        b.classList.add('armed'); b.textContent = `Confirm ${orig.toLowerCase()}?`;
        to = setTimeout(() => { b.classList.remove('armed'); b.textContent = orig; }, 4000); return;
      }
      clearTimeout(to); b.classList.remove('armed'); b.textContent = orig;
      log(orig + '…');
      api('POST', '/api/action', { action: b.dataset.act }).then(r => log(r.output || 'Done')).catch(e => log('Failed: ' + e.message));
    });
  });
  $('#logBtn').addEventListener('click', () => api('GET', '/api/logs?unit=' + $('#logUnit').value)
    .then(r => { logEl.textContent = (r.text || '(empty)').split('\n').slice(-40).join('\n'); logEl.scrollTop = 1e9; }).catch(e => log(e.message)));

  // ── buttons ──
  let btnLabels = {};
  function loadButtons() {
    return api('GET', '/api/picade/buttons').then(r => {
      btnLabels = Object.fromEntries(r.buttons.map(b => [b.id, b.label]));
      $('#btnGrid').replaceChildren(...r.functions.map(f => {
        const wrap = document.createElement('div'); wrap.className = 'field';
        const lab = document.createElement('label'); lab.htmlFor = 'btn-' + f.id; lab.textContent = f.label;
        const sel = document.createElement('select'); sel.id = 'btn-' + f.id; sel.dataset.func = f.id;
        sel.append(new Option('(not set)', ''), ...r.buttons.map(b => new Option(b.label, b.id, false, b.id === f.button)));
        if (!f.button) sel.value = '';
        sel.addEventListener('change', markDupes);
        wrap.append(lab, sel); return wrap;
      }));
      const name = id => btnLabels[id] || 'not set', hk = name(r.hotkey);
      $('#btnCombos').textContent = `Hotkey: hold ${hk} with ${name(r.combos.quit)} to quit a game, ${name(r.combos.menu)} for the RetroArch menu, ${name(r.combos.save)} to save and ${name(r.combos.load)} to load a state.`;
      markDupes();
      loadLayout();
    }).catch(e => log('Buttons: ' + e.message));
  }
  function markDupes() {
    if (typeof renderCab === 'function' && slots.length) renderCab();
    const sels = $$('#btnGrid select'), counts = {};
    sels.forEach(s => { if (s.value) counts[s.value] = (counts[s.value] || 0) + 1; });
    let any = false;
    sels.forEach(s => { const d = s.value && counts[s.value] > 1; s.setAttribute('aria-invalid', d ? 'true' : 'false'); any = any || d || !s.value; });
    $('#btnSave').disabled = any;
    const m = $('#btnMsg');
    if (any) { m.className = 'msgline err'; m.textContent = 'Give every job its own button.'; } else if (m.classList.contains('err')) { m.textContent = ''; }
  }
  $('#btnForm').addEventListener('submit', e => {
    e.preventDefault();
    const map = Object.fromEntries($$('#btnGrid select').map(s => [s.dataset.func, s.value]));
    const btn = $('#btnSave'), m = $('#btnMsg'); btn.setAttribute('aria-busy', 'true');
    api('POST', '/api/picade/buttons', { map })
      .then(() => { m.className = 'msgline ok'; m.textContent = 'Saved. Restart EmulationStation to use them in the menus.'; loadButtons(); })
      .catch(err => { m.className = 'msgline err'; m.textContent = err.message; })
      .finally(() => btn.removeAttribute('aria-busy'));
  });
  loadButtons();

  // ── cabinet drawing: labels from the learned layout ──
  let layout = {}, slots = [], learner = null;
  const shortName = id => ({ enter: 'Ent', escape: 'Esc', coin: 'Coin', start: 'Start' }[id] || (btnLabels[id] || '').replace('Button ', 'B'));
  function renderCab() {
    const jobsOf = id => $$('#btnGrid select').filter(s => s.value === id).map(s => s.dataset.func.toUpperCase());
    $$('.slot').forEach(g => {
      const id = layout[g.dataset.slot], t = g.querySelector('text');
      t.textContent = id ? [shortName(id), ...jobsOf(id)].join(' · ') : '?';
    });
    $('#cabNote').textContent = Object.keys(layout).length
      ? 'Labels show each button\'s input and its jobs.'
      : 'Learn the layout to label each button with your wiring.';
  }
  function loadLayout() {
    return api('GET', '/api/picade/buttons/layout').then(r => { slots = r.slots; layout = r.layout; renderCab(); }).catch(() => {});
  }
  function learn() {
    const found = {}; let i = 0;
    const msg = $('#learnMsg'), skip = $('#learnSkip'), cancel = $('#learnCancel'), start = $('#learnBtn');
    const finish = save => {
      learner = null; skip.hidden = cancel.hidden = true; start.disabled = false;
      $$('.slot').forEach(g => g.classList.remove('asking'));
      if (!save) { msg.className = 'msgline'; msg.textContent = 'Cancelled; the old layout is kept.'; return; }
      api('POST', '/api/picade/buttons/layout', { layout: found })
        .then(() => { msg.className = 'msgline ok'; msg.textContent = `Layout saved (${Object.keys(found).length} buttons).`; loadLayout(); })
        .catch(e => { msg.className = 'msgline err'; msg.textContent = e.message; });
    };
    const ask = () => {
      $$('.slot').forEach(g => g.classList.toggle('asking', slots[i] && g.dataset.slot === slots[i].id));
      if (i >= slots.length) { finish(true); return; }
      msg.className = 'msgline'; msg.textContent = `${i + 1} of ${slots.length}: press the ${slots[i].ask}.`;
    };
    learner = press => {
      if (!(press.id in btnLabels)) return;                       // joystick or power: ignore
      if (Object.values(found).includes(press.id)) { msg.className = 'msgline err'; msg.textContent = `That one was already used; press the ${slots[i].ask}.`; return; }
      found[slots[i].id] = press.id; i++; ask();
    };
    skip.onclick = () => { i++; ask(); };
    cancel.onclick = () => finish(false);
    skip.hidden = cancel.hidden = false; start.disabled = true;
    ask();
  }
  $('#learnBtn').addEventListener('click', learn);

  // ── live presses: name the button just pressed and point at the jobs it does ──
  let pressSeq = null, pressTimer;
  function pollPresses() {
    if (document.visibilityState !== 'visible') return;
    api('GET', '/api/picade/buttons/live' + (pressSeq == null ? '' : '?after=' + pressSeq)).then(r => {
      if (!r.watching) { $('#pressed').textContent = 'button reader not available'; return; }
      const first = pressSeq == null; pressSeq = r.seq;
      const last = r.presses[r.presses.length - 1];
      if (first || !last) return;
      if (learner) { learner(last); return; }
      $$('.slot').forEach(g => g.classList.toggle('lit', layout[g.dataset.slot] === last.id));
      setTimeout(() => $$('.slot').forEach(g => g.classList.remove('lit')), 3000);
      const jobs = $$('#btnGrid select').filter(s => s.value === last.id).map(s => s.dataset.func.toUpperCase());
      const pill = $('#pressed'); pill.className = 'pill play';
      pill.textContent = last.label + (jobs.length ? ` · ${jobs.join(', ')}` : '');
      $$('#btnGrid select').forEach(s => s.classList.toggle('lit', s.value === last.id));
      clearTimeout(pressTimer);
      pressTimer = setTimeout(() => { $$('#btnGrid select').forEach(s => s.classList.remove('lit')); pill.className = 'pill'; }, 3000);
    }).catch(() => {});
  }
  setInterval(pollPresses, 700);
  pollPresses();

  // ── button profiles: load fills the dropdowns; Save buttons applies them ──
  let profiles = [];
  const currentMap = () => Object.fromEntries($$('#btnGrid select').map(s => [s.dataset.func, s.value]));
  function loadProfiles(select) {
    return api('GET', '/api/picade/buttons/profiles').then(r => {
      profiles = r.profiles;
      const sel = $('#profSel'), keep = select || sel.value;
      sel.replaceChildren(...profiles.map(p => new Option(p.name + (p.builtin ? ' (built in)' : ''), p.name)));
      if (profiles.some(p => p.name === keep)) sel.value = keep;
      $('#profDelete').disabled = !profiles.find(p => p.name === sel.value && !p.builtin);
    }).catch(e => log('Profiles: ' + e.message));
  }
  $('#profSel').addEventListener('change', () => { $('#profDelete').disabled = !profiles.find(p => p.name === $('#profSel').value && !p.builtin); });
  $('#profLoad').addEventListener('click', () => {
    const p = profiles.find(x => x.name === $('#profSel').value); if (!p) return;
    $$('#btnGrid select').forEach(s => { s.value = p.map[s.dataset.func] || ''; });
    markDupes();
    const m = $('#btnMsg'); m.className = 'msgline ok'; m.textContent = `Loaded "${p.name}". Save buttons to use it.`;
  });
  $('#profStore').addEventListener('click', () => {
    const name = $('#profName').value.trim(), m = $('#btnMsg');
    if (!name) { m.className = 'msgline err'; m.textContent = 'Give the profile a name.'; $('#profName').focus(); return; }
    api('POST', '/api/picade/buttons/profiles', { name, map: currentMap() })
      .then(() => { m.className = 'msgline ok'; m.textContent = `Stored "${name}".`; $('#profName').value = ''; loadProfiles(name); })
      .catch(err => { m.className = 'msgline err'; m.textContent = err.message; });
  });
  let profTo;
  $('#profDelete').addEventListener('click', e => {
    const b = e.currentTarget, name = $('#profSel').value;
    if (!b.classList.contains('armed')) { b.classList.add('armed'); b.textContent = 'Confirm delete?'; profTo = setTimeout(() => { b.classList.remove('armed'); b.textContent = 'Delete'; }, 4000); return; }
    clearTimeout(profTo); b.classList.remove('armed'); b.textContent = 'Delete';
    api('DELETE', '/api/picade/buttons/profiles/' + encodeURIComponent(name))
      .then(() => { log(`Deleted profile "${name}"`); loadProfiles(); }).catch(err => log(err.message));
  });
  loadProfiles();

  // ── scraping ──
  function loadEsScraper() {
    return api('GET', '/api/picade/scraper/es').then(r => {
      $('#esSrc').replaceChildren(...r.sources.map(s => new Option(s, s, false, s === r.source)));
      $('#esW').value = r.width; $('#esH').value = r.height; $('#esRatings').checked = r.ratings;
    }).catch(e => log('Scraper settings: ' + e.message));
  }
  $('#esScrForm').addEventListener('submit', e => {
    e.preventDefault();
    const m = $('#esScrMsg'), b = $('#esScrSave'); b.setAttribute('aria-busy', 'true');
    api('POST', '/api/picade/scraper/es', { source: $('#esSrc').value, ratings: $('#esRatings').checked, width: +$('#esW').value, height: +$('#esH').value })
      .then(() => { m.className = 'msgline ok'; m.textContent = 'Saved. Restart EmulationStation to use it.'; })
      .catch(err => { m.className = 'msgline err'; m.textContent = err.message; })
      .finally(() => b.removeAttribute('aria-busy'));
  });
  let skyPoll = null;
  function renderSky(r) {
    $('#skyState').textContent = r.installed ? (r.job.state === 'running' ? 'scraping' : 'Skyscraper installed') : 'Skyscraper not installed';
    // logins can be saved before Skyscraper is installed; only starting a scrape needs it
    $('#skyInstall').hidden = r.installed; $('#skyRun').hidden = false;
    if (!$('#skySources').childElementCount) {
      $('#skySources').replaceChildren(...r.sources.map(s => {
        const row = document.createElement('div'); row.className = 'src-row';
        const lab = document.createElement('label'); lab.className = 'check';
        const cb = document.createElement('input'); cb.type = 'checkbox'; cb.value = s.id; cb.checked = s.id === 'screenscraper' || (s.id === 'thegamesdb');
        lab.append(cb, ' ' + s.label);
        row.append(lab);
        if (s.login) {
          const st = document.createElement('span'); st.className = 'kind'; st.textContent = s.saved ? 'login saved' : (s.required ? 'needs a login' : 'no login');
          const inp = document.createElement('input'); inp.type = 'password'; inp.placeholder = s.login; inp.autocomplete = 'off';
          inp.setAttribute('aria-label', `${s.label} login (${s.login})`);
          const save = document.createElement('button'); save.type = 'button'; save.className = 'sm'; save.textContent = 'Save login';
          save.addEventListener('click', () => api('POST', '/api/picade/scraper/login', { source: s.id, value: inp.value })
            .then(x => { inp.value = ''; st.textContent = x.saved ? 'login saved' : 'login cleared'; }).catch(err => log(err.message)));
          row.append(st, inp, save);
        }
        return row;
      }));
      $('#skySystems').replaceChildren(...r.systems.map(s => {
        const lab = document.createElement('label'); lab.className = 'check';
        const cb = document.createElement('input'); cb.type = 'checkbox'; cb.value = s.system;
        lab.append(cb, PixelIcons.svg(s.system, 20), ` ${s.system} (${s.count})`); return lab;
      }));
    }
    const running = r.job.state === 'running';
    $('#skyStart').disabled = running || !r.installed; $('#skyCancel').hidden = !running;
    const m = $('#skyMsg');
    if (!r.installed) { m.className = 'msgline'; m.textContent = 'Install Skyscraper to start scraping; you can save logins now.'; }
    else if (running) { m.className = 'msgline'; m.textContent = r.job.step + '…'; }
    else if (r.job.state === 'done') { m.className = 'msgline ok'; m.textContent = r.job.step + '. EmulationStation restarted with the new game lists.'; }
    else if (r.job.state === 'failed') { m.className = 'msgline err'; m.textContent = 'Failed: ' + r.job.error; }
    else if (r.job.state === 'cancelled') { m.className = 'msgline'; m.textContent = 'Cancelled.'; }
    if (running && !skyPoll) skyPoll = setInterval(pollSky, 3000);
    if (!running && skyPoll) { clearInterval(skyPoll); skyPoll = null; }
  }
  function loadSky() { return api('GET', '/api/picade/scraper').then(renderSky).catch(e => { $('#skyState').textContent = 'unavailable'; log('Skyscraper: ' + e.message); }); }
  function pollSky() {
    api('GET', '/api/picade/scraper/log').then(r => { $('#skyLog').textContent = r.text || 'Starting…'; $('#skyLog').scrollTop = 1e9; }).catch(() => {});
    loadSky();
  }
  $('#skyAll').addEventListener('click', () => {
    const boxes = $$('#skySystems input'), all = boxes.every(b => b.checked);
    boxes.forEach(b => { b.checked = !all; });
  });
  $('#skyStart').addEventListener('click', () => {
    const systems = $$('#skySystems input:checked').map(b => b.value), sources = $$('#skySources input[type=checkbox]:checked').map(b => b.value);
    const m = $('#skyMsg');
    if (!systems.length || !sources.length) { m.className = 'msgline err'; m.textContent = 'Pick at least one source and one system.'; return; }
    api('POST', '/api/picade/scraper/run', { systems, sources }).then(() => { log('Scraping started'); pollSky(); })
      .catch(err => { m.className = 'msgline err'; m.textContent = err.message; });
  });
  $('#skyCancel').addEventListener('click', () => api('POST', '/api/picade/scraper/cancel').then(pollSky).catch(err => log(err.message)));
  $('#skyInstallBtn').addEventListener('click', e => {
    const b = e.currentTarget; b.setAttribute('aria-busy', 'true');
    api('POST', '/api/picade/scraper/install').then(r => { log(r.output); $('#logUnit').value = 'update'; })
      .catch(err => log('Install: ' + err.message)).finally(() => b.removeAttribute('aria-busy'));
  });
  loadEsScraper(); loadSky();

  // ── RomM ──
  const rommPlat = $('#rommPlat'), rommList = $('#rommList');
  let rommOffset = 0, rommTotal = 0, rommPoll = null, rommSearchTimer;
  const rommItems = new Map();      // game id -> its row data, so job updates can redraw any row
  function rommState(connected, url) {
    $('#rommConnect').hidden = connected; $('#rommBrowse').hidden = !connected;
    const t = $('#rommState'); t.textContent = connected ? `connected · ${url.replace(/^https?:\/\//, '')}` : 'not connected';
    if (connected) loadRommPlatforms();
  }
  function loadRommPlatforms() {
    return api('GET', '/api/picade/romm/platforms').then(r => {
      rommPlat.replaceChildren(...r.platforms.map(p => {
        const o = new Option(`${p.name} (${p.roms})` + (p.system ? (p.system !== p.fs_slug ? ` → ${p.system}` : '') : ' · no Picade folder'), p.id);
        o.disabled = !p.system; return o;
      }));
      const first = r.platforms.find(p => p.system); if (first) rommPlat.value = first.id;
      loadRommRoms(true);
    }).catch(e => { rommList.replaceChildren(); log('RomM: ' + e.message); });
  }
  function jobText(j) {
    if (!j || j.state === 'cancelled') return null;
    if (j.state === 'queued') return 'Queued';
    if (j.state === 'done') return 'Copied';
    if (j.state === 'failed') return 'Failed: ' + j.error;
    return j.total ? `Copying ${Math.round(j.done / j.total * 100)}%` : 'Copying…';
  }
  function romRow(it) {
    const li = document.createElement('li'); li.dataset.id = it.id;
    const idx = document.createElement('span'); idx.className = 'idx icon'; idx.setAttribute('aria-hidden', 'true');
    if (it.system) idx.append(PixelIcons.svg(it.system, 20)); else idx.textContent = '–';
    const t = document.createElement('div'); t.className = 't';
    const b = document.createElement('b'); b.textContent = it.name;
    const d = document.createElement('div'); d.textContent = `${it.file}${it.bytes ? ' · ' + fmtBytes(it.bytes) : ''}${it.multi ? ' · several files' : ''}`;
    t.append(b, d);
    const meta = document.createElement('div'); meta.className = 'meta';
    const status = jobText(it.job);
    if (it.on_picade && !(it.job && it.job.state !== 'done')) {
      const k = document.createElement('span'); k.className = 'kind'; k.textContent = 'On the Picade'; meta.append(k);
    } else if (status && it.job.state !== 'failed') {
      const k = document.createElement('span'); k.className = 'kind'; k.textContent = status; meta.append(k);
    } else {
      if (status) { const k = document.createElement('span'); k.className = 'when'; k.textContent = status; meta.append(k); }
      const send = document.createElement('button'); send.className = 'sm'; send.textContent = 'Send to Picade';
      send.setAttribute('aria-label', `Send ${it.name} to the Picade`);
      send.addEventListener('click', () => {
        send.setAttribute('aria-busy', 'true');
        api('POST', '/api/picade/romm/send', { id: it.id }).then(() => { log(`Copying ${it.name}…`); watchJobs(); })
          .catch(e => { send.removeAttribute('aria-busy'); log('RomM: ' + e.message); });
      });
      meta.append(send);
    }
    li.append(idx, t, meta);
    return li;
  }
  function loadRommRoms(reset) {
    if (reset) { rommOffset = 0; rommList.replaceChildren(); }
    const pid = rommPlat.value; if (!pid) return Promise.resolve();
    const q = encodeURIComponent($('#rommQ').value.trim());
    return api('GET', `/api/picade/romm/roms?platform=${pid}&q=${q}&offset=${rommOffset}`).then(r => {
      if (reset) rommList.replaceChildren();
      r.items.forEach(it => { rommItems.set(it.id, it); rommList.append(romRow(it)); });
      if (!r.items.length && reset) { const li = document.createElement('li'); li.innerHTML = '<span class="idx">–</span><div class="t"><b>Nothing matches</b><div>Try another search or platform.</div></div>'; rommList.append(li); }
      rommTotal = r.total; rommOffset = r.offset + r.items.length;
      $('#rommMore').hidden = rommOffset >= rommTotal;
      $('#rommCount').textContent = `${Math.min(rommOffset, rommTotal)} of ${rommTotal}`;
    }).catch(e => log('RomM: ' + e.message));
  }
  function watchJobs() {
    if (rommPoll) return;
    rommPoll = setInterval(() => api('GET', '/api/picade/romm/jobs').then(r => {
      const active = Object.values(r.jobs).some(j => ['queued', 'starting', 'downloading'].includes(j.state));
      const queued = Object.values(r.jobs).filter(j => j.state === 'queued').length;
      $('#rommStop').hidden = !queued;
      if (queued) { const m = $('#rommAllMsg'); m.className = 'msgline'; m.textContent = `${queued} game(s) waiting to copy.`; }
      else if (!active && $('#rommAllMsg').textContent.includes('waiting')) { $('#rommAllMsg').className = 'msgline ok'; $('#rommAllMsg').textContent = 'All copied.'; }
      // update each shown row from its job, wherever it is in the list (not only the first page)
      Object.entries(r.jobs).forEach(([id, job]) => {
        const it = rommItems.get(+id), old = rommList.querySelector(`li[data-id="${id}"]`);
        if (!it || !old) return;
        it.job = job;
        if (job.state === 'done') it.on_picade = true;
        old.replaceWith(romRow(it));
      });
      if (!active) { clearInterval(rommPoll); rommPoll = null; refreshRoms(); }
    }).catch(() => {}), 2000);
  }
  // send a whole platform: first click shows what it would copy, second click sends
  let allTo, allArmed = false;
  const resetAll = () => { allArmed = false; const b = $('#rommSendAll'); b.classList.remove('armed'); b.textContent = 'Send all missing games'; };
  $('#rommSendAll').addEventListener('click', e => {
    const b = e.currentTarget, m = $('#rommAllMsg'), pid = rommPlat.value;
    if (!pid) return;
    if (!allArmed) {
      b.setAttribute('aria-busy', 'true');
      api('GET', '/api/picade/romm/platform-summary?platform=' + pid).then(r => {
        if (!r.missing) { m.className = 'msgline ok'; m.textContent = 'Every game on this platform is already on the Picade.'; return; }
        if (!r.fits) { m.className = 'msgline err'; m.textContent = `Not enough space: ${fmtBytes(r.bytes)} needed, ${fmtBytes(r.free)} free (2 GB is kept spare).`; return; }
        allArmed = true; b.classList.add('armed'); b.textContent = `Send ${r.missing} games (${fmtBytes(r.bytes)})?`;
        m.className = 'msgline'; m.textContent = 'Click again to start; they copy one at a time.';
        clearTimeout(allTo); allTo = setTimeout(resetAll, 6000);
      }).catch(err => { m.className = 'msgline err'; m.textContent = err.message; }).finally(() => b.removeAttribute('aria-busy'));
      return;
    }
    clearTimeout(allTo); resetAll();
    api('POST', '/api/picade/romm/send-platform', { platform: +pid }).then(r => {
      m.className = 'msgline'; m.textContent = `${r.queued} game(s) waiting to copy.`;
      log(`Queued ${r.queued} games from RomM`); loadRommRoms(true).then(watchJobs);
    }).catch(err => { m.className = 'msgline err'; m.textContent = err.message; });
  });
  $('#rommStop').addEventListener('click', () => api('POST', '/api/picade/romm/stop-queue')
    .then(r => { const m = $('#rommAllMsg'); m.className = 'msgline'; m.textContent = `Stopped; ${r.stopped} game(s) not copied. The one copying now finishes.`; loadRommRoms(true); })
    .catch(err => log(err.message)));
  rommPlat.addEventListener('change', () => { resetAll(); loadRommRoms(true); });
  $('#rommQ').addEventListener('input', () => { clearTimeout(rommSearchTimer); rommSearchTimer = setTimeout(() => loadRommRoms(true), 300); });
  $('#rommMore').addEventListener('click', () => loadRommRoms(false));
  $('#rommConnect').addEventListener('submit', e => {
    e.preventDefault();
    const btn = $('#rommConnectBtn'), msg = $('#rommMsg'); btn.setAttribute('aria-busy', 'true');
    api('POST', '/api/picade/romm', { url: $('#rommUrl').value, token: $('#rommToken').value })
      .then(r => { $('#rommToken').value = ''; msg.className = 'msgline ok'; msg.textContent = `Connected: ${r.platforms} platforms.`; rommState(true, $('#rommUrl').value); })
      .catch(err => { msg.className = 'msgline err'; msg.textContent = err.message; })
      .finally(() => btn.removeAttribute('aria-busy'));
  });
  let discTo;
  $('#rommDisconnect').addEventListener('click', e => {
    const b = e.currentTarget;
    if (!b.classList.contains('armed')) { b.classList.add('armed'); b.textContent = 'Confirm disconnect?'; discTo = setTimeout(() => { b.classList.remove('armed'); b.textContent = 'Disconnect RomM'; }, 4000); return; }
    clearTimeout(discTo); b.classList.remove('armed'); b.textContent = 'Disconnect RomM';
    api('DELETE', '/api/picade/romm').then(() => rommState(false, '')).catch(err => log(err.message));
  });
  api('GET', '/api/picade/romm').then(r => rommState(r.connected, r.url || '')).catch(() => {});

  api('GET', '/api/config').then(c => { $('#pwwarn').hidden = c.password_set; }).catch(() => {});
  refreshRoms().catch(e => log('ROMs: ' + e.message));
  loadStatus(); loadKids(); loadBios(); loadPlayed();
  setInterval(() => { loadStatus(); loadKids(); }, 15000);
})();
