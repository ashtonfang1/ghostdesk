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
  };

  var state = {
    sessions: [],
    selectedId: null,
    busy: null,
    connected: false,
    serverOffset: 0,
    pollTimer: null,
    toastTimer: null,
  };

  var cards = {};

  function $(id) {
    return document.getElementById(id);
  }

  var els = {
    sessionList: $('session-list'),
    dockAvatar: $('dock-avatar'),
    dockName: $('dock-name'),
    dockStatus: $('dock-status'),
    btnHide: $('btn-hide'),
    btnUse: $('btn-use'),
    btnUseLabel: $('btn-use-label'),
    btnView: $('btn-view'),
    btnViewLabel: $('btn-view-label'),
    previewUpdated: $('preview-updated'),
    previewSize: $('preview-size'),
    detailGrid: $('detail-grid'),
    jobsList: $('jobs-list'),
    jobsCount: $('jobs-count'),
    refreshState: $('refresh-state'),
    refreshText: $('refresh-text'),
    btnHideLabel: $('btn-hide-label'),
    hintText: $('hint-text'),
    toast: $('toast'),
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

  function selectedSession() {
    if (!state.sessions.length) return null;
    for (var i = 0; i < state.sessions.length; i++) {
      if (state.sessions[i].id === state.selectedId) return state.sessions[i];
    }
    return null;
  }

  function runningJobs(s) {
    var count = 0;
    (s.jobs || []).forEach(function (j) {
      if (String(j.state || '').toUpperCase() === 'RUNNING') count += 1;
    });
    return count;
  }

  function isHackathon(s) {
    return s.id === 'hackathontools';
  }

  function artFor(s) {
    return isHackathon(s) ? '/assets/room-hackathon.svg' : '/assets/room-general.svg';
  }

  function avatarFor(s) {
    return isHackathon(s) ? '/assets/avatar-hackathon.svg' : '/assets/avatar-general.svg';
  }

  function toneFor(s) {
    return ((Number(s.number) || 1) - 1) % 2 === 1 ? 'tone-1' : 'tone-0';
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
    }, 4200);
  }

  /* ---------- Session cards ---------- */

  function setWaitState(c, mode) {
    var isError = mode === 'error';
    c.wait.classList.toggle('is-error', isError);
    c.waitDot.hidden = isError;
    c.waitText.textContent = isError ? 'Preview unavailable' : 'Peeking…';
  }

  function makeCard(s) {
    var card = el('button', 'session-card');
    card.type = 'button';
    card.dataset.sessionId = s.id;

    var media = el('span', 'card-media');
    var art = el('img', 'card-art');
    art.alt = '';
    art.draggable = false;
    art.src = artFor(s);
    var shot = el('img', 'card-shot');
    shot.alt = '';
    shot.draggable = false;
    shot.hidden = true;
    var shade = el('span', 'card-shade');
    shade.setAttribute('aria-hidden', 'true');

    var top = el('span', 'card-top');
    var num = el('span', 'card-number');
    var badges = el('span', 'card-badges');
    var def = el('span', 'badge badge-default');
    def.hidden = true;
    def.append(icon('star'), document.createTextNode('Default'));
    var stat = el('span', 'badge badge-status');
    var statDot = el('span', 'status-dot');
    var statText = el('span', 'badge-status-text');
    stat.append(statDot, statText);
    badges.append(def, stat);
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
    avatar.src = avatarFor(s);
    var names = el('span', 'card-names');
    var name = el('span', 'card-name');
    var job = el('span', 'card-job');
    job.hidden = true;
    var jobText = el('span');
    job.append(icon('play'), jobText);
    names.append(name, job);
    var looking = el('span', 'card-looking');
    looking.append(icon('eye'), document.createTextNode('Viewing'));
    bottom.append(avatar, names, looking);

    media.append(art, shot, shade, top, wait, bottom);
    card.append(media);

    var ref = {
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
      job: job,
      jobText: jobText,
      shotError: '',
    };

    shot.addEventListener('load', function () {
      ref.shotError = '';
      if (state.selectedId === s.id) updatePreviewMeta();
    });
    shot.addEventListener('error', function () {
      ref.shotError = shot.dataset.src || '';
      shot.hidden = true;
      ref.wait.hidden = false;
      setWaitState(ref, 'error');
    });
    card.addEventListener('click', function () {
      selectSession(s.id);
    });

    return ref;
  }

  function updateCard(c, s) {
    var selected = s.id === state.selectedId;
    c.card.className = 'session-card ' + toneFor(s) + (selected ? ' selected' : '') + (s.online ? '' : ' offline');
    c.card.setAttribute('aria-pressed', selected ? 'true' : 'false');
    c.card.setAttribute('aria-label', s.label + ', ' + (s.online ? 'running' : 'offline') + (selected ? ', viewing' : ''));
    c.num.textContent = String(s.number);
    c.name.textContent = s.label;

    var avatar = avatarFor(s);
    if (c.avatar.dataset.src !== avatar) {
      c.avatar.dataset.src = avatar;
      c.avatar.src = avatar;
    }
    var art = artFor(s);
    if (c.art.dataset.src !== art) {
      c.art.dataset.src = art;
      c.art.src = art;
    }

    c.stat.className = 'badge badge-status ' + (s.online ? 'on' : 'off');
    c.statText.textContent = s.online ? 'On' : 'Off';
    c.def.hidden = !s.default;

    var running = runningJobs(s);
    c.job.hidden = running === 0;
    if (running) c.jobText.textContent = running + (running === 1 ? ' job' : ' jobs');

    var pv = s.preview || {};
    var shotFailed = Boolean(pv.url && c.shotError === pv.url);
    var hasShot = Boolean(s.online && pv.available && pv.url && !pv.error && !shotFailed);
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
      c.wait.hidden = !s.online;
      if (s.online) setWaitState(c, (pv.error || shotFailed) ? 'error' : 'loading');
    }
  }

  function buildEmpty() {
    var empty = el('div', 'empty');
    var img = el('img');
    img.src = '/assets/ghost.png';
    img.alt = '';
    var title = el('strong');
    var text = el('span');
    empty.append(img, title, text);
    return empty;
  }

  function updateEmpty(empty) {
    var title = empty.querySelector('strong');
    var text = empty.querySelector('span');
    if (state.connected) {
      title.textContent = 'No sessions yet';
      text.textContent = 'Run ./install.sh in the GhostDesk folder to set up your two sessions.';
    } else {
      title.textContent = 'Looking for sessions…';
      text.textContent = 'Talking to GhostDesk on this Mac.';
    }
  }

  function renderSessions() {
    var seen = {};
    var index = 0;
    state.sessions.forEach(function (s) {
      seen[s.id] = true;
      var c = cards[s.id];
      if (!c) {
        c = makeCard(s);
        cards[s.id] = c;
      }
      updateCard(c, s);
      var at = els.sessionList.children[index];
      if (at !== c.card) els.sessionList.insertBefore(c.card, at || null);
      index += 1;
    });
    Object.keys(cards).forEach(function (id) {
      if (!seen[id]) {
        var stale = cards[id].card;
        if (stale.parentNode) stale.parentNode.removeChild(stale);
        delete cards[id];
      }
    });

    var empty = els.sessionList.querySelector('.empty');
    if (!state.sessions.length) {
      if (!empty) {
        empty = buildEmpty();
        els.sessionList.append(empty);
      }
      updateEmpty(empty);
    } else if (empty) {
      empty.remove();
    }
  }

  /* ---------- Action dock ---------- */

  function renderDock() {
    var busy = state.busy;
    var s = selectedSession();
    if (!s) {
      var ghost = '/assets/ghost.png';
      if (els.dockAvatar.dataset.src !== ghost) {
        els.dockAvatar.dataset.src = ghost;
        els.dockAvatar.src = ghost;
      }
      els.dockName.textContent = state.connected ? 'No session' : '…';
      els.dockStatus.hidden = true;
      els.btnView.disabled = true;
      els.btnViewLabel.textContent = 'Open screen';
      els.btnUse.disabled = true;
      els.btnUse.classList.remove('is-default');
      els.btnUseLabel.textContent = 'Make default';
      els.btnHide.disabled = true;
      els.btnHideLabel.textContent = 'Hide screens';
      return;
    }

    var avatar = avatarFor(s);
    if (els.dockAvatar.dataset.src !== avatar) {
      els.dockAvatar.dataset.src = avatar;
      els.dockAvatar.src = avatar;
    }
    els.dockName.textContent = s.label;
    els.dockStatus.hidden = false;
    els.dockStatus.className = 'status-pill ' + (s.online ? 'on' : 'off');
    els.dockStatus.textContent = s.online ? 'On' : 'Off';

    var busyHere = busy && busy.id === s.id ? busy.action : '';
    els.btnView.disabled = Boolean(busy) || !s.online;
    els.btnViewLabel.textContent = busyHere === 'view' ? 'Opening…' : 'Open screen';
    els.btnUse.disabled = Boolean(busy) || Boolean(s.default);
    els.btnUse.classList.toggle('is-default', Boolean(s.default));
    els.btnUseLabel.textContent = s.default ? 'Default' : (busyHere === 'use' ? 'Setting…' : 'Make default');
    els.btnHide.disabled = Boolean(busy) || !state.sessions.length;
    els.btnHideLabel.textContent = busyHere === 'hide' ? 'Hiding…' : 'Hide screens';
  }

  /* ---------- Preview info, details, jobs ---------- */

  function updatePreviewMeta() {
    var s = selectedSession();
    if (!s) {
      els.previewUpdated.textContent = 'No preview yet';
      els.previewSize.textContent = '–';
      return;
    }
    var c = cards[s.id];
    if (c && c.shot && !c.shot.hidden && c.shot.naturalWidth) {
      els.previewSize.textContent = c.shot.naturalWidth + '×' + c.shot.naturalHeight;
    } else {
      els.previewSize.textContent = '–';
    }
    if (!s.online) {
      els.previewUpdated.textContent = 'Session is offline';
      return;
    }
    var pv = s.preview || {};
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

  function renderDetails(s) {
    els.detailGrid.replaceChildren();
    if (!s) {
      els.detailGrid.append(el('p', 'detail-empty', 'Session details show up here once GhostDesk is reachable.'));
      return;
    }
    var jobs = s.jobs || [];
    var running = runningJobs(s);
    els.detailGrid.append(
      detailTile('Status', s.online ? 'Running' : 'Offline', { dot: s.online }),
      detailTile('User', s.user, { mono: true }),
      detailTile('Screen', s.online ? (s.display || 'Active') : 'Offline'),
      detailTile('Live link', s.tunnel ? '127.0.0.1:' + s.tunnel_port + ' → 5900' : 'Stopped', { dot: s.tunnel }),
      detailTile('Viewer window', viewerLabel(s.viewer), { dot: String(s.viewer || '').toUpperCase().indexOf('VISIBLE') !== -1 }),
      detailTile('Sleep guard', s.sleep_guard ? 'On' : 'Off', { dot: s.sleep_guard }),
      detailTile('Jobs running', running + ' of ' + jobs.length),
      detailTile('Folder', s.workspace, { mono: true, title: s.workspace })
    );
  }

  function renderJobs(s) {
    els.jobsList.replaceChildren();
    var jobs = (s && s.jobs) || [];
    els.jobsCount.textContent = String(jobs.length);
    if (!jobs.length) {
      els.jobsList.append(el('p', 'jobs-empty', 'No jobs set up for this session yet.'));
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
    var s = selectedSession();
    if (s && !s.online) {
      els.hintText.textContent = 'This session is off. Start it in Terminal: ghostdesk --session ' + s.id + ' boot';
    } else {
      els.hintText.textContent = 'Clicking a session only looks at it. Nothing changes until you press a button.';
    }
  }

  function renderAll() {
    renderSessions();
    renderDock();
    updateHint();
    var s = selectedSession();
    renderDetails(s);
    renderJobs(s);
    updatePreviewMeta();
  }

  /* ---------- Data flow ---------- */

  function schedulePoll() {
    if (state.pollTimer) clearTimeout(state.pollTimer);
    state.pollTimer = setTimeout(refresh, state.connected ? POLL_MS : 3000);
  }

  function refresh() {
    if (document.hidden) {
      schedulePoll();
      return;
    }
    var active = state.selectedId ? encodeURIComponent(state.selectedId) : '';
    fetch('/api/sessions?active=' + active, {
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
        if (!data || !Array.isArray(data.sessions)) throw new Error('Bad response');
        state.connected = true;
        state.serverOffset = (data.server_time || Date.now() / 1000) - Date.now() / 1000;
        state.sessions = data.sessions;
        var exists = state.sessions.some(function (s) { return s.id === state.selectedId; });
        if (!exists) {
          var def = null;
          state.sessions.forEach(function (s) { if (!def && s.default) def = s; });
          state.selectedId = def ? def.id : (state.sessions[0] ? state.sessions[0].id : null);
        }
        els.refreshState.className = 'live-pill';
        els.refreshText.textContent = 'Live · read-only';
        els.refreshState.title = 'Previews refresh only while this window is visible.';
        els.sessionList.classList.remove('is-stale');
        renderAll();
      })
      .catch(function (err) {
        state.connected = false;
        els.refreshState.className = 'live-pill offline';
        els.refreshText.textContent = (err && err.friendly) || 'Reconnecting…';
        els.refreshState.title = (err && err.message) || 'UI server offline – retrying';
        els.sessionList.classList.add('is-stale');
        renderSessions();
        renderDock();
        updateHint();
      })
      .finally(schedulePoll);
  }

  function selectSession(id) {
    if (state.selectedId === id) return;
    state.selectedId = id;
    renderAll();
    refresh();
  }

  function runAction(action) {
    var s = selectedSession();
    if (!s || state.busy) return;
    state.busy = { action: action, id: s.id };
    renderDock();
    fetch('/api/sessions/' + encodeURIComponent(s.id) + '/action', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-GhostDesk-Token': token,
      },
      body: JSON.stringify({ action: action }),
    })
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok || !data.ok) throw new Error(data.error || ('Request failed (' + res.status + ')'));
          return data;
        });
      })
      .then(function () {
        if (action === 'view') showToast('Opening ' + s.label + '…', false);
        else if (action === 'hide') showToast('Screens hidden. Your sessions keep running.', false);
        else if (action === 'use') showToast(s.label + ' is now the default session.', false);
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

  /* ---------- Wiring ---------- */

  els.btnView.addEventListener('click', function () { runAction('view'); });
  els.btnHide.addEventListener('click', function () { runAction('hide'); });
  els.btnUse.addEventListener('click', function () { runAction('use'); });

  document.addEventListener('keydown', function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    var tag = (e.target && e.target.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if (/^[1-9]$/.test(e.key)) {
      var match = null;
      state.sessions.forEach(function (s) { if (!match && String(s.number) === e.key) match = s; });
      if (match) {
        selectSession(match.id);
        e.preventDefault();
      }
      return;
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight' || e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
      if (!state.sessions.length) return;
      var idx = -1;
      state.sessions.forEach(function (s, i) { if (s.id === state.selectedId) idx = i; });
      var forward = e.key === 'ArrowDown' || e.key === 'ArrowRight';
      idx = forward
        ? (idx + 1) % state.sessions.length
        : (idx - 1 + state.sessions.length) % state.sessions.length;
      selectSession(state.sessions[idx].id);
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
