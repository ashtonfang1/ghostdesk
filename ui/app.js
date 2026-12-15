(function () {
  'use strict';

  var POLL_MS = 2000;
  var tokenMeta = document.querySelector('meta[name="ghostdesk-token"]');
  var token = tokenMeta ? tokenMeta.getAttribute('content') || '' : '';

  var state = {
    sessions: [],
    selectedId: null,
    busy: false,
    connected: false,
    serverOffset: 0,
    pollTimer: null,
    toastTimer: null,
  };

  function $(id) {
    return document.getElementById(id);
  }

  var els = {
    sessionList: $('session-list'),
    sessionCount: $('session-count'),
    stageNumber: $('stage-number'),
    stageLabel: $('stage-label'),
    stageSub: $('stage-sub'),
    btnHide: $('btn-hide'),
    btnUse: $('btn-use'),
    btnView: $('btn-view'),
    previewImg: $('preview-img'),
    previewUpdated: $('preview-updated'),
    previewSize: $('preview-size'),
    screenPlaceholder: $('screen-placeholder'),
    placeholderTitle: $('placeholder-title'),
    placeholderText: $('placeholder-text'),
    detailGrid: $('detail-grid'),
    jobsList: $('jobs-list'),
    jobsCount: $('jobs-count'),
    refreshState: $('refresh-state'),
    toast: $('toast'),
  };

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function selectedSession() {
    if (!state.sessions.length) return null;
    for (var i = 0; i < state.sessions.length; i++) {
      if (state.sessions[i].id === state.selectedId) return state.sessions[i];
    }
    return null;
  }

  function viewerLabel(raw) {
    var v = String(raw || '').toUpperCase();
    if (v.indexOf('HIDDEN') !== -1) return 'Hidden (zero windows)';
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

  /* ---------- Sidebar ---------- */

  function renderSessionList() {
    var focusedId = document.activeElement && document.activeElement.dataset
      ? document.activeElement.dataset.sessionId
      : null;
    els.sessionList.replaceChildren();
    els.sessionCount.textContent = String(state.sessions.length);
    if (!state.sessions.length) {
      var empty = el('div', 'empty-card');
      empty.append(
        el('strong', null, 'No sessions found'),
        el('span', null, 'Run install.sh from the GhostDesk repo to create Session 1 (general) and Session 2 (hackathontools).')
      );
      els.sessionList.append(empty);
      return;
    }
    state.sessions.forEach(function (s) {
      var card = el('button', 'session-card');
      card.type = 'button';
      card.dataset.sessionId = s.id;
      if (s.id === state.selectedId) card.classList.add('selected');
      if (!s.online) card.classList.add('offline');
      card.setAttribute('aria-pressed', s.id === state.selectedId ? 'true' : 'false');

      var thumb = el('div', 'card-thumb');
      if (s.online && s.preview && s.preview.available) {
        var img = el('img', 'card-thumb-img');
        img.alt = '';
        img.draggable = false;
        img.src = s.preview.url;
        thumb.append(img);
      } else {
        thumb.append(el('span', 'card-thumb-text', s.online ? 'Starting…' : 'Offline'));
      }
      var accent = (Number(s.number) - 1) % 2 === 1 ? 'accent-1' : 'accent-0';
      thumb.append(el('span', 'card-number ' + accent, s.number));
      if (s.default) thumb.append(el('span', 'card-default', 'Default'));

      var body = el('div', 'card-body');
      var titleRow = el('div', 'card-title-row');
      titleRow.append(el('span', 'card-title', s.label));
      var status = el('span', 'card-status');
      status.append(el('span', 'status-dot' + (s.online ? ' online' : '')));
      status.append(document.createTextNode(s.online ? 'Running' : 'Offline'));
      titleRow.append(status);
      body.append(titleRow);
      body.append(el('span', 'card-sub', 'Session ' + s.number + ' · user ' + s.user));
      var foot = el('div', 'card-foot');
      foot.append(el('span', 'card-meta', 'Viewer :' + s.tunnel_port));
      var running = 0;
      (s.jobs || []).forEach(function (j) {
        if (String(j.state || '').toUpperCase() === 'RUNNING') running += 1;
      });
      foot.append(el('span', 'card-meta', running ? running + ' job' + (running === 1 ? '' : 's') + ' running' : 'No jobs running'));
      body.append(foot);

      card.append(thumb, body);
      card.addEventListener('click', function () {
        selectSession(s.id);
      });
      els.sessionList.append(card);
      if (focusedId && focusedId === s.id) {
        try { card.focus({ preventScroll: true }); } catch (err) { /* older webviews */ }
      }
    });
  }

  /* ---------- Stage ---------- */

  function updateAgeLabel() {
    var s = selectedSession();
    if (!s) {
      els.previewUpdated.textContent = 'No preview yet';
      return;
    }
    if (!s.online) {
      els.previewUpdated.textContent = 'Session offline';
      return;
    }
    if (!s.preview || !s.preview.available) {
      els.previewUpdated.textContent = 'No preview yet';
      return;
    }
    var nowServer = Date.now() / 1000 + state.serverOffset;
    var age = Math.max(0, nowServer - (s.preview.updated_at || 0));
    if (age < 2) els.previewUpdated.textContent = 'Updated just now';
    else if (age < 60) els.previewUpdated.textContent = 'Updated ' + Math.floor(age) + 's ago';
    else els.previewUpdated.textContent = 'Updated ' + Math.floor(age / 60) + 'm ago';
  }

  function renderStage() {
    var s = selectedSession();
    if (!s) {
      els.stageNumber.textContent = '–';
      els.stageNumber.className = 'stage-number accent-0';
      els.stageLabel.textContent = state.connected ? 'No sessions yet' : 'Loading…';
      els.stageSub.textContent = state.connected
        ? 'Waiting for Session 1 (general) and Session 2 (hackathontools)'
        : 'Reading session registry';
      els.btnView.disabled = true;
      els.btnUse.disabled = true;
      els.btnHide.disabled = true;
      els.previewImg.hidden = true;
      els.previewImg.removeAttribute('src');
      delete els.previewImg.dataset.url;
      delete els.previewImg.dataset.session;
      els.screenPlaceholder.hidden = false;
      els.placeholderTitle.textContent = state.connected ? 'No sessions found' : 'Waiting for status…';
      els.placeholderText.textContent = state.connected
        ? 'Run install.sh from the GhostDesk repo to create Session 1 (general) and Session 2 (hackathontools).'
        : 'Connecting to the local GhostDesk service.';
      els.previewUpdated.textContent = 'No preview yet';
      els.previewSize.textContent = '–';
      renderDetails(null);
      renderJobs(null);
      return;
    }

    var accent = (Number(s.number) - 1) % 2 === 1 ? 'accent-1' : 'accent-0';
    els.stageNumber.textContent = String(s.number);
    els.stageNumber.className = 'stage-number ' + accent;
    els.stageLabel.textContent = s.label;
    els.stageSub.textContent = 'Session ' + s.number + ' · macOS user ' + s.user + ' · viewer :' + s.tunnel_port;
    els.btnView.disabled = state.busy || !s.online;
    els.btnView.textContent = state.busy ? 'Working…' : 'Open live view';
    els.btnUse.disabled = state.busy || Boolean(s.default);
    els.btnUse.textContent = s.default ? 'Default session' : 'Set as default';
    els.btnHide.disabled = state.busy || !state.sessions.length;

    var pv = s.preview || {};
    if (s.online && pv.available && pv.url && !pv.error) {
      if (els.previewImg.dataset.session !== s.id) {
        els.previewImg.dataset.session = s.id;
        delete els.previewImg.dataset.url;
      }
      if (els.previewImg.dataset.url !== pv.url) {
        els.previewImg.dataset.url = pv.url;
        els.previewImg.src = pv.url;
      }
      els.previewImg.hidden = false;
      els.screenPlaceholder.hidden = true;
    } else {
      els.previewImg.hidden = true;
      els.previewImg.removeAttribute('src');
      delete els.previewImg.dataset.url;
      delete els.previewImg.dataset.session;
      els.previewSize.textContent = '–';
      els.screenPlaceholder.hidden = false;
      if (!s.online) {
        els.placeholderTitle.textContent = s.label + ' is offline';
        els.placeholderText.textContent = 'Start this session from Terminal with: ghostdesk --session ' + s.id + ' boot';
      } else if (pv.error) {
        els.placeholderTitle.textContent = 'Preview temporarily unavailable';
        els.placeholderText.textContent = pv.error;
      } else {
        els.placeholderTitle.textContent = 'Connecting read-only preview…';
        els.placeholderText.textContent = 'Taking a headless screenshot with ghostdesk peek. This does not touch the session.';
      }
    }
    updateAgeLabel();
    renderDetails(s);
    renderJobs(s);
  }

  /* ---------- Details ---------- */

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
      els.detailGrid.append(el('p', 'detail-empty', 'Session details will appear here once the GhostDesk service is reachable.'));
      return;
    }
    var jobs = s.jobs || [];
    var running = 0;
    jobs.forEach(function (j) {
      if (String(j.state || '').toUpperCase() === 'RUNNING') running += 1;
    });
    els.detailGrid.append(
      detailTile('Status', s.online ? 'Running' : 'Offline', { dot: s.online }),
      detailTile('macOS user', s.user, { mono: true }),
      detailTile('Virtual display', s.online ? (s.display || 'Active') : 'Offline'),
      detailTile('Loopback tunnel', s.tunnel ? '127.0.0.1:' + s.tunnel_port + ' → 5900' : 'Stopped', { dot: s.tunnel }),
      detailTile('Viewer window', viewerLabel(s.viewer), { dot: String(s.viewer || '').toUpperCase().indexOf('VISIBLE') !== -1 }),
      detailTile('Sleep guard', s.sleep_guard ? 'On' : 'Off', { dot: s.sleep_guard }),
      detailTile('Jobs running', running + ' of ' + jobs.length),
      detailTile('Workspace', s.workspace, { mono: true, title: s.workspace })
    );
  }

  function renderJobs(s) {
    els.jobsList.replaceChildren();
    var jobs = (s && s.jobs) || [];
    els.jobsCount.textContent = String(jobs.length);
    if (!jobs.length) {
      els.jobsList.append(el('p', 'jobs-empty', 'No jobs configured for this session yet.'));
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

  function renderAll() {
    renderSessionList();
    renderStage();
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
        if (res.status === 403) throw new Error('UI link expired – reopen GhostDesk Sessions');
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
        els.refreshState.textContent = 'Live · read-only';
        els.refreshState.classList.remove('offline');
        renderAll();
      })
      .catch(function (err) {
        state.connected = false;
        els.refreshState.textContent = (err && err.message) || 'UI server offline – retrying';
        els.refreshState.classList.add('offline');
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
    state.busy = true;
    renderStage();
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
      .then(function (data) {
        if (action === 'view') showToast('Opening live view for ' + s.label + '… ' + (data.message || ''), false);
        else if (action === 'hide') showToast('Viewers hidden. All sessions keep running.', false);
        else if (action === 'use') showToast(s.label + ' is now the default session for terminal commands.', false);
      })
      .catch(function (err) {
        showToast(err && err.message ? err.message : 'Action failed', true);
      })
      .finally(function () {
        state.busy = false;
        refresh();
      });
  }

  /* ---------- Wiring ---------- */

  els.btnView.addEventListener('click', function () { runAction('view'); });
  els.btnHide.addEventListener('click', function () { runAction('hide'); });
  els.btnUse.addEventListener('click', function () { runAction('use'); });

  els.previewImg.addEventListener('load', function () {
    if (els.previewImg.naturalWidth) {
      els.previewSize.textContent = els.previewImg.naturalWidth + '×' + els.previewImg.naturalHeight;
    }
  });

  els.previewImg.addEventListener('error', function () {
    if (!els.previewImg.hidden) {
      els.previewImg.hidden = true;
      els.screenPlaceholder.hidden = false;
      els.placeholderTitle.textContent = 'Preview will retry';
      els.placeholderText.textContent = 'The screenshot could not be loaded. The session itself is not affected.';
      els.previewSize.textContent = '–';
    }
  });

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
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (!state.sessions.length) return;
      var idx = -1;
      state.sessions.forEach(function (s, i) { if (s.id === state.selectedId) idx = i; });
      idx = e.key === 'ArrowDown'
        ? (idx + 1) % state.sessions.length
        : (idx - 1 + state.sessions.length) % state.sessions.length;
      selectSession(state.sessions[idx].id);
      e.preventDefault();
    }
  });

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) refresh();
  });

  setInterval(updateAgeLabel, 1000);
  renderAll();
  refresh();
})();
