(function () {
  'use strict';

  var POLL_MS = 2000;
  var tokenMeta = document.querySelector('meta[name="ghostdesk-token"]');
  var token = tokenMeta ? tokenMeta.getAttribute('content') || '' : '';

  var state = {
    host: {},
    monitor0: null,
    monitors: [],
    selectedKey: null,
    busy: null,
    connected: false,
    pollTimer: null,
    toastTimer: null,
    planSeq: 0,
    planFits: false,
    planTimer: null,
    creating: false,
    created: false,
    modalReturnFocus: null,
    passwordForKey: null,
    passwordBusy: false,
    safeAllocatable: 0,
    reserveGib: 2.0,
  };

  var cards = {};
  var addCardNode = null;

  function $(id) {
    return document.getElementById(id);
  }

  var els = {
    app: document.querySelector('.app'),
    sessionList: $('session-list'),
    ramSummary: $('ram-summary'),
    ramUsed: $('ram-used'),
    ramReserve: $('ram-reserve'),
    ramDetail: $('ram-detail'),
    pressurePill: $('pressure-pill'),
    btnAdd: $('btn-add'),
    dockAvatar: $('dock-avatar'),
    dockName: $('dock-name'),
    dockSub: $('dock-sub'),
    dockActions: $('dock-actions'),
    dockHostNote: $('dock-host-note'),
    btnHide: $('btn-hide'),
    btnStop: $('btn-stop'),
    btnView: $('btn-view'),
    detailGrid: $('detail-grid'),
    jobsPanel: $('jobs-panel'),
    jobsList: $('jobs-list'),
    jobsCount: $('jobs-count'),
    renamePanel: $('rename-panel'),
    renameInput: $('rename-input'),
    btnRename: $('btn-rename'),
    managePanel: $('manage-panel'),
    btnUse: $('btn-use'),
    btnRemove: $('btn-remove'),
    passwordPanel: $('password-panel'),
    passwordStatus: $('password-status'),
    setMacPwField: $('set-macpw-field'),
    setMacPw: $('set-macpw'),
    setRandomPw: $('set-randompw'),
    btnPassword: $('btn-password'),
    btnClearPassword: $('btn-clear-password'),
    btnRebuild: $('btn-rebuild'),
    passwordResult: $('password-result'),
    toast: $('toast'),
    modal: $('modal-backdrop'),
    modalClose: $('modal-close'),
    addName: $('add-name'),
    addResolution: $('add-resolution'),
    addCustomRes: $('add-custom-res'),
    customResField: $('custom-res-field'),
    addProfile: $('add-profile'),
    addHidpi: $('add-hidpi'),
    planBox: $('plan-box'),
    planTitle: $('plan-title'),
    planText: $('plan-text'),
    planDetails: $('plan-details'),
    planOutput: $('plan-output'),
    createResult: $('create-result'),
    btnCreate: $('btn-create'),
  };

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function gb(value) {
    var n = Number(value);
    if (!isFinite(n) || n < 0) n = 0;
    return (Math.round(n * 10) / 10).toFixed(1);
  }

  function prettyRes(value) {
    return String(value || '').replace('x', '×');
  }

  function allKeys() {
    var keys = ['host'];
    state.monitors.forEach(function (m) { keys.push(String(m.id)); });
    return keys;
  }

  function monitorById(key) {
    for (var i = 0; i < state.monitors.length; i++) {
      if (String(state.monitors[i].id) === String(key)) return state.monitors[i];
    }
    return null;
  }

  function selectedVirtual() {
    if (state.selectedKey === 'host' || state.selectedKey === null) return null;
    return monitorById(state.selectedKey);
  }

  function isHostSelected() {
    return state.selectedKey === 'host';
  }

  function runningJobs(m) {
    var count = 0;
    (m.jobs || []).forEach(function (j) {
      if (String(j.state || '').toUpperCase() === 'RUNNING') count += 1;
    });
    return count;
  }

  function monitorNumber(key, m) {
    if (key === 'host') return 0;
    if (m && m.id !== undefined && m.id !== null) return Number(m.id) || 1;
    var n = Number(key);
    return isFinite(n) && n > 0 ? n : 1;
  }

  function artFor(key, m) {
    if (key === 'host') return '/assets/room-host.svg';
    return monitorNumber(key, m) % 2 === 1 ? '/assets/room-general.svg' : '/assets/room-hackathon.svg';
  }

  function avatarFor(key, m) {
    if (key === 'host') return '/assets/avatar-host.svg';
    return monitorNumber(key, m) % 2 === 1 ? '/assets/avatar-general.svg' : '/assets/avatar-hackathon.svg';
  }

  function toneFor(key, m) {
    if (key === 'host') return 'tone-host';
    return monitorNumber(key, m) % 2 === 0 ? 'tone-1' : 'tone-0';
  }

  function showToast(message, isError) {
    els.toast.textContent = message;
    els.toast.classList.toggle('toast-error', Boolean(isError));
    els.toast.classList.add('visible');
    if (state.toastTimer) clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(function () {
      els.toast.classList.remove('visible');
    }, 4600);
  }

  function shortError(text) {
    var raw = String(text || '').trim();
    if (!raw) return '';
    var lines = raw.split(/\r?\n/).map(function (s) { return s.trim(); }).filter(Boolean);
    for (var i = 0; i < lines.length; i++) {
      if (/^(REFUSED|Error|Invalid|Not enough|Memory pressure)/i.test(lines[i])) {
        return lines[i].replace(/^(REFUSED|Error):\s*/i, '');
      }
    }
    return lines[0].replace(/^Error:\s*/i, '');
  }

  function setDockAvatar(src) {
    if (els.dockAvatar.dataset.src !== src) {
      els.dockAvatar.dataset.src = src;
      els.dockAvatar.src = src;
    }
  }

  function apiPost(url, body) {
    return fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-GhostDesk-Token': token },
      body: JSON.stringify(body || {}),
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok || !data.ok) {
          var err = new Error(data.friendly || shortError(data.error) || ('That did not work (' + res.status + ').'));
          err.data = data || {};
          err.status = res.status;
          throw err;
        }
        return data;
      });
    });
  }

  /* ---------- Memory panel ---------- */

  function renderRam() {
    var h = state.host || {};
    var total = Number(h.total_gib) || 0;
    var used = Number(h.used_gib) || 0;
    var avail = Number(h.available_gib) || 0;
    var safe = Number(state.safeAllocatable) || 0;
    var reserve = Number(state.reserveGib);
    if (!isFinite(reserve) || reserve <= 0) reserve = 2.0;
    var pressure = String(h.pressure || 'NORMAL').toUpperCase();

    if (total <= 0) {
      els.ramSummary.textContent = 'Reading memory…';
      els.ramDetail.textContent = '';
      els.pressurePill.className = 'pressure-pill normal';
      els.pressurePill.textContent = 'Checking…';
      els.ramUsed.style.width = '0%';
      els.ramReserve.style.width = '0%';
      return;
    }

    els.ramSummary.textContent = gb(used) + ' of ' + gb(total) + ' GB used · ' + gb(avail) + ' GB free';
    var usedPct = Math.min(100, Math.max(0, used / total * 100));
    var reservePct = Math.min(100 - usedPct, Math.max(0, reserve / total * 100));
    els.ramUsed.style.width = usedPct.toFixed(2) + '%';
    els.ramReserve.style.width = reservePct.toFixed(2) + '%';

    if (pressure === 'CRITICAL') {
      els.pressurePill.className = 'pressure-pill critical';
      els.pressurePill.textContent = 'Memory very low';
    } else if (pressure === 'WARN') {
      els.pressurePill.className = 'pressure-pill warn';
      els.pressurePill.textContent = 'Memory tight';
    } else {
      els.pressurePill.className = 'pressure-pill normal';
      els.pressurePill.textContent = 'Memory OK';
    }

    if (pressure !== 'NORMAL') {
      els.ramDetail.textContent = 'New monitors are paused until memory pressure is normal.';
    } else {
      els.ramDetail.textContent = gb(reserve) + ' GB kept for macOS · ' + gb(safe) + ' GB safe for new monitors';
    }
  }

  /* ---------- Monitor cards ---------- */

  function buildCardBase(key) {
    var isHost = key === 'host';
    var card = el('button', 'session-card ' + toneFor(key, null));
    card.type = 'button';
    card.dataset.key = key;

    var media = el('span', 'card-media');
    var art = el('img', 'card-art');
    art.alt = '';
    art.draggable = false;
    var shot = el('img', 'card-shot');
    shot.alt = '';
    shot.draggable = false;
    shot.hidden = true;
    var shade = el('span', 'card-shade');
    shade.setAttribute('aria-hidden', 'true');

    var top = el('span', 'card-top');
    var num = el('span', 'card-number');
    num.textContent = isHost ? '0' : String(key);
    var badges = el('span', 'card-badges');
    var def = el('span', 'badge badge-default');
    def.hidden = true;
    def.textContent = 'Default';
    var stat = el('span', 'badge badge-status');
    var statDot = el('span', 'status-dot');
    var statText = el('span');
    stat.append(statDot, statText);
    badges.append(def, stat);
    top.append(num, badges);

    var wait = el('span', 'card-wait');
    wait.hidden = true;
    var waitDot = el('span', 'wait-dot');
    var waitText = el('span', null, 'Loading preview…');
    wait.append(waitDot, waitText);

    var bottom = el('span', 'card-bottom');
    var avatar = el('img', 'card-avatar');
    avatar.alt = '';
    avatar.draggable = false;
    var names = el('span', 'card-names');
    var name = el('span', 'card-name');
    var sub = el('span', 'card-sub');
    names.append(name, sub);
    bottom.append(avatar, names);

    media.append(art, shot, shade, top, wait, bottom);
    card.append(media);
    card.addEventListener('click', function () { selectKey(key); });

    return {
      key: key,
      card: card,
      art: art,
      shot: shot,
      num: num,
      def: def,
      stat: stat,
      statText: statText,
      wait: wait,
      waitDot: waitDot,
      waitText: waitText,
      avatar: avatar,
      name: name,
      sub: sub,
      shotError: '',
    };
  }

  function setWaitState(c, mode) {
    var isError = mode === 'error';
    c.wait.classList.toggle('is-error', isError);
    c.waitDot.hidden = isError;
    c.waitText.textContent = isError ? 'Preview unavailable' : 'Loading preview…';
  }

  function updateHostCard(c) {
    var m0 = state.monitor0 || {};
    var selected = state.selectedKey === 'host';
    c.card.className = 'session-card tone-host' + (selected ? ' selected' : '');
    c.card.setAttribute('aria-pressed', selected ? 'true' : 'false');
    c.card.setAttribute('aria-label', 'Your desktop, Monitor 0, read-only' + (selected ? ', selected' : ''));

    var art = '/assets/room-host.svg';
    if (c.art.dataset.src !== art) {
      c.art.dataset.src = art;
      c.art.src = art;
    }
    var avatar = '/assets/avatar-host.svg';
    if (c.avatar.dataset.src !== avatar) {
      c.avatar.dataset.src = avatar;
      c.avatar.src = avatar;
    }

    c.num.textContent = '0';
    c.name.textContent = 'Your desktop';
    var sub = 'Monitor 0 · read-only';
    if (m0.live_gib) sub += ' · ' + gb(m0.live_gib) + ' GB in use';
    c.sub.textContent = sub;
    c.sub.title = m0.display_summary || '';
    c.stat.className = 'badge badge-status host';
    c.statText.textContent = 'Read-only';
    c.def.hidden = true;
    c.shot.hidden = true;
    c.wait.hidden = true;
  }

  function updateVirtualCard(c, m) {
    var key = String(m.id);
    var selected = key === String(state.selectedKey);
    c.card.className = 'session-card ' + toneFor(key, m) + (selected ? ' selected' : '') + (m.online ? '' : ' offline');
    c.card.setAttribute('aria-pressed', selected ? 'true' : 'false');
    c.card.setAttribute('aria-label', m.name + ', ' + (m.online ? 'running' : 'off') + (selected ? ', selected' : ''));

    var art = artFor(key, m);
    if (c.art.dataset.src !== art) {
      c.art.dataset.src = art;
      c.art.src = art;
    }
    var avatar = avatarFor(key, m);
    if (c.avatar.dataset.src !== avatar) {
      c.avatar.dataset.src = avatar;
      c.avatar.src = avatar;
    }

    c.num.textContent = String(m.id);
    c.name.textContent = m.name;
    c.stat.className = 'badge badge-status ' + (m.online ? 'on' : 'off');
    c.statText.textContent = m.online ? 'Running' : 'Off';
    c.def.hidden = !m.default;

    var running = runningJobs(m);
    if (m.online) {
      var sub = gb(m.live_gib) + ' of ' + gb(m.reserved_gib) + ' GB used';
      if (running) sub += ' · ' + running + (running === 1 ? ' job' : ' jobs');
      c.sub.textContent = sub;
    } else {
      c.sub.textContent = prettyRes(m.resolution) + ' · uses ' + gb(m.reserved_gib) + ' GB when on';
    }

    var pv = m.preview || {};
    var shotFailed = Boolean(pv.url && c.shotError === pv.url);
    var hasShot = Boolean(m.online && pv.available && pv.url && !pv.error && !shotFailed);
    if (hasShot) {
      if (c.shotError && c.shotError !== pv.url) c.shotError = '';
      if (c.shot.dataset.src !== pv.url) {
        c.shot.dataset.src = pv.url;
        c.shot.src = pv.url;
      }
      c.shot.hidden = false;
      c.wait.hidden = true;
    } else {
      c.shot.hidden = true;
      if (!shotFailed) {
        delete c.shot.dataset.src;
        c.shot.removeAttribute('src');
      }
      c.wait.hidden = !m.online;
      if (m.online) setWaitState(c, (pv.error || shotFailed) ? 'error' : 'loading');
    }
    c.shot.onerror = function () {
      if (pv.url) c.shotError = pv.url;
      updateVirtualCard(c, m);
    };
  }

  function makeAddCard() {
    var card = el('button', 'add-card');
    card.type = 'button';
    card.setAttribute('aria-label', 'Add your first monitor');
    var iconWrap = el('span', 'add-icon');
    iconWrap.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>';
    card.append(iconWrap, el('strong', null, 'Add your first monitor'), el('span', null, 'GhostDesk checks your RAM first.'));
    card.addEventListener('click', openModal);
    return card;
  }

  function renderCards() {
    var order = [];
    var seen = {};
    var hostRef = cards.host;
    if (!hostRef) {
      hostRef = buildCardBase('host');
      cards.host = hostRef;
    }
    updateHostCard(hostRef);
    order.push(hostRef.card);
    seen.host = true;

    state.monitors.forEach(function (m) {
      var key = String(m.id);
      seen[key] = true;
      var c = cards[key];
      if (!c) {
        c = buildCardBase(key);
        cards[key] = c;
      }
      updateVirtualCard(c, m);
      order.push(c.card);
    });

    Object.keys(cards).forEach(function (key) {
      if (!seen[key]) {
        var stale = cards[key].card;
        if (stale.parentNode) stale.parentNode.removeChild(stale);
        delete cards[key];
      }
    });

    if (state.connected && state.monitors.length === 0) {
      if (!addCardNode) addCardNode = makeAddCard();
      order.push(addCardNode);
    }

    order.forEach(function (node, index) {
      var at = els.sessionList.children[index];
      if (at !== node) els.sessionList.insertBefore(node, at || null);
    });
    while (els.sessionList.children.length > order.length) {
      els.sessionList.removeChild(els.sessionList.lastChild);
    }
    els.sessionList.classList.remove('is-stale');
  }

  /* ---------- Selected monitor dock ---------- */

  function renderDock() {
    var busy = state.busy;

    if (isHostSelected()) {
      setDockAvatar('/assets/avatar-host.svg');
      var m0 = state.monitor0 || {};
      els.dockName.textContent = 'Your desktop';
      var hostSub = 'Monitor 0 · read-only';
      if (m0.live_gib) hostSub += ' · ' + gb(m0.live_gib) + ' GB in use';
      els.dockSub.textContent = hostSub;
      els.dockActions.hidden = true;
      els.dockHostNote.hidden = false;
      return;
    }

    var m = selectedVirtual();
    if (!m) {
      setDockAvatar('/assets/ghost.png');
      els.dockName.textContent = state.connected ? 'No monitor selected' : '…';
      els.dockSub.textContent = '';
      els.dockActions.hidden = true;
      els.dockHostNote.hidden = true;
      return;
    }

    var key = String(m.id);
    setDockAvatar(avatarFor(key, m));
    els.dockName.textContent = m.name;
    els.dockSub.textContent = 'Monitor ' + m.id + ' · ' + m.profile +
      (m.online ? ' · ' + gb(m.live_gib) + ' GB used' : ' · off');
    els.dockHostNote.hidden = true;
    els.dockActions.hidden = false;

    var busyHere = busy && busy.key === key ? busy.action : '';
    var viewAction = m.online ? 'view' : 'boot';

    els.btnView.disabled = Boolean(busy);
    if (busyHere === 'view') els.btnView.textContent = 'Opening…';
    else if (busyHere === 'boot') els.btnView.textContent = 'Starting…';
    else els.btnView.textContent = m.online ? 'Open screen' : 'Start monitor';
    els.btnView.dataset.action = viewAction;

    els.btnHide.disabled = Boolean(busy) || !m.online;
    els.btnHide.textContent = busyHere === 'hide' ? 'Hiding…' : 'Hide screen';

    els.btnStop.disabled = Boolean(busy) || !m.online;
    els.btnStop.textContent = busyHere === 'shutdown' ? 'Stopping…' : 'Stop';

    els.btnUse.disabled = Boolean(busy) || Boolean(m.default);
    els.btnUse.textContent = m.default ? 'Default monitor' : (busyHere === 'use' ? 'Setting…' : 'Make default');

    els.btnRemove.disabled = Boolean(busy);
    els.btnRemove.textContent = busyHere === 'remove' ? 'Removing…' : 'Remove monitor';
  }

  /* ---------- More info: details and jobs ---------- */

  function detailTile(label, value, options) {
    var opts = options || {};
    var tile = el('div', 'detail-tile');
    tile.append(el('span', 'detail-label', label));
    var val = el('span', 'detail-value' + (opts.mono ? ' mono' : ''), value);
    if (opts.title) val.title = String(opts.title);
    tile.append(val);
    return tile;
  }

  function renderDetails() {
    els.detailGrid.replaceChildren();

    if (isHostSelected()) {
      var m0 = state.monitor0 || {};
      els.renamePanel.hidden = true;
      els.managePanel.hidden = true;
      els.passwordPanel.hidden = true;
      state.passwordForKey = null;
      els.detailGrid.append(
        detailTile('Console user', m0.user || '–'),
        detailTile('Display', m0.display_summary || 'Unavailable'),
        detailTile('Memory in use', gb(m0.live_gib) + ' GB across apps'),
        detailTile('Role', 'Monitor 0 · read-only host desktop')
      );
      return;
    }

    var m = selectedVirtual();
    if (!m) {
      els.renamePanel.hidden = true;
      els.managePanel.hidden = true;
      els.passwordPanel.hidden = true;
      state.passwordForKey = null;
      els.detailGrid.append(el('p', 'detail-empty', 'Monitor details show up here when GhostDesk is connected.'));
      return;
    }

    els.renamePanel.hidden = false;
    els.managePanel.hidden = false;
    els.passwordPanel.hidden = false;
    var pwKey = String(m.id);
    if (state.passwordForKey !== pwKey) {
      state.passwordForKey = pwKey;
      state.passwordBusy = false;
      els.setMacPw.value = '';
      els.setRandomPw.checked = false;
      els.setMacPwField.hidden = false;
      els.passwordResult.hidden = true;
      els.passwordResult.className = 'create-result';
      els.passwordResult.replaceChildren();
      els.btnPassword.disabled = false;
      els.btnPassword.textContent = 'Change password';
      els.btnClearPassword.disabled = false;
      els.btnClearPassword.textContent = 'Clear saved password';
      els.btnRebuild.hidden = true;
      els.btnRebuild.disabled = false;
      els.btnRebuild.textContent = 'Rebuild monitor account…';
    }
    var account = m.user || ('ghostdesk' + m.id);
    if (m.password_mode === 'mac') {
      els.passwordStatus.textContent = 'Monitor ' + m.id + ' (' + account + ') uses your Mac login password.';
    } else if (m.password_mode === 'random') {
      els.passwordStatus.textContent = 'Monitor ' + m.id + ' (' + account + ') uses its own saved password.';
    } else {
      els.passwordStatus.textContent = 'No login password is set for Monitor ' + m.id + ' (' + account + '). Set one below before you sign in.';
    }
    els.btnClearPassword.hidden = m.password_mode === 'none';
    if (document.activeElement !== els.renameInput) {
      els.renameInput.value = m.name;
    }
    els.detailGrid.append(
      detailTile('Account', m.user || ('ghostdesk' + m.id), { mono: true }),
      detailTile('Screen', prettyRes(m.resolution) + (m.hidpi ? ' HiDPI' : '') + ' · ' + m.profile),
      detailTile('Memory', gb(m.live_gib) + ' GB used · ' + gb(m.reserved_gib) + ' GB reserved'),
      detailTile('Folder', m.workspace || '–', { mono: true, title: m.workspace || '' })
    );
  }

  function renderJobs() {
    els.jobsList.replaceChildren();
    var m = isHostSelected() ? null : selectedVirtual();
    var jobs = (m && m.jobs) || [];
    if (!jobs.length) {
      els.jobsPanel.hidden = true;
      els.jobsCount.textContent = '0';
      return;
    }
    els.jobsPanel.hidden = false;
    els.jobsCount.textContent = String(jobs.length);
    jobs.forEach(function (job) {
      var row = el('div', 'job-row');
      var top = el('div', 'job-top');
      top.append(el('span', 'job-name', job.name));
      var st = String(job.state || 'STOPPED').toUpperCase();
      var pill = el('span', 'job-state', st);
      pill.classList.add(st === 'RUNNING' ? 'state-running' : (st === 'STOPPED' ? 'state-stopped' : 'state-other'));
      top.append(pill);
      row.append(top);
      var cmdText = job.command || '';
      var cmd = el('code', 'job-cmd', cmdText);
      cmd.title = cmdText;
      row.append(cmd);
      if (job.pid) row.append(el('span', 'job-pid', 'PID ' + job.pid));
      els.jobsList.append(row);
    });
  }

  function renderAll() {
    renderRam();
    renderCards();
    renderDock();
    renderDetails();
    renderJobs();
  }

  /* ---------- Add monitor modal ---------- */

  function basePayload() {
    var res = els.addResolution.value;
    if (res === 'custom') res = els.addCustomRes.value.trim();
    return {
      resolution: res,
      profile: els.addProfile.value,
      hidpi: Boolean(els.addHidpi.checked),
      name: els.addName.value.trim(),
    };
  }

  function planPayload() {
    var payload = basePayload();
    payload.action = 'plan';
    return payload;
  }

  function createPayload() {
    return basePayload();
  }

  function setPlan(kind, title, text, details) {
    els.planBox.className = 'plan-box ' + kind;
    els.planTitle.textContent = title;
    els.planText.textContent = text || '';
    if (details) {
      els.planOutput.textContent = details;
      els.planDetails.hidden = false;
      els.planDetails.open = false;
    } else {
      els.planDetails.hidden = true;
      els.planDetails.open = false;
      els.planOutput.textContent = '';
    }
  }

  function applyPlan(plan, data) {
    var needed = Number(plan.needed_gib) || 0;
    var safe = Number(plan.safe_allocatable_gib) || 0;
    var host = plan.host || {};
    var pressure = String(host.pressure || 'NORMAL').toUpperCase();
    var pressureBlock = Boolean(plan.pressure_block);
    var ramShort = needed > safe + 1e-9;
    var details = data.details || '';

    if (data.fits) {
      setPlan('ok', 'Fits in your memory',
        'Needs ' + gb(needed) + ' GB. You have ' + gb(safe) + ' GB safe to use.', details);
    } else if (pressureBlock && ramShort) {
      setPlan('fail', 'Not enough memory right now',
        'Needs ' + gb(needed) + ' GB, but only ' + gb(safe) + ' GB is safe to use. Memory is also tight (' +
        pressure + '). Close some apps, then try again.', details);
    } else if (pressureBlock) {
      setPlan('fail', 'Memory is tight right now',
        'Your Mac has enough free memory, but memory pressure is ' + pressure +
        '. Close some apps or wait a minute, then try again.', details);
    } else {
      setPlan('fail', 'Not enough memory right now',
        'Needs ' + gb(needed) + ' GB, but only ' + gb(safe) +
        ' GB is safe to use. Try a smaller screen or the Light option.', details);
    }
  }

  function runPlan() {
    state.planSeq += 1;
    var seq = state.planSeq;
    state.planFits = false;
    state.created = false;
    els.btnCreate.disabled = true;
    els.btnCreate.textContent = 'Create monitor';
    els.createResult.hidden = true;
    els.createResult.replaceChildren();
    setPlan('waiting', 'Checking memory…', 'This takes a moment.');
    var payload = planPayload();
    apiPost('/api/monitors', payload)
      .then(function (data) {
        if (seq !== state.planSeq) return;
        state.planFits = Boolean(data.fits);
        applyPlan(data.plan || {}, data);
        els.btnCreate.disabled = !state.planFits;
      })
      .catch(function (err) {
        if (seq !== state.planSeq) return;
        var detail = err && err.data && err.data.error ? err.data.error : '';
        setPlan('fail', 'Could not check memory',
          (err && err.message) || 'GhostDesk did not answer. Please try again.', detail);
        els.btnCreate.disabled = true;
      });
  }

  function schedulePlan() {
    state.planSeq += 1;
    state.planFits = false;
    state.created = false;
    if (state.planTimer) clearTimeout(state.planTimer);
    els.btnCreate.disabled = true;
    els.btnCreate.textContent = 'Create monitor';
    els.createResult.hidden = true;
    els.createResult.replaceChildren();
    setPlan('waiting', 'Checking memory…', 'This takes a moment.');
    state.planTimer = setTimeout(runPlan, 280);
  }

  function openModal() {
    state.modalReturnFocus = document.activeElement && document.activeElement !== document.body
      ? document.activeElement : els.btnAdd;
    els.modal.hidden = false;
    els.app.inert = true;
    els.createResult.hidden = true;
    els.createResult.replaceChildren();
    state.creating = false;
    state.created = false;
    els.addName.value = '';
    els.btnCreate.textContent = 'Create monitor';
    els.btnCreate.disabled = true;
    els.customResField.hidden = els.addResolution.value !== 'custom';
    setTimeout(function () { els.addName.focus(); }, 30);
    runPlan();
  }

  function closeModal() {
    if (state.creating) return;
    els.modal.hidden = true;
    els.app.inert = false;
    els.planSeq += 1;
    els.createResult.hidden = true;
    els.createResult.replaceChildren();
    var back = state.modalReturnFocus || els.btnAdd;
    state.modalReturnFocus = null;
    setTimeout(function () {
      if (back && back.focus) back.focus();
    }, 0);
  }

  function appendDetails(container, label, text, open) {
    if (!text) return;
    var det = el('details', 'result-details');
    if (open) det.open = true;
    det.append(el('summary', null, label));
    det.append(el('pre', 'result-output', text));
    container.append(det);
  }

  function showCreateError(err) {
    var data = (err && err.data) ? err.data : {};
    var friendly = data.friendly || (err && err.message) || 'Monitor was not created.';
    els.createResult.hidden = false;
    els.createResult.className = 'create-result error';
    els.createResult.replaceChildren();
    els.createResult.append(el('strong', null, friendly));
    appendDetails(els.createResult, 'Full message', data.error || '', false);
    setPlan('fail', 'Not created', friendly);
    els.btnCreate.textContent = 'Create monitor';
    els.btnCreate.disabled = !state.planFits;
  }

  function createMonitor() {
    if (state.created) {
      closeModal();
      return;
    }
    if (!state.planFits || state.creating) return;
    state.creating = true;
    var payload = createPayload();
    payload.action = 'create';
    els.btnCreate.disabled = true;
    els.btnCreate.textContent = 'Creating…';
    apiPost('/api/monitors', payload)
      .then(function (data) {
        state.creating = false;
        state.created = true;
        state.planFits = true;
        setPlan('ok', 'Created', 'The new monitor is ready.');
        var out = data.output || '';
        var made = /Created Monitor (\d+):\s*'([^']*)'/.exec(out);
        var title = made
          ? 'Monitor ' + made[1] + ' "' + made[2] + '" was created.'
          : 'The new monitor was created.';
        els.createResult.hidden = false;
        els.createResult.className = 'create-result success';
        els.createResult.replaceChildren();
        els.createResult.append(el('strong', null, title));
        var login = /Login:\s+user\s+'([^']+)',\s+password:\s*([^\n]+)/.exec(out);
        if (login) {
          var pass = login[2].trim();
          if (/^not set/i.test(pass)) {
            els.createResult.append(el('span', 'result-sub',
              'No login password is set. Open More info → Login password to set one before you sign in as ' + login[1] + '.'));
          } else {
            var passText = /^same as your Mac login password$/i.test(pass)
              ? 'your Mac login password'
              : 'password ' + pass;
            els.createResult.append(el('span', 'result-sub',
              'Sign in as ' + login[1] + ' with ' + passText + ' when the screen opens.'));
          }
        } else {
          els.createResult.append(el('span', 'result-sub', 'It will appear in the monitor list.'));
        }
        appendDetails(els.createResult, 'Full details', out, false);
        els.btnCreate.textContent = 'Done';
        els.btnCreate.disabled = false;
        state.planSeq += 1;
        refresh();
      })
      .catch(function (err) {
        state.creating = false;
        showCreateError(err);
      });
  }

  /* ---------- Change login password (More info) ---------- */

  function clearPasswordResult() {
    els.btnRebuild.hidden = true;
    if (els.passwordResult.hidden) return;
    els.passwordResult.hidden = true;
    els.passwordResult.className = 'create-result';
    els.passwordResult.replaceChildren();
  }

  function showPasswordError(text, details, canRebuild) {
    els.passwordResult.hidden = false;
    els.passwordResult.className = 'create-result error';
    els.passwordResult.replaceChildren();
    els.passwordResult.append(el('strong', null, text));
    if (details) appendDetails(els.passwordResult, 'Details', details, true);
    els.btnRebuild.hidden = !canRebuild;
  }

  function changePassword(rebuild) {
    var m = selectedVirtual();
    if (!m || state.passwordBusy) return;
    var random = els.setRandomPw.checked;
    if (rebuild && random) {
      showPasswordError('Use your Mac login password to rebuild the account.', '');
      return;
    }
    var payload = { action: 'set_password' };
    if (random) {
      payload.random = true;
    } else {
      if (!els.setMacPw.value) {
        showPasswordError('Enter your Mac login password, or generate a new password.', '');
        els.setMacPw.focus();
        return;
      }
      payload.mac_password = els.setMacPw.value;
      if (rebuild) payload.rebuild = true;
    }
    var key = String(m.id);
    var mid = m.id;
    var acct = m.user || ('ghostdesk' + m.id);
    state.passwordBusy = true;
    clearPasswordResult();
    els.btnPassword.disabled = true;
    els.btnClearPassword.disabled = true;
    els.btnRebuild.disabled = true;
    els.btnPassword.textContent = rebuild ? 'Rebuilding…' : 'Changing…';
    els.btnRebuild.textContent = 'Rebuilding…';
    apiPost('/api/monitors/' + encodeURIComponent(key) + '/action', payload)
      .then(function (data) {
        if (state.passwordForKey !== key) return;
        state.passwordBusy = false;
        els.btnPassword.disabled = false;
        els.btnClearPassword.disabled = false;
        els.btnRebuild.disabled = false;
        els.btnPassword.textContent = 'Change password';
        els.btnRebuild.textContent = 'Rebuild monitor account…';
        els.btnRebuild.hidden = true;
        els.setMacPw.value = '';
        els.passwordResult.hidden = false;
        els.passwordResult.className = 'create-result success';
        els.passwordResult.replaceChildren();
        if (random) {
          var newPw = data.new_password || '';
          els.passwordResult.append(el('strong', null, 'Monitor ' + mid + ' has a new separate password.'));
          if (newPw) {
            els.passwordResult.append(el('span', 'result-sub', 'Sign in as ' + acct + ' with this password:'));
            els.passwordResult.append(el('code', 'password-value', newPw));
          } else {
            els.passwordResult.append(el('span', 'result-sub', 'Sign in as ' + acct + ' with its new password.'));
          }
        } else {
          els.passwordResult.append(el('strong', null, 'Password changed.'));
          if (data.rebuilt) {
            els.passwordResult.append(el('span', 'result-sub',
              'GhostDesk rebuilt the macOS account and its home folder. That account\'s app permissions and settings were reset.'));
          }
          els.passwordResult.append(el('span', 'result-sub',
            'Monitor ' + mid + ' (' + acct + ') now uses your Mac login password. ' +
            'Stop and start (or reopen) Monitor ' + mid + ', then sign in as ' + acct + ' with your Mac login password.'));
        }
        if (data.warning) appendDetails(els.passwordResult, 'Warnings', data.warning, true);
        showToast('Password changed for Monitor ' + mid + '.', false);
        refresh();
      })
      .catch(function (err) {
        if (state.passwordForKey !== key) return;
        state.passwordBusy = false;
        els.btnPassword.disabled = false;
        els.btnClearPassword.disabled = false;
        els.btnRebuild.disabled = false;
        els.btnPassword.textContent = 'Change password';
        els.btnRebuild.textContent = 'Rebuild monitor account…';
        var data = (err && err.data) ? err.data : {};
        var friendly = data.friendly || (err && err.message) || 'GhostDesk could not change the password. Please try again.';
        showPasswordError(friendly, data.error || '', Boolean(data.can_rebuild));
      });
  }

  function clearPassword() {
    var m = selectedVirtual();
    if (!m || state.passwordBusy) return;
    var key = String(m.id);
    var mid = m.id;
    var acct = m.user || ('ghostdesk' + m.id);
    state.passwordBusy = true;
    clearPasswordResult();
    els.btnPassword.disabled = true;
    els.btnClearPassword.disabled = true;
    els.btnRebuild.disabled = true;
    els.btnClearPassword.textContent = 'Clearing…';
    apiPost('/api/monitors/' + encodeURIComponent(key) + '/action', { action: 'set_password', clear: true })
      .then(function () {
        if (state.passwordForKey !== key) return;
        state.passwordBusy = false;
        els.btnPassword.disabled = false;
        els.btnClearPassword.disabled = false;
        els.btnRebuild.disabled = false;
        els.btnClearPassword.textContent = 'Clear saved password';
        els.passwordResult.hidden = false;
        els.passwordResult.className = 'create-result success';
        els.passwordResult.replaceChildren();
        els.passwordResult.append(el('strong', null, 'Saved login password cleared.'));
        els.passwordResult.append(el('span', 'result-sub',
          'Monitor ' + mid + ' (' + acct + ') has no saved login password. Set a new one below before you sign in.'));
        showToast('Saved login password cleared for Monitor ' + mid + '.', false);
        refresh();
      })
      .catch(function (err) {
        if (state.passwordForKey !== key) return;
        state.passwordBusy = false;
        els.btnPassword.disabled = false;
        els.btnClearPassword.disabled = false;
        els.btnRebuild.disabled = false;
        els.btnClearPassword.textContent = 'Clear saved password';
        var data = (err && err.data) ? err.data : {};
        var friendly = data.friendly || (err && err.message) || 'GhostDesk could not clear the saved password. Please try again.';
        showPasswordError(friendly, data.error || '', false);
      });
  }

  function rebuildAccount() {
    var m = selectedVirtual();
    if (!m || state.passwordBusy) return;
    var acct = m.user || ('ghostdesk' + m.id);
    if (els.setRandomPw.checked) {
      showPasswordError('Use your Mac login password to rebuild the account.', '');
      return;
    }
    if (!els.setMacPw.value) {
      showPasswordError('Enter your Mac login password first, then rebuild the account.', '');
      els.setMacPw.focus();
      return;
    }
    var ok = window.confirm('Rebuild the macOS account "' + acct + '" for Monitor ' + m.id + '?\n\nThis stops the monitor, deletes and recreates its macOS account and home folder, and resets that account\'s app permissions and settings. Files in the GhostDesk workspace are kept. Your own Mac account and desktop are never touched.');
    if (!ok) return;
    changePassword(true);
  }

  /* ---------- Data flow ---------- */

  function schedulePoll() {
    if (state.pollTimer) clearTimeout(state.pollTimer);
    state.pollTimer = setTimeout(refresh, state.connected ? POLL_MS : 3000);
  }

  function selectionExists(key) {
    if (key === 'host') return true;
    return Boolean(monitorById(key));
  }

  function refresh() {
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
    if (document.hidden) {
      schedulePoll();
      return;
    }
    var active = state.selectedKey && state.selectedKey !== 'host' ? encodeURIComponent(state.selectedKey) : '';
    fetch('/api/state?active=' + active, {
      cache: 'no-store',
      headers: { 'X-GhostDesk-Token': token },
    })
      .then(function (res) {
        if (res.status === 403) {
          var denied = new Error('UI link expired – reopen GhostDesk Sessions');
          denied.friendly = 'Link expired – reopen the app';
          throw denied;
        }
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (data) {
        if (!data || !Array.isArray(data.monitors)) throw new Error('Bad response');
        state.connected = true;
        state.host = data.host || {};
        state.monitor0 = data.monitor0 || {};
        state.monitors = data.monitors;
        state.safeAllocatable = data.safe_allocatable_gib;
        state.reserveGib = data.reserve_gib;
        if (!selectionExists(state.selectedKey)) {
          var def = null;
          state.monitors.forEach(function (m) { if (!def && m.default) def = m; });
          if (!def && state.monitors.length) def = state.monitors[0];
          state.selectedKey = def ? String(def.id) : 'host';
        }
        renderAll();
      })
      .catch(function () {
        state.connected = false;
        els.sessionList.classList.add('is-stale');
        renderDock();
      })
      .finally(schedulePoll);
  }

  function selectKey(key) {
    if (state.selectedKey === key) return;
    state.selectedKey = key;
    renderAll();
    refresh();
  }

  function runAction(action) {
    if (state.busy) return;
    if (isHostSelected()) return;
    var m = selectedVirtual();
    if (!m) return;
    var key = String(m.id);
    if (action === 'remove') {
      var ok = window.confirm('Remove "' + m.name + '" (Monitor ' + m.id + ')?\n\nThis stops it and deletes its files. Your own desktop is never touched.');
      if (!ok) return;
    }
    state.busy = { action: action, key: key };
    renderDock();
    apiPost('/api/monitors/' + encodeURIComponent(key) + '/action', { action: action })
      .then(function () {
        if (action === 'view') showToast('Showing ' + m.name + '.', false);
        else if (action === 'boot') showToast('Starting ' + m.name + '. Sign in as ' + (m.user || ('ghostdesk' + m.id)) + '; choose Log In if asked.', false);
        else if (action === 'hide') showToast('Screens hidden. Monitors keep running.', false);
        else if (action === 'use') showToast(m.name + ' is now the default monitor.', false);
        else if (action === 'shutdown') showToast('Stopped ' + m.name + '. Its memory is free again.', false);
        else if (action === 'remove') showToast('Removed ' + m.name + '.', false);
      })
      .catch(function (err) {
        showToast(err && err.message ? err.message : 'That did not work. Please try again.', true);
      })
      .finally(function () {
        state.busy = null;
        renderDock();
        refresh();
      });
  }

  function renameSelected() {
    var m = selectedVirtual();
    if (!m || state.busy) return;
    var name = els.renameInput.value.trim();
    if (!name) {
      showToast('The name cannot be empty.', true);
      return;
    }
    if (name === m.name) {
      showToast('The name did not change.', false);
      return;
    }
    state.busy = { action: 'rename', key: String(m.id) };
    renderDock();
    els.btnRename.disabled = true;
    apiPost('/api/monitors/' + encodeURIComponent(String(m.id)) + '/action', { action: 'rename', name: name })
      .then(function () {
        showToast('Renamed to "' + name + '".', false);
        els.renameInput.blur();
      })
      .catch(function (err) {
        showToast(err && err.message ? err.message : 'Rename failed.', true);
      })
      .finally(function () {
        state.busy = null;
        els.btnRename.disabled = false;
        renderDock();
        refresh();
      });
  }

  /* ---------- Wiring ---------- */

  els.btnView.addEventListener('click', function () {
    runAction(els.btnView.dataset.action === 'boot' ? 'boot' : 'view');
  });
  els.btnHide.addEventListener('click', function () { runAction('hide'); });
  els.btnStop.addEventListener('click', function () { runAction('shutdown'); });
  els.btnUse.addEventListener('click', function () { runAction('use'); });
  els.btnRemove.addEventListener('click', function () { runAction('remove'); });
  els.btnRename.addEventListener('click', renameSelected);
  els.renameInput.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') renameSelected();
  });

  els.btnAdd.addEventListener('click', openModal);
  els.modalClose.addEventListener('click', closeModal);
  els.modal.addEventListener('click', function (e) {
    if (e.target === els.modal) closeModal();
  });
  els.btnCreate.addEventListener('click', createMonitor);
  els.addResolution.addEventListener('change', function () {
    els.customResField.hidden = els.addResolution.value !== 'custom';
    schedulePlan();
  });
  els.addProfile.addEventListener('change', schedulePlan);
  els.addHidpi.addEventListener('change', schedulePlan);
  els.addCustomRes.addEventListener('input', schedulePlan);
  els.setRandomPw.addEventListener('change', function () {
    els.setMacPwField.hidden = els.setRandomPw.checked;
    clearPasswordResult();
  });
  els.setMacPw.addEventListener('input', clearPasswordResult);
  els.btnPassword.addEventListener('click', function () { changePassword(false); });
  els.btnClearPassword.addEventListener('click', clearPassword);
  els.btnRebuild.addEventListener('click', rebuildAccount);
  els.setMacPw.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') {
      e.preventDefault();
      changePassword(false);
    }
  });

  document.addEventListener('keydown', function (e) {
    if (!els.modal.hidden) {
      if (e.key === 'Escape') {
        e.preventDefault();
        closeModal();
      }
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    var tag = (e.target && e.target.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if (/^[0-9]$/.test(e.key)) {
      var key = e.key === '0' ? 'host' : e.key;
      if (selectionExists(key)) {
        selectKey(key);
        e.preventDefault();
      }
      return;
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight' || e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
      var keys = allKeys();
      if (!keys.length) return;
      var idx = keys.indexOf(state.selectedKey);
      var forward = e.key === 'ArrowDown' || e.key === 'ArrowRight';
      idx = forward ? (idx + 1) % keys.length : (idx - 1 + keys.length) % keys.length;
      selectKey(keys[idx]);
      e.preventDefault();
    }
  });

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) refresh();
  });

  renderAll();
  refresh();
})();
