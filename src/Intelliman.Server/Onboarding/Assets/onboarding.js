(() => {
  'use strict';
  const by = id => document.getElementById(id);
  const api = location.pathname.replace(/\/$/, '') + '/api';
  const labels = {
    Pending: 'Waiting to link', Linked: 'Linked', ScanQrCode: 'Ready to scan',
    Starting: 'Starting', Stopped: 'Stopped', Failed: 'Link failed',
    Missing: 'Not started', AccountChanged: 'Different account',
    Pausing: 'Waiting for pause confirmation', PauseUnconfirmed: 'Pause not confirmed'
  };
  let key = '', selected = null, legacySelected = null, accounts = [], busy = false, polling = null, qrUrl = null, senderScope = false, scopeEnvironment = null;
  const panel = () => by('workspace');
  const selectedAccount = () => accounts.find(account => account.alias === selected);
  const path = (alias, suffix) => '/accounts/' + encodeURIComponent(alias) + suffix;

  function alert(message, failed = false) {
    const notice = by('notice');
    notice.textContent = message;
    notice.dataset.error = String(failed);
    notice.hidden = !message;
  }

  async function request(pathname, {body, qr} = {}) {
    const headers = {Authorization: 'Bearer ' + key};
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
      headers['X-Intelliman-Operation'] = 'onboarding';
    }
    const response = await fetch(api + pathname, {
      method: body === undefined ? 'GET' : 'POST',
      headers, body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'omit', cache: 'no-store', redirect: 'error',
      signal: AbortSignal.timeout(qr ? 5000 : 25000)
    });
    if (!response.ok) {
      if (response.status === 503 && pathname.startsWith('/legacy/')) {
        throw new Error('The original TEST operator is unavailable for a current group check. Last verified aliases are still listed. Nothing was started.');
      }
      if (response.status === 503) {
        const detail = await response.json().catch(() => null);
        if (detail?.code === 'account-starting') {
          throw Object.assign(new Error('The WhatsApp account is still connecting. Try again when ready.'),
            {accountStarting: true});
        }
      }
      const errors = {
        400: 'Check the alias and group selection, then try again.',
        401: 'That operator key was not accepted.',
        404: 'This account or group is not available. Refresh and try again.',
        409: 'The alias is already in use, or the account or group changed. Refresh to verify the current state.',
        503: 'The saved settings or WhatsApp could not be verified. Check the current status before trying again.'
      };
      throw Object.assign(new Error(errors[response.status] || 'The operator action did not complete.'),
        {httpStatus: response.status});
    }
    if (response.status === 204) return;
    return qr ? response.blob() : response.json();
  }

  async function run(action, report = true) {
    if (busy) return;
    busy = true;
    document.querySelector('main').setAttribute('aria-busy', 'true');
    if (report) alert('');
    try {
      await action();
    } catch (error) {
      if (report) {
        const message = error instanceof Error && error.name === 'Error' && !(error instanceof TypeError)
          ? error.message : 'Couldn’t reach the private console. Check the connection and try again.';
        alert(message, true);
      } else {
        by('pairing-status').textContent = 'Status unavailable. Use Check link to retry.';
        clearQr();
      }
    } finally {
      busy = false;
      document.querySelector('main').removeAttribute('aria-busy');
    }
  }

  function clearQr() {
    by('qr-box').hidden = true;
    by('qr').removeAttribute('src');
    if (qrUrl) URL.revokeObjectURL(qrUrl);
    qrUrl = null;
  }

  function stopPoll() {
    if (polling !== null) clearTimeout(polling);
    polling = null;
  }

  function scheduleCheck() {
    stopPoll();
    if (document.hidden || selectedAccount()?.status !== 'Pending') return;
    polling = setTimeout(() => {
      polling = null;
      if (busy) return scheduleCheck();
      void run(async () => {
        if (await checkLink()) scheduleCheck();
      }, false);
    }, 2500);
  }

  function accountsView() {
    const list = by('accounts');
    list.replaceChildren();
    by('account-empty').hidden = accounts.length > 0;
    for (const account of accounts) {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.setAttribute('aria-pressed', String(account.alias === selected));
      const name = document.createElement('strong');
      name.textContent = account.alias;
      const status = document.createElement('span');
      status.textContent = account.status === 'Linked' ? 'Linked · saved' : labels[account.status] || account.status;
      button.append(name, status);
      button.addEventListener('click', () => void run(async () => {
        setSelected(account.alias);
        if (account.status === 'Pending' && await checkLink()) scheduleCheck();
        if (account.status === 'Linked') await loadSaved();
      }));
      item.append(button);
      list.append(item);
    }
  }

  function setSelected(alias) {
    legacySelected = null;
    by('legacy-groups').hidden = true;
    by('legacy-saved').replaceChildren();
    by('legacy-reference-box').hidden = true;
    by('legacy-reference').value = '';
    by('legacy-group-alias').value = '';
    by('legacy-add-group').hidden = true;
    stopPoll();
    clearQr();
    by('pairing-status').textContent = '';
    by('saved').replaceChildren();
    by('export-panel').hidden = true;
    clearReference();
    by('group-empty').textContent = 'No aliases have been loaded. Check groups to see settings and current WhatsApp access.';
    by('group-empty').hidden = false;
    by('add-group').hidden = true;
    selected = alias;
    const account = selectedAccount();
    by('selected-title').textContent = account ? account.alias + ' · Receiving groups' : 'Receiving groups';
    by('selected-status').textContent = account?.status === 'Linked' ? 'Linked · saved'
      : account && (labels[account.status] || account.status);
    by('selected-status').hidden = !account;
    by('select-empty').hidden = !!account;
    by('pairing').hidden = account?.status !== 'Pending';
    by('group-panel').hidden = account?.status !== 'Linked';
    accountsView();
  }

  function legacyView(items) {
    const list = by('legacy-accounts');
    list.replaceChildren();
    by('legacy-panel').hidden = items.length === 0;
    for (const snapshot of items) {
      const li = document.createElement('li');
      const entry = document.createElement('div');
      const alias = document.createElement('strong');
      alias.textContent = snapshot.alias;
      const checked = document.createElement('span');
      checked.textContent = 'Last verified ' + formatter.format(new Date(snapshot.lastVerifiedAtUtc));
      entry.append(alias, document.createElement('br'), checked);
      if (snapshot.drafts.length) {
        const draft = document.createElement('div');
        draft.textContent = 'Existing aliases: ' + snapshot.drafts.map(item => item.groupAlias).join(', ');
        entry.append(draft);
      }
      const check = document.createElement('button');
      check.type = 'button';
      check.className = 'quiet';
      check.textContent = 'Check groups';
      check.setAttribute('aria-label', 'Check groups for ' + snapshot.alias);
      check.addEventListener('click', () => void run(async () => {
        setSelected(null);
        legacySelected = snapshot.alias;
        by('selected-title').textContent = snapshot.alias + ' · Receiving groups';
        by('select-empty').hidden = true;
        by('legacy-groups').hidden = false;
        by('legacy-group-status').textContent = 'Checking the original runtime…';
        try {
          await renderLegacyGroups();
        } catch (error) {
          by('legacy-group-status').textContent = 'Current access not verified.';
          throw error;
        }
      }));
      li.append(entry, check);
      list.append(li);
    }
  }

  function legacyPath(alias) {
    return '/legacy/' + encodeURIComponent(alias) + '/groups';
  }

  async function renderLegacyGroups() {
    const result = await request(legacyPath(legacySelected));
    by('legacy-reference-box').hidden = true;
    by('legacy-reference').value = '';
    const list = by('legacy-saved');
    list.replaceChildren();
    for (const group of result.saved) {
      const item = document.createElement('li');
      const label = document.createElement('div');
      label.textContent = legacySelected + ' / ' + group.alias + ' · ' +
        (group.selectable ? group.name + ' · Verified' : 'Access not verified');
      item.append(label);
      if (group.selectable) {
        const check = document.createElement('button');
        check.type = 'button';
        check.className = 'quiet';
        check.textContent = 'Show route reference';
        check.addEventListener('click', () => void run(async () => {
          by('legacy-reference-box').hidden = true;
          by('legacy-reference').value = '';
          const latest = await request(legacyPath(legacySelected));
          if (!latest.saved.some(item => item.alias === group.alias && item.selectable)) {
            await renderLegacyGroups();
            throw new Error('Current access could not be confirmed. The alias was kept.');
          }
          const field = by('legacy-reference');
          field.value = JSON.stringify({AccountAlias: legacySelected, GroupAlias: group.alias}, null, 2);
          by('legacy-reference-box').hidden = false;
          field.focus();
          field.select();
        }));
        item.append(check);
      }
      list.append(item);
    }
    const choices = by('legacy-group-choice');
    choices.replaceChildren(new Option('Choose a group', ''));
    for (const group of result.available) {
      const created = group.createdAt ? ' · ' + formatter.format(group.createdAt * 1000) : '';
      choices.add(new Option(group.name + ' · ' + group.memberCount + ' members' + created, group.choice));
    }
    by('legacy-add-group').hidden = result.available.length === 0;
    by('legacy-group-status').textContent = result.available.length === 0
      ? 'No groups currently meet the receiving requirements.' : 'Current group access verified.';
  }

  async function reload(options = {}) {
    const snapshot = await request('/accounts');
    accounts = snapshot.accounts;
    legacyView(snapshot.legacyAccounts ?? []);
    by('account-empty').textContent = snapshot.legacyAccounts?.length
      ? 'There are no links managed by this console yet.' : 'No accounts are linked yet.';
    by('scope').textContent = snapshot.environment + ' · ' + snapshot.role;
    senderScope = snapshot.role === 'Sender';
    scopeEnvironment = snapshot.environment;
    const next = options.alias ?? selected;
    setSelected(accounts.some(account => account.alias === next) ? next : null);
    if (selectedAccount()?.status === 'Pending' && options.check !== false && await checkLink()) scheduleCheck();
    if (selectedAccount()?.status === 'Linked') await loadSaved();
  }

  async function checkLink() {
    if (selectedAccount()?.status !== 'Pending') return false;
    const result = await request(path(selected, '/status'), {body: {}});
    by('pairing-status').textContent = labels[result.status] || result.status;
    if (result.status === 'Linked') {
      await reload({check: false});
      alert('Account linked. Check its groups to add a receiving alias.');
      return false;
    }
    if (result.status === 'ScanQrCode') {
      // The provider can rotate the challenge at any time; the age of this page's
      // copy is not the age of the code. Read the current code on each status check.
      try {
        const qr = await request(path(selected, '/qr'), {qr: true});
        if (document.hidden || selectedAccount()?.status !== 'Pending') {
          clearQr();
          return false;
        }
        const previous = qrUrl;
        qrUrl = URL.createObjectURL(qr);
        by('qr').src = qrUrl;
        by('qr-box').hidden = false;
        if (previous) URL.revokeObjectURL(previous);
      } catch (error) {
        clearQr();
        // The provider may advance between the separate status and QR reads.
        // Reconcile through status only; don't start or reset the pending link.
        if (error?.httpStatus !== 409) throw error;
        by('pairing-status').textContent = 'Checking for the current code…';
      }
    } else {
      clearQr();
    }
    return result.status === 'ScanQrCode' || result.status === 'Starting';
  }

  const formatter = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeZone: 'UTC'});
  function clearReference() {
    by('reference-box').hidden = true;
    by('reference').value = '';
  }

  function savedGroups(groups, checked) {
    clearReference();
    const saved = by('saved');
    saved.replaceChildren();
    by('export-panel').hidden = !senderScope || !groups.some(group => group.selectable);
    for (const group of groups) {
      const item = document.createElement('li');
      const alias = document.createElement('strong');
      alias.textContent = selected + ' / ' + group.alias;
      const status = document.createElement('span');
      status.textContent = group.name + (group.selectable ? ' · Verified' : checked ? ' · Access not verified' : ' · Not checked');
      const label = document.createElement('div');
      label.className = 'group-label';
      label.append(alias, document.createElement('br'), status);
      item.append(label);
      if (group.selectable) {
        if (senderScope) {
          const choice = document.createElement('input');
          choice.type = 'checkbox';
          choice.className = 'binding-choice';
          choice.value = group.alias;
          choice.setAttribute('aria-label', 'Export ' + group.alias);
          item.append(choice);
        }
        const reference = document.createElement('button');
        reference.type = 'button';
        reference.className = 'quiet';
        reference.textContent = 'Show route reference';
        reference.addEventListener('click', () => void run(async () => {
          clearReference();
          const value = await request(path(selected, '/groups/' + encodeURIComponent(group.alias) + '/reference'), {body: {}});
          by('reference').value = JSON.stringify({AccountAlias: value.accountAlias, GroupAlias: value.groupAlias}, null, 2);
          by('reference-box').hidden = false;
          by('reference').focus();
          by('reference').select();
        }));
        item.append(reference);
      }
      saved.append(item);
    }
    by('group-empty').textContent = 'No receiving aliases are saved for this account.';
    by('group-empty').hidden = groups.length > 0;
  }

  async function loadSaved() {
    savedGroups(await request(path(selected, '/groups')), false);
  }

  async function displayGroups() {
    by('add-group').hidden = true;
    await loadSaved();
    let result;
    const deadline = Date.now() + 90000;
    while (true) {
      try {
        result = await request(path(selected, '/groups/check'), {body: {}});
        break;
      } catch (error) {
        if (!error.accountStarting || document.hidden || Date.now() >= deadline) throw error;
        alert('WhatsApp is connecting to this saved account. This can take a minute.');
        // Repeat only the metadata read on a known connecting session.
        await new Promise(resolve => setTimeout(resolve, 600));
      }
    }
    alert('');
    savedGroups(result.saved, true);
    const options = by('group-choice');
    options.replaceChildren(new Option('Choose a group', ''));
    by('add-group').hidden = result.available.length === 0;
    for (const group of result.available) {
      const created = group.createdAt ? ' · ' + formatter.format(group.createdAt * 1000) : '';
      options.add(new Option(group.name + ' · ' + group.memberCount + ' members' + created, group.choice));
    }
    if (result.available.length === 0) alert('No currently eligible groups found for this account.');
  }

  by('unlock').addEventListener('submit', event => {
    event.preventDefault();
    void run(async () => {
      key = by('operator-key').value;
      by('operator-key').value = '';
      try {
        await reload();
      } catch (error) {
        key = '';
        throw error;
      }
      by('access').hidden = true;
      panel().hidden = false;
      by('account-alias').focus();
    });
  });
  by('refresh').addEventListener('click', () => void run(() => reload()));
  by('add-account').addEventListener('submit', event => {
    event.preventDefault();
    void run(async () => {
      const alias = by('account-alias').value.toLowerCase();
      try {
        await request('/accounts', {body: {alias}});
      } catch (error) {
        await reload({alias, check: false});
        throw error;
      }
      by('account-alias').value = '';
      await reload({alias});
    });
  });
  by('check-link').addEventListener('click', () => void run(async () => {
    clearQr();
    if (await checkLink()) scheduleCheck();
  }));
  by('refresh-link').addEventListener('click', () => void run(async () => {
    if (selectedAccount()?.status !== 'Pending') return;
    stopPoll();
    clearQr();
    await request(path(selected, '/refresh'), {body: {}});
    if (await checkLink()) scheduleCheck();
  }));
  by('cancel-link').addEventListener('click', () => void run(async () => {
    stopPoll();
    try {
      await request(path(selected, '/cancel'), {body: {}});
    } catch (error) {
      await reload({check: false});
      throw error;
    }
    await reload();
    alert('Linking cancelled. Other accounts were not changed.');
    by('account-alias').focus();
  }));
  by('check-saved-link').addEventListener('click', () => void run(async () => {
    const result = await request(path(selected, '/status'), {body: {}});
    by('selected-status').textContent = labels[result.status] || result.status;
    if (result.status !== 'Linked') await loadSaved();
  }));
  by('pause-link').addEventListener('click', () => void run(async () => {
    let result;
    try {
      result = await request(path(selected, '/pause'), {body: {}});
    } catch (error) {
      if (error.httpStatus !== 503 && error.name !== 'TimeoutError' && !(error instanceof TypeError)) throw error;
      // A lost response is not proof that WAHA rejected the stop. Read
      // status only; never automatically submit another lifecycle operation.
      result = {status: 'Pausing'};
    }
    by('add-group').hidden = true;
    if (result.status === 'Pausing') {
      by('selected-status').textContent = 'Pause not yet verified';
      alert('Waiting for WhatsApp to confirm the pause. Your saved link is retained.');
      const deadline = Date.now() + 180000;
      while (!document.hidden && Date.now() < deadline) {
        await new Promise(resolve => setTimeout(resolve, 900));
        try {
          result = await request(path(selected, '/status'), {body: {}});
        } catch (error) {
          if (error.httpStatus === 503 || error.name === 'TimeoutError' || error instanceof TypeError) continue;
          throw error;
        }
        if (result.status === 'Stopped') break;
        if (result.status === 'PauseUnconfirmed') break;
        if (!['Pausing', 'Linked', 'Starting'].includes(result.status)) {
          throw new Error('WhatsApp did not confirm a pause. Check the saved link before retrying.');
        }
      }
    }

    if (result.status !== 'Stopped') {
      by('selected-status').textContent = labels.PauseUnconfirmed;
      throw new Error('The pause was not confirmed. Your saved link was kept. Use Check link to verify the result; no second stop was submitted.');
    }
    by('selected-status').textContent = labels.Stopped;
    await loadSaved();
    alert('Account paused. Its saved link was kept.');
  }));
  by('export-bindings').addEventListener('click', () => void run(async () => {
    const aliases = Array.from(by('saved').querySelectorAll('.binding-choice:checked'), box => box.value);
    if (!senderScope || aliases.length === 0) throw new Error('Select at least one verified receiving alias.');
    const value = await request(path(selected, '/groups/export'), {body: {aliases: aliases.join(',')}});
    if (value.environment !== scopeEnvironment || value.accountAlias !== selected || !value.destinationGroups ||
        Object.keys(value.destinationGroups).length !== aliases.length ||
        !aliases.every(alias => Object.hasOwn(value.destinationGroups, alias))) {
      throw new Error('The exported account or alias selection did not match.');
    }
    const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2) + '\n'], {type: 'application/json'}));
    const file = document.createElement('a');
    file.href = url;
    file.download = 'intelliman-private-sender-bindings.json';
    file.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    alert('Exported private bindings for the selected aliases. No route was started. Keep the file private.');
  }));
  by('load-groups').addEventListener('click', () => void run(displayGroups));
  by('add-group').addEventListener('submit', event => {
    event.preventDefault();
    void run(async () => {
      const saved = await request(path(selected, '/groups'), {
        body: {alias: by('group-alias').value, choice: by('group-choice').value}
      });
      by('group-alias').value = '';
      by('add-group').hidden = true;
      await loadSaved();
      alert('Saved and verified ' + selected + ' / ' + saved.alias + '. No route was started.');
    });
  });
  by('legacy-add-group').addEventListener('submit', event => {
    event.preventDefault();
    void run(async () => {
      if (!legacySelected) return;
      const alias = legacySelected;
      const form = by('legacy-add-group');
      form.hidden = true;
      const saved = await request(legacyPath(alias), {
        body: {alias: by('legacy-group-alias').value, choice: by('legacy-group-choice').value}
      });
      by('legacy-group-alias').value = '';
      await renderLegacyGroups();
      alert('Saved and verified ' + alias + ' / ' + saved.alias + '. No route was started.');
    });
  });
  by('lock').addEventListener('click', () => {
    if (busy) return;
    key = '';
    accounts = [];
    senderScope = false;
    scopeEnvironment = null;
    legacyView([]);
    setSelected(null);
    panel().hidden = true;
    by('access').hidden = false;
    by('scope').textContent = 'Private operator console';
    alert('');
    by('operator-key').focus();
  });
  addEventListener('pagehide', () => {
    stopPoll();
    clearQr();
    key = '';
    accounts = [];
    senderScope = false;
    scopeEnvironment = null;
    selected = null;
    legacySelected = null;
  });
  addEventListener('pageshow', event => {
    if (event.persisted) location.reload();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearQr();
    scheduleCheck();
  });
})();
