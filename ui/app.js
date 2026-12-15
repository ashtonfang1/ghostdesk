(function () {
  'use strict';

  var POLL_MS = 2000;
  var tokenMeta = document.querySelector('meta[name="ghostdesk-token"]');
  var token = tokenMeta ? tokenMeta.getAttribute('content') || '' : '';

  var SVG_LINE = 'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"';
  var ICONS = {
    star: '<svg ' + SVG_LINE + '><path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9L12 3Z"/></svg>',
    eye: '<svg ' + SVG_LINE + '><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>',
    play: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M7 5l12 7-12 7V5Z"/></svg>',
    plus: '<svg ' + SVG_LINE + '><path d="M12 5v14M5 12h14"/></svg>',
    chip: '<svg ' + SVG_LINE + '><rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2.5v3M15 2.5v3M9 18.5v3M15 18.5v3M2.5 9h3M2.5 15h3M18.5 9h3M18.5 15h3"/></svg>',
    shield: '<svg ' + SVG_LINE + '><path d="M12 3l7 3v5c0 4.5-3 8.4-7 10-4-1.6-7-5.5-7-10V6l7-3Z"/></svg>'
  };

  var state = {
    host: {},
    monitor0: null,
    monitors: [],
    selectedKey: null,
    busy: null,
    connected: false,
    serverOffset: 0,
    pollTimer: null,
    toastTimer: null,
    planSeq: 0,
    planFits: false,
    planTimer: null,
    creating: false,
    created: false,
  };

  var cards = {};

  function $(id) {
    return document.getElementById(id);
  }

  var els = {
    sessionList: $('session-list'),
    ramTotal: $('ram-total'),
    ramUsed: $('ram-used'),
    ramReserve: $('ram-reserve'),
    ramUsedLabel: $('ram-used-label'),
    ramReserveLabel: $('ram-reserve-label'),
    ramSafeLabel: $('ram-safe-label'),
    pressurePill: $('pressure-pill'),
    dockAvatar: $('dock-avatar'),
    dockEyebrow: $('dock-eyebrow'),
    dockName: $('dock-name'),
    dockStatus: $('dock-status'),
    btnAdd: $('btn-add'),
    btnHide: $('btn-hide'),
    btnUse: $('btn-use'),
    btnUseLabel: $('btn-use-label'),
    btnStop: $('btn-stop'),
    btnStopLabel: $('btn-stop-label'),
    btnRemove: $('btn-remove'),
    btnRemoveLabel: $('btn-remove-label'),
    btnView: $('btn-view'),
    btnViewLabel: $('btn-view-label'),
    previewUpdated: $('preview-updated'),
    previewSize: $('preview-size'),
    detailGrid: $('detail-grid'),
    jobsList: $('jobs-list'),
    jobsCount: $('jobs-count'),
    renamePanel: $('rename-panel'),
    renameInput: $('rename-input'),
    btnRename: $('btn-rename'),
    refreshState: $('refresh-state'),
    refreshText: $('refresh-text'),
    btnHideLabel: $('btn-hide-label'),
    hintText: $('hint-text'),
    toast: $('toast'),
    modal: $('modal-backdrop'),
    modalClose: $('modal-close'),
    addName: $('add-name'),
    addResolution: $('add-resolution'),
    addCustomRes: $('add-custom-res'),
    customResField: $('custom-res-field'),
    addProfile: $('add-profile'),
    addHidpi: $('add-hidpi'),
    planState: $('plan-state'),
    planOutput: $('plan-output'),
    createResult: $('create-result'),
    btnPlan: $('btn-plan'),
    btnCreate: $('btn-create'),
  };

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function icon(name) {
    var span = el('span', 'ico ico-' + name);
    span.innerHTML = ICONS[name] || '';
    return span;
  }

  function esc(value) {
    return String(value === undefined || value === null ? '' : value);
  }

  function gib(value) {
    var n = Number(value);
    if (!isFinite(n) || n < 0) n = 0;
    return n.toFixed(2);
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

  function artFor(key, m) {
    if (key === 'host') return '/assets/room-host.svg';
    var id = m ? Number(m.id) || 1 : 1;
    return id % 2 === 1 ? '/assets/room-general.svg' : '/assets/room-hackathon.svg';
  }

  function avatarFor(key, m) {
    if (key === 'host') return '/assets/avatar-host.svg';
    var id = m ? Number(m.id) || 1 : 1;
    return id % 2 === 1 ? '/assets/avatar-general.svg' : '/assets/avatar-hackathon.svg';
  }

  function toneFor(key, m) {
    if (key === 'host') return 'tone-host';
    var id = m ? Number(m.id) || 1 : 1;
    return id % 2 === 0 ? 'tone-1' : 'tone-0';
  }

  function viewerLabel(raw) {
    var v = String(raw || '').toUpperCase();
    if (v.indexOf('HIDDEN') !== -1) return 'Hidden';
    if (v.indexOf('VISIBLE') !== -1) return 'Visible';
    if (v.indexOf('CLOSED') !== -1 || !v) return 'Closed';
    return String(raw);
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

  /* ---------- RAM bar ---------- */

  function renderRam() {
    var h = state.host || {};
    var total = Number(h.total_gib) || 0;
    var used = Number(h.used_gib) || 0;
    var safe = Number(state.safeAllocatable) || 0;
    var reserve = Number(state.reserveGib);
    if (!isFinite(reserve) || reserve <= 0) reserve = 2.0;
    var pressure = String(h.pressure || 'NORMAL').toUpperCase();

    els.ramTotal.textContent = total > 0
      ? gib(total) + ' GiB unified memory · ' + gib(h.available_gib || 0) + ' GiB available'
      : 'Reading memory…';
    var usedPct = total > 0 ? Math.min(100, Math.max(0, used / total * 100)) : 0;
    var reservePct = total > 0 ? Math.min(100 - usedPct, Math.max(0, reserve / total * 100)) : 0;
    els.ramUsed.style.width = usedPct.toFixed(2) + '%';
    els.ramReserve.style.width = reservePct.toFixed(2) + '%';
    els.ramUsedLabel.textContent = 'Used ' + gib(used) + ' GiB';
    els.ramReserveLabel.textContent = 'Safety reserve ' + gib(reserve) + ' GiB';
    els.ramSafeLabel.textContent = 'Safe available ' + gib(safe) + ' GiB';

    els.pressurePill.className = 'pressure-pill ' + (pressure === 'CRITICAL' ? 'critical' : (pressure === 'WARN' ? 'warn' : 'normal'));
    els.pressurePill.textContent = 'Pressure: ' + pressure;
  }

  /* ---------- Cards ---------- */

  function buildCardBase(key, s) {
    var isHost = key === 'host';
    var card = el(isHost ? 'button' : 'button', 'session-card ' + toneFor(key, s));
    card.type = 'button';
    card.dataset.key = key;

    var media = el('span', 'card-media');
    var art = el('img', 'card-art');
    art.alt = '';
    art.draggable = false;
    art.src = artFor(key, s);
    var shot = el('img', 'card-shot');
    shot.alt = '';
    shot.draggable = false;
    shot.hidden = true;
    var shade = el('span', 'card-shade');
    shade.setAttribute('aria-hidden', 'true');

    var top = el('span', 'card-top');
    var num = el('span', 'card-number');
    num.textContent = String(isHost ? 0 : s.id);
    var badges = el('span', 'card-badges');
    var def = el('span', 'badge badge-default');
    def.hidden = true;
    def.append(icon('star'), document.createTextNode('Default'));
    var hostBadge = el('span', 'badge badge-host');
    hostBadge.hidden = !isHost;
    hostBadge.append(icon('shield'), document.createTextNode('Protected'));
    var stat = el('span', 'badge badge-status');
    var statDot = el('span', 'status-dot');
    var statText = el('span', 'badge-status-text');
    stat.append(statDot, statText);
    badges.append(def, hostBadge, stat);
    top.append(num, badges);

    var wait = el('span', 'card-wait');
    wait.hidden = true;
    var waitDot = el('span', 'wait-dot');
    var waitText = el('span', null, 'Peeking…');
    wait.append(waitDot, waitText);

    var bottom = el('span', 'card-bottom');
    var avatar = el('img', 'card-avatar');
    avatar.alt = '';
    avatar.draggable = false;
    avatar.src = avatarFor(key, s);
    var names = el('span', 'card-names');
    var name = el('span', 'card-name');
    var sub = el('span', 'card-job');
    var subIcon = el('span');
    subIcon.innerHTML = isHost ? ICONS.chip : ICONS.play;
    var subText = el('span');
    sub.append(subIcon, subText);
    names.append(name, sub);
    var looking = el('span', 'card-looking');
    looking.append(icon('eye'), document.createTextNode('Viewing'));
    bottom.append(avatar, names, looking);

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
      subText: subText,
      shotError: '',
    };
  }

  function setWaitState(c, mode) {
    var isError = mode === 'error';
    c.wait.classList.toggle('is-error', isError);
    c.waitDot.hidden = isError;
    c.waitText.textContent = isError ? 'Preview unavailable' : 'Peeking…';
  }

  function updateHostCard(c) {
    var m0 = state.monitor0 || {};
    var selected = state.selectedKey === 'host';
    c.card.className = 'session-card tone-host host-card selected-fix' + (selected ? ' selected' : '');
    c.card.setAttribute('aria-pressed', selected ? 'true' : 'false');
    c.card.setAttribute('aria-label', 'Monitor 0, Original Session, protected host desktop' + (selected ? ', viewing' : ''));
    c.name.textContent = 'Original Session';
    c.subText.textContent = 'Host desktop · ' + gib(m0.live_gib) + ' GiB live';
    c.subText.title = m0.display_summary || '';
    c.stat.className = 'badge badge-status on';
    c.statText.textContent = 'Active';
    c.def.hidden = true;
    c.shot.hidden = true;
    c.wait.hidden = true;
  }

  function updateVirtualCard(c, m) {
    var selected = String(m.id) === String(state.selectedKey);
    c.card.className = 'session-card ' + toneFor(String(m.id), m) + (selected ? ' selected' : '') + (m.online ? '' : ' offline');
    c.card.setAttribute('aria-pressed', selected ? 'true' : 'false');
    c.card.setAttribute('aria-label', esc(m.name) + ', ' + (m.online ? 'running' : 'offline') + (selected ? ', viewing' : ''));
    c.num.textContent = String(m.id);
    c.name.textContent = m.name;

    var avatar = avatarFor(String(m.id), m);
    if (c.avatar.dataset.src !== avatar) {
      c.avatar.dataset.src = avatar;
      c.avatar.src = avatar;
    }
    var art = artFor(String(m.id), m);
    if (c.art.dataset.src !== art) {
      c.art.dataset.src = art;
      c.art.src = art;
    }

    c.stat.className = 'badge badge-status ' + (m.online ? 'on' : 'off');
    c.statText.textContent = m.online ? 'On' : 'Off';
    c.def.hidden = !m.default;

    var running = runningJobs(m);
    if (running) c.subText.textContent = running + (running === 1 ? ' job' : ' jobs') + ' · ' + gib(m.live_gib) + ' GiB';
    else if (m.online) c.subText.textContent = 'Live ' + gib(m.live_gib) + ' / ' + gib(m.reserved_gib) + ' GiB';
    else c.subText.textContent = esc(m.resolution) + ' · ' + gib(m.reserved_gib) + ' GiB reserved';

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
  }

  function makeAddCard() {
    var card = el('button', 'add-card');
    card.type = 'button';
    card.setAttribute('aria-label', 'Add monitor');
    var iconWrap = el('span', 'add-icon');
    iconWrap.innerHTML = ICONS.plus;
    var title = el('strong', null, 'Add monitor');
    var sub = el('span', null, 'RAM-gated · starts at ~1.95 GiB for 1080p light');
    card.append(iconWrap, title, sub);
    card.addEventListener('click', openModal);
    return card;
  }

  var addCardNode = null;

  function renderCards() {
    var order = [];
    var seen = {};
    var hostRef = cards.host;
    if (!hostRef) {
      hostRef = buildCardBase('host', null);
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
        c = buildCardBase(key, m);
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

    if (!addCardNode) addCardNode = makeAddCard();
    order.push(addCardNode);

    order.forEach(function (node, index) {
      var at = els.sessionList.children[index];
      if (at !== node) els.sessionList.insertBefore(node, at || null);
    });
    while (els.sessionList.children.length > order.length) {
      els.sessionList.removeChild(els.sessionList.lastChild);
    }
    els.sessionList.classList.remove('is-stale');
  }

  /* ---------- Action dock ---------- */

  function renderDock() {
    var busy = state.busy;
    if (isHostSelected()) {
      var m0 = state.monitor0 || {};
      var hostAvatar = '/assets/avatar-host.svg';
      if (els.dockAvatar.dataset.src !== hostAvatar) {
        els.dockAvatar.dataset.src = hostAvatar;
        els.dockAvatar.src = hostAvatar;
      }
      els.dockEyebrow.textContent = 'Monitor 0 · protected';
      els.dockName.textContent = 'Original Session — Host Console';
      els.dockStatus.hidden = false;
      els.dockStatus.className = 'status-pill host';
      els.dockStatus.textContent = 'Read-only';
      els.btnView.disabled = true;
      els.btnViewLabel.textContent = 'Open screen';
      els.btnUse.disabled = true;
      els.btnUse.classList.remove('is-default');
      els.btnUseLabel.textContent = 'Make default';
      els.btnHide.disabled = true;
      els.btnHideLabel.textContent = 'Hide screens';
      els.btnStop.disabled = true;
      els.btnStopLabel.textContent = 'Stop';
      els.btnRemove.disabled = true;
      els.btnRemoveLabel.textContent = 'Remove';
      return;
    }

    var m = selectedVirtual();
    if (!m) {
      var ghost = '/assets/ghost.png';
      if (els.dockAvatar.dataset.src !== ghost) {
        els.dockAvatar.dataset.src = ghost;
        els.dockAvatar.src = ghost;
      }
      els.dockEyebrow.textContent = 'Looking at';
      els.dockName.textContent = state.connected ? 'No monitor selected' : '…';
      els.dockStatus.hidden = true;
      els.btnView.disabled = true;
      els.btnViewLabel.textContent = 'Open screen';
      els.btnUse.disabled = true;
      els.btnUse.classList.remove('is-default');
      els.btnUseLabel.textContent = 'Make default';
      els.btnHide.disabled = true;
      els.btnHideLabel.textContent = 'Hide screens';
      els.btnStop.disabled = true;
      els.btnStopLabel.textContent = 'Stop';
      els.btnRemove.disabled = true;
      els.btnRemoveLabel.textContent = 'Remove';
      return;
    }

    var key = String(m.id);
    var avatar = avatarFor(key, m);
    if (els.dockAvatar.dataset.src !== avatar) {
      els.dockAvatar.dataset.src = avatar;
      els.dockAvatar.src = avatar;
    }
    els.dockEyebrow.textContent = 'Monitor ' + m.id + ' · ' + m.profile;
    els.dockName.textContent = m.name;
    els.dockStatus.hidden = false;
    els.dockStatus.className = 'status-pill ' + (m.online ? 'on' : 'off');
    els.dockStatus.textContent = m.online ? 'On' : 'Off';

    var busyHere = busy && busy.key === key ? busy.action : '';
    var viewAction = m.online ? 'view' : 'boot';
    els.btnView.disabled = Boolean(busy);
    if (busyHere === 'view') els.btnViewLabel.textContent = 'Opening…';
    else if (busyHere === 'boot') els.btnViewLabel.textContent = 'Starting…';
    else els.btnViewLabel.textContent = m.online ? 'Open screen' : 'Start monitor';
    els.btnView.dataset.action = viewAction;

    els.btnUse.disabled = Boolean(busy) || Boolean(m.default);
    els.btnUse.classList.toggle('is-default', Boolean(m.default));
    els.btnUseLabel.textContent = m.default ? 'Default' : (busyHere === 'use' ? 'Setting…' : 'Make default');

    els.btnHide.disabled = Boolean(busy) || !m.online;
    els.btnHideLabel.textContent = busyHere === 'hide' ? 'Hiding…' : 'Hide screens';

    els.btnStop.disabled = Boolean(busy) || !m.online;
    els.btnStopLabel.textContent = busyHere === 'shutdown' ? 'Stopping…' : 'Stop';

    els.btnRemove.disabled = Boolean(busy);
    els.btnRemoveLabel.textContent = busyHere === 'remove' ? 'Removing…' : 'Remove';
  }

  /* ---------- Preview info, details, jobs ---------- */

  function updatePreviewMeta() {
    if (isHostSelected()) {
      els.previewUpdated.textContent = 'Monitor 0 is your live host desktop';
      els.previewSize.textContent = (state.monitor0 && state.monitor0.display_summary) || '–';
      return;
    }
    var m = selectedVirtual();
    if (!m) {
      els.previewUpdated.textContent = 'No preview yet';
      els.previewSize.textContent = '–';
      return;
    }
    var c = cards[String(m.id)];
    if (c && c.shot && !c.shot.hidden && c.shot.naturalWidth) {
      els.previewSize.textContent = c.shot.naturalWidth + '×' + c.shot.naturalHeight;
    } else {
      els.previewSize.textContent = esc(m.resolution) + (m.hidpi ? ' HiDPI' : '');
    }
    if (!m.online) {
      els.previewUpdated.textContent = 'Monitor is offline';
      return;
    }
    var pv = m.preview || {};
    if (!pv.available || !pv.url || pv.error) {
      els.previewUpdated.textContent = pv.error ? 'Preview unavailable: ' + pv.error : 'No preview yet';
      return;
    }
    var nowServer = Date.now() / 1000 + state.serverOffset;
    var age = Math.max(0, nowServer - (pv.updated_at || 0));
    if (age < 2) els.previewUpdated.textContent = 'Preview updated just now';
    else if (age < 60) els.previewUpdated.textContent = 'Preview updated ' + Math.floor(age) + 's ago';
    else els.previewUpdated.textContent = 'Preview updated ' + Math.floor(age / 60) + 'm ago';
  }

  function detailTile(label, value, options) {
    var opts = options || {};
    var tile = el('div', 'detail-tile');
    tile.append(el('span', 'detail-label', label));
    var val = el('span', 'detail-value' + (opts.mono ? ' mono' : ''));
    if (typeof opts.dot === 'boolean') {
      val.append(el('span', 'status-dot' + (opts.dot ? ' online' : '')));
    }
    val.append(document.createTextNode(value));
    if (opts.title) val.title = String(opts.title);
    tile.append(val);
    return tile;
  }

  function renderDetails() {
    els.detailGrid.replaceChildren();
    if (isHostSelected()) {
      var m0 = state.monitor0 || {};
      els.renamePanel.hidden = true;
      els.detailGrid.append(
        detailTile('Status', 'ACTIVE (Original Session — Protected)', { dot: true }),
        detailTile('Console user', esc(m0.user) + (m0.uid ? ' (uid ' + m0.uid + ')' : ''), { mono: true }),
        detailTile('Live RAM', gib(m0.live_gib) + ' GiB'),
        detailTile('Displays', esc(m0.display_summary || 'unavailable')),
        detailTile('Protection', 'Read-only · never stopped, hidden, resized or removed'),
        detailTile('Role', 'Monitor 0 · primary host desktop')
      );
      return;
    }
    var m = selectedVirtual();
    if (!m) {
      els.renamePanel.hidden = true;
      els.detailGrid.append(el('p', 'detail-empty', 'Monitor details show up here once GhostDesk is reachable.'));
      return;
    }
    var jobs = m.jobs || [];
    var running = runningJobs(m);
    els.renamePanel.hidden = false;
    if (document.activeElement !== els.renameInput) {
      els.renameInput.value = m.name;
    }
    els.detailGrid.append(
      detailTile('Status', m.online ? 'Running' : 'Offline', { dot: m.online }),
      detailTile('User', m.user, { mono: true }),
      detailTile('Screen', m.online ? (m.display || 'Active') : 'Offline'),
      detailTile('Profile', esc(m.profile) + ' · ' + esc(m.resolution) + (m.hidpi ? ' HiDPI' : '')),
      detailTile('Live RAM', gib(m.live_gib) + ' GiB'),
      detailTile('Reserved RAM', gib(m.reserved_gib) + ' GiB'),
      detailTile('Live link', m.tunnel ? '127.0.0.1:' + m.tunnel_port + ' → 5900' : 'Stopped', { dot: m.tunnel }),
      detailTile('Viewer window', viewerLabel(m.viewer), { dot: String(m.viewer || '').toUpperCase().indexOf('VISIBLE') !== -1 }),
      detailTile('Sleep guard', m.sleep_guard ? 'On' : 'Off', { dot: m.sleep_guard }),
      detailTile('Jobs running', running + ' of ' + jobs.length),
      detailTile('Folder', m.workspace, { mono: true, title: m.workspace })
    );
  }

  function renderJobs() {
    els.jobsList.replaceChildren();
    if (isHostSelected()) {
      els.jobsCount.textContent = '0';
      els.jobsList.append(el('p', 'jobs-empty', 'Monitor 0 is your own desktop, so GhostDesk never runs jobs on it.'));
      return;
    }
    var m = selectedVirtual();
    var jobs = (m && m.jobs) || [];
    els.jobsCount.textContent = String(jobs.length);
    if (!jobs.length) {
      els.jobsList.append(el('p', 'jobs-empty', m && m.online ? 'No jobs set up for this monitor yet.' : 'Start this monitor to run jobs on it.'));
      return;
    }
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

  function updateHint() {
    if (isHostSelected()) {
      els.hintText.textContent = 'Monitor 0 is your Mac\'s primary desktop. It is read-only and protected — GhostDesk only reads its status.';
      return;
    }
    var m = selectedVirtual();
    if (m && !m.online) {
      els.hintText.textContent = 'Offline. Click "Start monitor" (RAM-gated) or run: ghostdesk -m ' + m.id + ' boot';
    } else if (m) {
      els.hintText.textContent = 'Clicking a monitor only looks at it. Nothing changes until you press a button.';
    } else {
      els.hintText.textContent = 'Clicking a monitor only looks at it. Nothing changes until you press a button.';
    }
  }

  function renderAll() {
    renderRam();
    renderCards();
    renderDock();
    updateHint();
    renderDetails();
    renderJobs();
    updatePreviewMeta();
  }

  /* ---------- Add monitor modal ---------- */

  function addPayload() {
    var res = els.addResolution.value;
    if (res === 'custom') res = els.addCustomRes.value.trim();
    return {
      resolution: res,
      profile: els.addProfile.value,
      hidpi: Boolean(els.addHidpi.checked),
      name: els.addName.value.trim(),
    };
  }

  function setPlanState(kind, text) {
    els.planState.className = 'plan-state ' + kind;
    els.planState.textContent = text;
  }

  function runPlan() {
    state.planSeq += 1;
    var seq = state.planSeq;
    state.planFits = false;
    state.created = false;
    els.btnCreate.disabled = true;
    els.btnCreate.textContent = 'Create monitor';
    els.createResult.hidden = true;
    els.createResult.textContent = '';
    setPlanState('waiting', 'Checking…');
    els.planOutput.textContent = 'Checking live RAM and comparing against the host safety reserve…';
    var payload = addPayload();
    payload.action = 'plan';
    fetch('/api/monitors', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-GhostDesk-Token': token },
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          return { ok: res.ok, status: res.status, data: data };
        });
      })
      .then(function (result) {
        if (seq !== state.planSeq) return;
        var data = result.data || {};
        if (!result.ok || !data.ok) {
          setPlanState('fail', 'Check failed');
          els.planOutput.textContent = data.error || ('Could not check RAM (HTTP ' + result.status + ')');
          return;
        }
        els.planOutput.textContent = data.output || '(no output)';
        state.planFits = Boolean(data.fits);
        if (data.fits) {
          setPlanState('ok', 'Fits in safe RAM');
          els.btnCreate.disabled = false;
        } else {
          setPlanState('fail', 'Does not fit right now');
          els.btnCreate.disabled = true;
        }
      })
      .catch(function (err) {
        if (seq !== state.planSeq) return;
        setPlanState('fail', 'Check failed');
        els.planOutput.textContent = (err && err.message) || 'Could not reach GhostDesk CLI';
      });
  }

  function schedulePlan() {
    if (state.planTimer) clearTimeout(state.planTimer);
    state.planTimer = setTimeout(runPlan, 280);
  }

  function openModal() {
    els.modal.hidden = false;
    els.createResult.hidden = true;
    els.createResult.textContent = '';
    els.createResult.className = 'create-result';
    state.creating = false;
    state.created = false;
    els.btnPlan.disabled = false;
    els.btnCreate.textContent = 'Create monitor';
    els.btnCreate.disabled = true;
    els.addCustomRes.value = '';
    els.customResField.hidden = els.addResolution.value !== 'custom';
    setPlanState('waiting', 'Checking…');
    setTimeout(function () { els.addName.focus(); }, 30);
    runPlan();
  }

  function closeModal() {
    if (state.creating) return;
    els.modal.hidden = true;
    els.planSeq += 1;
    els.createResult.hidden = true;
    els.createResult.textContent = '';
  }

  function createMonitor() {
    if (state.created) {
      closeModal();
      return;
    }
    if (!state.planFits || state.creating) return;
    state.creating = true;
    var payload = addPayload();
    payload.action = 'create';
    els.btnPlan.disabled = true;
    els.btnCreate.disabled = true;
    els.btnCreate.textContent = 'Creating…';
    setPlanState('waiting', 'Creating…');
    fetch('/api/monitors', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-GhostDesk-Token': token },
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          return { ok: res.ok, status: res.status, data: data };
        });
      })
      .then(function (result) {
        state.creating = false;
        var data = result.data || {};
        if (!result.ok || !data.ok) {
          setPlanState('fail', 'Not created');
          els.createResult.hidden = false;
          els.createResult.className = 'create-result error';
          els.createResult.textContent = data.error || ('Could not create monitor (HTTP ' + result.status + ')');
          els.btnCreate.textContent = 'Create monitor';
          els.btnCreate.disabled = !state.planFits;
          els.btnPlan.disabled = false;
          showToast('Monitor was not created', true);
          return;
        }
        state.created = true;
        setPlanState('ok', 'Created');
        els.createResult.hidden = false;
        els.createResult.className = 'create-result success';
        var pre = el('pre', 'create-output', data.output || 'Monitor created.');
        els.createResult.append(el('strong', null, 'Monitor created'), pre);
        els.btnPlan.disabled = true;
        els.btnCreate.textContent = 'Done';
        els.btnCreate.disabled = false;
        els.planSeq += 1;
        showToast('Monitor created. It will appear in the list.', false);
        refresh();
      })
      .catch(function (err) {
        state.creating = false;
        setPlanState('fail', 'Not created');
        els.createResult.hidden = false;
        els.createResult.className = 'create-result error';
        els.createResult.textContent = (err && err.message) || 'Could not reach GhostDesk CLI';
        els.btnCreate.textContent = 'Create monitor';
        els.btnCreate.disabled = !state.planFits;
        els.btnPlan.disabled = false;
        showToast('Monitor was not created', true);
      });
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
        state.serverOffset = (data.server_time || Date.now() / 1000) - Date.now() / 1000;
        state.host = data.host || {};
        state.monitor0 = data.monitor0 || {};
        state.monitors = data.monitors;
        state.safeAllocatable = data.safe_allocatable_gib;
        state.reserveGib = data.reserve_gib;
        state.defaultMonitorId = data.default_monitor_id;
        if (!selectionExists(state.selectedKey)) {
          var def = null;
          state.monitors.forEach(function (m) { if (!def && m.default) def = m; });
          if (!def && state.monitors.length) def = state.monitors[0];
          state.selectedKey = def ? String(def.id) : 'host';
        }
        els.refreshState.className = 'live-pill';
        els.refreshText.textContent = 'Live · read-only';
        els.refreshState.title = 'Previews refresh only while this window is visible.';
        renderAll();
      })
      .catch(function (err) {
        state.connected = false;
        els.refreshState.className = 'live-pill offline';
        els.refreshText.textContent = (err && err.friendly) || 'Reconnecting…';
        els.refreshState.title = (err && err.message) || 'UI server offline – retrying';
        els.sessionList.classList.add('is-stale');
        renderDock();
        updateHint();
      })
      .finally(schedulePoll);
  }

  function selectKey(key) {
    if (state.selectedKey === key) return;
    state.selectedKey = key;
    renderAll();
    refresh();
  }

  function actionEndpoint(m, action) {
    return '/api/monitors/' + encodeURIComponent(String(m.id)) + '/action';
  }

  function runAction(action) {
    if (state.busy) return;
    if (isHostSelected()) return;
    var m = selectedVirtual();
    if (!m) return;
    var key = String(m.id);
    if (action === 'remove') {
      var ok = window.confirm('Remove Monitor ' + m.id + ' ("' + m.name + '")?\n\nThis stops its jobs, removes its tunnel and LaunchAgent, and deletes its state folder. Monitor 0 is never touched.');
      if (!ok) return;
    }
    state.busy = { action: action, key: key };
    renderDock();
    var body = { action: action };
    fetch(actionEndpoint(m, action), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-GhostDesk-Token': token },
      body: JSON.stringify(body),
    })
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok || !data.ok) throw new Error(data.error || ('Request failed (' + res.status + ')'));
          return data;
        });
      })
      .then(function () {
        if (action === 'view') showToast('Opening ' + m.name + '…', false);
        else if (action === 'boot') showToast('Starting ' + m.name + ' — sign in with ghostdesk monitor password ' + m.id + ' if asked.', false);
        else if (action === 'hide') showToast('Screens hidden. Your monitors keep running.', false);
        else if (action === 'use') showToast(m.name + ' is now the default monitor.', false);
        else if (action === 'shutdown') showToast('Stopped ' + m.name + '. Its RAM is freed.', false);
        else if (action === 'remove') showToast('Removed Monitor ' + m.id + '.', false);
      })
      .catch(function (err) {
        showToast(err && err.message ? err.message : 'Something went wrong. Please try again.', true);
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
      showToast('Name cannot be empty.', true);
      return;
    }
    if (name === m.name) {
      showToast('Name is unchanged.', false);
      return;
    }
    state.busy = { action: 'rename', key: String(m.id) };
    renderDock();
    els.btnRename.disabled = true;
    fetch(actionEndpoint(m, 'rename'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-GhostDesk-Token': token },
      body: JSON.stringify({ action: 'rename', name: name }),
    })
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok || !data.ok) throw new Error(data.error || ('Rename failed (' + res.status + ')'));
          return data;
        });
      })
      .then(function () {
        showToast('Renamed Monitor ' + m.id + ' to "' + name + '".', false);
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
  els.btnUse.addEventListener('click', function () { runAction('use'); });
  els.btnStop.addEventListener('click', function () { runAction('shutdown'); });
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
  els.btnPlan.addEventListener('click', runPlan);
  els.btnCreate.addEventListener('click', createMonitor);
  els.addResolution.addEventListener('change', function () {
    els.customResField.hidden = els.addResolution.value !== 'custom';
    schedulePlan();
  });
  els.addProfile.addEventListener('change', schedulePlan);
  els.addHidpi.addEventListener('change', schedulePlan);
  els.addCustomRes.addEventListener('input', schedulePlan);
  els.addName.addEventListener('input', function () { /* name does not affect RAM math */ });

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

  setInterval(updatePreviewMeta, 1000);
  renderAll();
  refresh();
})();
