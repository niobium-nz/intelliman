(() => {
  'use strict';
  const by = id => document.getElementById(id);
  const api = location.pathname.replace(/\/$/, '') + '/api';
  const hosted = document.body.dataset.operatorAccess === 'hosted';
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
    const headers = hosted ? {} : {Authorization: 'Bearer ' + key};
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
      headers['X-Intelliman-Operation'] = pathname.startsWith('/routing/') ? 'routing-draft' : 'onboarding';
    }
    const response = await fetch(api + pathname, {
      method: body === undefined ? 'GET' : 'POST',
      headers, body: body === undefined ? undefined : JSON.stringify(body),
      credentials: hosted ? 'same-origin' : 'omit', cache: 'no-store', redirect: 'error',
      signal: AbortSignal.timeout(qr ? 5000 : 25000)
    });
    if (!response.ok) {
      if (response.status === 503 && pathname.startsWith('/legacy/')) {
        throw new Error('The original TEST operator is unavailable for a current group check. Last verified aliases are still listed. Nothing was started.');
      }
      if (response.status === 409) {
        const detail = await response.json().catch(() => null);
        if (detail?.code === 'pause-not-confirmed')
          throw new Error('This account has a pause awaiting confirmation. Use Check link status before checking groups.');
      }
      if (response.status === 503) {
        const detail = await response.json().catch(() => null);
        if (detail?.code === 'groups-loading') {
          throw Object.assign(new Error('Checking current group membership for this saved account.'), {groupsLoading: true});
        }
        if (detail?.code === 'account-starting') {
          throw Object.assign(new Error('The WhatsApp account is still connecting. Try again when ready.'),
            {accountStarting: true});
        }
        const groupErrors = {
          'group-resume-state-read': 'The saved account status could not be read. The saved link was kept.',
          'group-resume-preflight': 'The saved account could not be checked before starting. Nothing was started.',
          'group-resume-submission': 'The start response was not confirmed. The saved link was kept; check its status before retrying.',
          'group-resume-connection': 'WhatsApp did not confirm the saved account connection within the allowed time. Check its status before retrying.',
          'group-resume-identity': 'The original linked account identity could not be confirmed. No new link was requested.',
          'group-catalog-read': 'The saved account or group catalog could not be read. Nothing was started. Try again later.',
          'group-window-timeout': 'The group check did not finish within four minutes. The saved link was kept. Check its status before retrying.'
        };
        if (Object.hasOwn(groupErrors, detail?.code)) throw new Error(groupErrors[detail.code]);
      }
      const errors = {
        400: pathname.startsWith('/routing/') ? 'Check the source, next hop, and saved group choices or polling settings.'
          : 'Check the alias and group selection, then try again.',
        401: hosted ? 'Your operator session has expired. Open the authorized page again.' : 'That operator key was not accepted.',
        403: hosted ? 'This operator session or request is not authorized.' : 'This operator action was not authorized.',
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

  const actionControls = 'button, #routing-sender, select[data-route-field="reader"]';
  let manualProgress = false;

  function beginProgress(control, label) {
    manualProgress = true;
    const status = by('operation-status');
    status.hidden = false;
    by('operation-label').textContent = label;
    if (control?.matches('button')) control.dataset.loading = 'true';
    // Only disable controls enabled at entry (and newly rendered controls).
    // Do not override a fieldset's own disabled state or discard form values.
    const held = new Set();
    function hold() {
      for (const item of document.querySelectorAll(actionControls)) {
        if (!item.matches(':disabled')) { item.disabled = true; held.add(item); }
      }
    }
    hold();
    const observer = new MutationObserver(hold);
    observer.observe(document.querySelector('main'), {childList: true, subtree: true});
    return () => {
      observer.disconnect();
      for (const item of held) item.disabled = false;
      if (control) delete control.dataset.loading;
      status.hidden = true;
      by('operation-label').textContent = '';
      manualProgress = false;
      if (control?.isConnected && document.activeElement === document.body &&
          !control.matches(':disabled') && !control.closest('[hidden]')) control.focus({preventScroll: true});
    };
  }

  const runAction = (control, label, action) => run(action, true, {control, label});
  const submitControl = event => event.submitter || event.currentTarget.querySelector('button[type="submit"]');

  async function run(action, report = true, progress = null) {
    if (busy) {
      // A QR polling response can briefly own the operation. Do not silently queue a
      // user action that could become stale, or add a flashing indicator for polling.
      if (progress && !manualProgress) alert('A link status check is in progress. Please try again when it finishes.');
      return;
    }
    busy = true;
    document.querySelector('main').setAttribute('aria-busy', 'true');
    if (report) alert('');
    const finish = progress ? beginProgress(progress.control, progress.label) : null;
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
      finish?.();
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
      button.addEventListener('click', () => void runAction(button, 'Loading account…', async () => {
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

  function legacyView(items, canCheck = false) {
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
      check.textContent = canCheck ? 'Check groups' : 'View saved aliases';
      check.setAttribute('aria-label', check.textContent + ' for ' + snapshot.alias);
      check.addEventListener('click', () => void runAction(check, canCheck ? 'Checking receiving groups…' : 'Loading saved aliases…', async () => {
        setSelected(null);
        legacySelected = snapshot.alias;
        by('selected-title').textContent = snapshot.alias + ' · Receiving groups';
        by('select-empty').hidden = true;
        by('legacy-groups').hidden = false;
        if (!canCheck) {
          // Hosted Server does not own the original runtime or expose its live
          // legacy route. Show the existing snapshot honestly, without an API
          // call, route reference, edit, extra link or provider start.
          by('legacy-group-help').textContent = 'The original runtime owns this account. Live group checks are not available in this console.';
          by('legacy-group-status').textContent = 'Saved aliases · Last verified ' + formatter.format(new Date(snapshot.lastVerifiedAtUtc));
          const list = by('legacy-saved');
          list.replaceChildren();
          for (const draft of snapshot.drafts) {
            const item = document.createElement('li');
            item.textContent = snapshot.alias + ' / ' + draft.groupAlias + ' · Current access not checked';
            list.append(item);
          }
          if (!snapshot.drafts.length) {
            const item = document.createElement('li');
            item.textContent = 'No saved receiving aliases in the last verified snapshot.';
            list.append(item);
          }
          return;
        }
        by('legacy-group-help').textContent = 'These aliases belong to the original runtime. Checking or saving an alias does not start delivery.';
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
        check.addEventListener('click', () => void runAction(check, 'Verifying route reference…', async () => {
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
    legacyView(snapshot.legacyAccounts ?? [], !hosted && snapshot.legacyGroupChecks === true);
    by('account-empty').textContent = snapshot.legacyAccounts?.length
      ? 'There are no links managed by this console yet.' : 'No accounts are linked yet.';
    by('scope').textContent = snapshot.environment + ' · ' + snapshot.role;
    senderScope = snapshot.role === 'Sender';
    scopeEnvironment = snapshot.environment;
    by('routing-panel').hidden = !senderScope || snapshot.routingDrafts !== true;
    if (by('routing-panel').hidden) clearRouting();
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
    by('export-panel').hidden = hosted || !senderScope || !groups.some(group => group.selectable);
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
        if (senderScope && !hosted) {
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
        reference.addEventListener('click', () => void runAction(reference, 'Verifying route reference…', async () => {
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
    const deadline = Date.now() + 245000;
    while (true) {
      try {
        result = await request(path(selected, '/groups/check'), {body: {}});
        break;
      } catch (error) {
        if ((!error.accountStarting && !error.groupsLoading) || document.hidden || Date.now() >= deadline) throw error;
        alert(error.groupsLoading ? 'Checking this saved account’s current groups. This can take several minutes.'
          : 'WhatsApp is connecting to this saved account. This can take several minutes.');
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
    void runAction(submitControl(event), 'Opening console…', async () => {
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
  by('refresh').addEventListener('click', () => void runAction(by('refresh'), 'Refreshing accounts…', () => reload()));
  by('add-account').addEventListener('submit', event => {
    event.preventDefault();
    void runAction(submitControl(event), 'Preparing account link…', async () => {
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
  by('check-link').addEventListener('click', () => void runAction(by('check-link'), 'Checking link status…', async () => {
    clearQr();
    if (await checkLink()) scheduleCheck();
  }));
  by('refresh-link').addEventListener('click', () => void runAction(by('refresh-link'), 'Preparing a fresh code…', async () => {
    if (selectedAccount()?.status !== 'Pending') return;
    stopPoll();
    clearQr();
    await request(path(selected, '/refresh'), {body: {}});
    if (await checkLink()) scheduleCheck();
  }));
  by('cancel-link').addEventListener('click', () => void runAction(by('cancel-link'), 'Cancelling linking…', async () => {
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
  by('check-saved-link').addEventListener('click', () => void runAction(by('check-saved-link'), 'Checking link status…', async () => {
    const result = await request(path(selected, '/status'), {body: {}});
    by('selected-status').textContent = labels[result.status] || result.status;
    if (result.status !== 'Linked') await loadSaved();
    if (result.status === 'Pausing' || result.status === 'PauseUnconfirmed')
      alert('The pause is not confirmed yet. Your saved link is kept. Check link status again; no second stop is needed.');
  }));
  by('pause-link').addEventListener('click', () => void runAction(by('pause-link'), 'Pausing account…', async () => {
    let result;
    try {
      result = await request(path(selected, '/pause'), {body: {}});
    } catch (error) {
      if (error.httpStatus !== 503 && error.name !== 'TimeoutError' && !(error instanceof TypeError)) throw error;
      // A lost response is not a rejected stop. Read only; never submit again.
      result = {status: 'Pausing'};
    }
    by('add-group').hidden = true;
    if (result.status === 'Pausing') {
      by('selected-status').textContent = labels.Pausing;
      alert('Waiting for WhatsApp to confirm the pause. This can take several minutes. Your saved link is retained.');
      const deadline = Date.now() + 240000;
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
          by('selected-status').textContent = labels[result.status] || result.status;
          throw new Error('WhatsApp did not confirm a pause. Use Check link status to verify; no second stop was submitted.');
        }
      }
    }

    if (result.status !== 'Stopped') {
      by('selected-status').textContent = labels.PauseUnconfirmed;
      throw new Error('The pause was not confirmed. The saved link was kept. Use Check link status to verify the result; no second stop was submitted.');
    }
    by('selected-status').textContent = labels.Stopped;
    await loadSaved();
    alert('Account paused. Its saved link was kept.');
  }));
  by('export-bindings').addEventListener('click', () => void runAction(by('export-bindings'), 'Preparing private bindings…', async () => {
    const aliases = Array.from(by('saved').querySelectorAll('.binding-choice:checked'), box => box.value);
    if (hosted || !senderScope || aliases.length === 0) throw new Error('Select at least one verified receiving alias.');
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
  by('load-groups').addEventListener('click', () => void runAction(by('load-groups'), 'Checking receiving groups…', displayGroups));
  by('add-group').addEventListener('submit', event => {
    event.preventDefault();
    void runAction(submitControl(event), 'Saving receiving alias…', async () => {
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
    void runAction(submitControl(event), 'Saving receiving alias…', async () => {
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
  // Route drafts are logical, immutable saved input. No browser path here publishes a revision,
  // starts a provider or exposes a raw deployment binding.
  let routingChoices = null, routingCounter = 0, routingDestinations = [], routingEdit = 0;
  const routingRows = () => Array.from(by('routing-rows').children);
  const routingField = (row, name) => row.querySelector('[data-route-field="' + name + '"]');

  function options(select, choices, placeholder, selectedValues = []) {
    select.replaceChildren();
    if (placeholder !== null) select.add(new Option(placeholder, ''));
    for (const choice of choices) {
      const option = new Option(choice.label, choice.value);
      option.selected = selectedValues.includes(choice.value);
      select.add(option);
    }
  }
  function aliases(values) { return values.map(value => ({label: value, value})); }
  function clearRouting() {
    routingChoices = null;
    routingDestinations = [];
    by('routing-workspace').hidden = true;
    by('routing-rows').replaceChildren();
    by('routing-summary').replaceChildren();
    by('routing-result').textContent = '';
    by('routing-sender').replaceChildren();
    by('routing-backend').replaceChildren();
    by('routing-saved').replaceChildren(new Option('Choose a saved draft', ''));
    by('routing-period').value = '1800';
    by('routing-timeout').value = '90';
    by('routing-batch').value = '4';
  }
  function updatePageSettings() {
    const hasPage = routingRows().some(row => routingField(row, 'kind').value === 'FacebookPage');
    by('routing-pages').hidden = !hasPage;
    by('routing-pages').disabled = !hasPage;
  }
  function markRoutingEdited() {
    routingEdit++;
    by('routing-result').textContent = '';
    by('routing-summary').replaceChildren();
  }
  async function readDestinations() {
    const sender = by('routing-sender').value;
    routingDestinations = [];
    for (const row of routingRows()) options(routingField(row, 'destinations'), [], null);
    const groups = sender ? (await request(path(sender, '/groups'))).map(item => item.alias) : [];
    if (by('routing-sender').value !== sender) throw new Error('Sending account changed. Select it again to load its own destination aliases.');
    routingDestinations = groups;
    for (const row of routingRows()) options(routingField(row, 'destinations'), aliases(routingDestinations), null);
  }
  async function readReaderGroups(row, selectedGroup = '') {
    const reader = routingField(row, 'reader').value;
    options(routingField(row, 'group'), [], 'Choose saved source alias');
    const groups = reader ? await request('/routing/readers/' + encodeURIComponent(reader) + '/groups') : [];
    if (routingField(row, 'reader').value !== reader) throw new Error('Reading account changed. Select it again to load its own source aliases.');
    options(routingField(row, 'group'), aliases(groups), 'Choose saved source alias', [selectedGroup]);
  }
  async function listRoutingDrafts(selectedId = '') {
    const list = await request('/routing/drafts');
    options(by('routing-saved'), list.map(item => ({value: item.draftId,
      label: item.senderAccountAlias + ' · ' + item.sourceCount + ' sources · ' + new Date(item.createdUtc).toLocaleString()})),
      'Choose a saved draft', [selectedId]);
  }
  async function openRouting() {
    routingChoices = await request('/routing/choices');
    options(by('routing-sender'), aliases(accounts.filter(account => account.status === 'Linked').map(account => account.alias)),
      'Choose linked sender', selectedAccount()?.status === 'Linked' ? [selected] : []);
    options(by('routing-backend'), routingChoices.pageBackends.map(value => ({
      value, label: value === 'LurkApiPublic' ? 'LurkAPI' : 'ScrapeCreators'
    })), 'Choose Page provider');
    await readDestinations();
    await listRoutingDrafts();
    by('routing-workspace').hidden = false;
    if (routingRows().length === 0) await addRouteRow();
  }

  function routeControl(row, parent, name, title, type = 'text', required = true) {
    const id = 'routing-row-' + routingCounter + '-' + name;
    const label = document.createElement('label');
    label.htmlFor = id;
    label.textContent = title;
    const input = document.createElement(type === 'select' || type === 'multi' ? 'select' : 'input');
    input.id = id;
    input.dataset.routeField = name;
    input.required = required;
    if (type === 'multi') { input.multiple = true; input.size = 4; }
    else if (type !== 'select') input.type = type;
    if (type === 'text') { input.maxLength = 64; input.autocomplete = 'off'; input.spellcheck = false; }
    parent.append(label, input);
    return input;
  }
  async function addRouteRow(source = null, route = null) {
    if (routingRows().length >= 20) throw new Error('Save a smaller draft first. This form supports up to 20 sources.');
    routingCounter++;
    const row = document.createElement('fieldset');
    row.className = 'stack';
    const legend = document.createElement('legend');
    legend.textContent = 'Source and route';
    row.append(legend);
    const kind = routeControl(row, row, 'kind', 'Source kind', 'select');
    options(kind, [{label: 'Facebook Page', value: 'FacebookPage'}, {label: 'WhatsApp group', value: 'WhatsApp'}], null,
      [source?.kind || 'FacebookPage']);
    const sourceAlias = routeControl(row, row, 'source', 'Source alias');
    sourceAlias.value = source?.alias || '';
    const page = document.createElement('fieldset');
    page.className = 'stack';
    const pageId = routeControl(row, page, 'pageId', 'Numeric Facebook Page ID');
    pageId.inputMode = 'numeric'; pageId.pattern = '[0-9]+';
    pageId.value = source?.pageId || '';
    const url = routeControl(row, page, 'pageUrl', 'Facebook Page URL (optional)', 'url', false);
    url.value = source?.pageUrl || '';
    const watch = routeControl(row, page, 'watch', 'Watch starting at (UTC)', 'datetime-local');
    watch.step = '1';
    watch.value = source?.watchStartUtc ? new Date(source.watchStartUtc).toISOString().slice(0, 19) : new Date().toISOString().slice(0, 19);
    const interval = routeControl(row, page, 'interval', 'Override polling interval (seconds, optional)', 'number', false);
    interval.min = '1'; interval.max = '86400'; interval.value = source?.intervalSeconds ?? '';
    const whatsapp = document.createElement('fieldset');
    whatsapp.className = 'stack';
    const reader = routeControl(row, whatsapp, 'reader', 'Reading WhatsApp account', 'select');
    options(reader, aliases(routingChoices.linkedReaders), 'Choose linked reader', [source?.accountAlias]);
    const sourceGroup = routeControl(row, whatsapp, 'group', 'Source group alias', 'select');
    options(sourceGroup, [], 'Choose saved source alias');
    row.append(page, whatsapp);
    const routeAlias = routeControl(row, row, 'route', 'Route alias');
    routeAlias.value = route?.alias || '';
    const hop = routeControl(row, row, 'hop', 'Next hop', 'select');
    const hops = [{label: 'Destination (direct)', value: 'Destination'}];
    if (routingChoices.rewriteProfiles.length) hops.push({label: 'Queue (AI preprocessing)', value: 'Queue'});
    options(hop, hops, 'Choose next hop', [route?.nextHop || 'Destination']);
    const rewrite = document.createElement('fieldset');
    rewrite.className = 'stack';
    const profile = routeControl(row, rewrite, 'profile', 'Rewrite profile revision', 'select');
    const profileIndex = routingChoices.rewriteProfiles.findIndex(item => item.profileId === route?.rewriteProfileId &&
      item.version === route?.rewriteProfileVersion);
    options(profile, routingChoices.rewriteProfiles.map((item, index) => ({
      label: item.profileId + ' / ' + item.version, value: String(index)
    })), 'Choose an available profile', [String(profileIndex)]);
    row.append(rewrite);
    const destinations = routeControl(row, row, 'destinations', 'Destination group aliases (select one or more)', 'multi');
    options(destinations, aliases(routingDestinations), null, route?.destinations.map(item => item.groupAlias) || []);
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'quiet';
    remove.textContent = 'Remove this source and route';
    row.append(remove);
    function visibility() {
      const isPage = kind.value === 'FacebookPage', isQueue = hop.value === 'Queue';
      page.hidden = !isPage; page.disabled = !isPage;
      whatsapp.hidden = isPage; whatsapp.disabled = isPage;
      rewrite.hidden = !isQueue; rewrite.disabled = !isQueue;
      updatePageSettings();
    }
    kind.addEventListener('change', () => { visibility(); markRoutingEdited(); });
    hop.addEventListener('change', () => { visibility(); markRoutingEdited(); });
    reader.addEventListener('change', () => {
      options(routingField(row, 'group'), [], 'Choose saved source alias');
      markRoutingEdited();
      void runAction(reader, 'Loading source aliases…', async () => { await readReaderGroups(row); });
    });
    remove.addEventListener('click', () => { row.remove(); updatePageSettings(); markRoutingEdited(); });
    by('routing-rows').append(row);
    visibility();
    if (reader.value) await readReaderGroups(row, source?.groupAlias);
  }

  function draftInput() {
    if (!by('routing-form').reportValidity() || routingRows().length === 0)
      throw new Error('Choose a linked sender, then complete at least one source and route.');
    const sender = by('routing-sender').value;
    if (!sender) throw new Error('Choose a linked sender.');
    const sources = [], routes = [];
    for (const row of routingRows()) {
      const field = name => routingField(row, name).value;
      const source = {kind: field('kind'), alias: field('source')};
      if (source.kind === 'FacebookPage') {
        source.pageId = field('pageId');
        if (field('pageUrl')) source.pageUrl = field('pageUrl');
        const watch = field('watch');
        source.watchStartUtc = watch + (watch.length === 16 ? ':00Z' : 'Z');
        if (field('interval')) source.intervalSeconds = Number(field('interval'));
      } else {
        source.accountAlias = field('reader');
        source.groupAlias = field('group');
        if (!source.accountAlias || !source.groupAlias) throw new Error('Choose a linked reader and saved source group.');
      }
      const route = {alias: field('route'), sourceKind: source.kind, sourceAlias: source.alias,
        nextHop: field('hop'), destinations: Array.from(routingField(row, 'destinations').selectedOptions,
          option => ({accountAlias: sender, groupAlias: option.value}))};
      if (route.nextHop === 'Queue') {
        const profile = routingChoices.rewriteProfiles[Number(field('profile'))];
        if (!profile) throw new Error('Choose an available rewrite profile.');
        route.rewriteProfileId = profile.profileId;
        route.rewriteProfileVersion = profile.version;
      }
      sources.push(source); routes.push(route);
    }
    const pageSettings = sources.some(source => source.kind === 'FacebookPage') ? {
      backend: by('routing-backend').value, intervalSeconds: Number(by('routing-period').value),
      timeoutSeconds: Number(by('routing-timeout').value), batchLimit: Number(by('routing-batch').value)
    } : null;
    return {senderAccountAlias: sender, pageSettings, sources, routes};
  }

  function showDraft(draft, message) {
    by('routing-result').textContent = message;
    const list = by('routing-summary');
    list.replaceChildren();
    for (const route of draft.routes) {
      const item = document.createElement('li');
      item.textContent = route.sourceKind + ' / ' + route.sourceAlias + ' → ' +
        (route.nextHop === 'Queue' ? 'Queue (' + route.rewriteProfileId + ' / ' + route.rewriteProfileVersion + ') → ' : '') +
        route.destinations.map(destination => destination.accountAlias + ' / ' + destination.groupAlias).join(', ');
      list.append(item);
    }
  }
  async function reopenRouting() {
    const id = by('routing-saved').value;
    if (!id) throw new Error('Choose a saved draft.');
    const record = await request('/routing/drafts/' + encodeURIComponent(id));
    if (record.draftId !== id || record.environment?.toUpperCase() !== scopeEnvironment)
      throw new Error('That draft belongs to a different environment.');
    const draft = record.draft;
    if (!accounts.some(account => account.alias === draft.senderAccountAlias && account.status === 'Linked'))
      throw new Error('The saved draft is retained but its sender is not currently linked.');
    by('routing-sender').value = draft.senderAccountAlias;
    by('routing-rows').replaceChildren();
    await readDestinations();
    if (draft.pageSettings) {
      by('routing-backend').value = draft.pageSettings.backend;
      by('routing-period').value = String(draft.pageSettings.intervalSeconds);
      by('routing-timeout').value = String(draft.pageSettings.timeoutSeconds);
      by('routing-batch').value = String(draft.pageSettings.batchLimit);
    }
    for (const source of draft.sources) {
      const route = draft.routes.find(item => item.sourceKind === source.kind && item.sourceAlias === source.alias);
      await addRouteRow(source, route);
    }
    showDraft(draft, 'Opened saved draft. Editing and saving creates a new draft, not a live revision.');
  }
  by('routing-open').addEventListener('click', () => void runAction(by('routing-open'), 'Loading routing drafts…', async () => {
    if (by('routing-workspace').hidden) await openRouting();
    else by('routing-sender').focus();
  }));
  by('routing-sender').addEventListener('change', () => {
    routingDestinations = [];
    for (const row of routingRows()) options(routingField(row, 'destinations'), [], null);
    markRoutingEdited();
    void runAction(by('routing-sender'), 'Loading destination aliases…', readDestinations);
  });
  by('routing-add').addEventListener('click', () => void runAction(by('routing-add'), 'Adding source and route…', async () => { await addRouteRow(); markRoutingEdited(); }));
  by('routing-load').addEventListener('click', () => void runAction(by('routing-load'), 'Opening saved draft…', reopenRouting));
  by('routing-prepare').addEventListener('click', () => void runAction(by('routing-prepare'), 'Preparing saved revision…', async () => {
    const id = by('routing-saved').value;
    if (!id) throw new Error('Choose a saved draft to prepare. Save current edits first if needed.');
    const receipt = await request('/routing/drafts/' + encodeURIComponent(id) + '/prepare', {body: {}});
    if (receipt.draftId !== id || receipt.environment?.toUpperCase() !== scopeEnvironment ||
        receipt.state !== 'Prepared' || !/^r-[a-f0-9]{64}$/.test(receipt.revision))
      throw new Error('Could not verify the prepared revision.');
    by('routing-result').textContent = 'Prepared revision ' + receipt.revision +
      '. This uses the selected saved draft, not unsaved edits. Nothing is active.';
  }));
  by('routing-new').addEventListener('click', () => void runAction(by('routing-new'), 'Preparing new draft…', async () => {
    by('routing-rows').replaceChildren();
    by('routing-backend').value = '';
    by('routing-period').value = '1800';
    by('routing-timeout').value = '90';
    by('routing-batch').value = '4';
    by('routing-saved').value = '';
    markRoutingEdited();
    await addRouteRow();
  }));
  by('routing-form').addEventListener('input', markRoutingEdited);
  by('routing-preview').addEventListener('click', () => {
    // Validate controls before the loading lock temporarily disables the async selectors.
    if (!by('routing-form').reportValidity()) return;
    void runAction(by('routing-preview'), 'Validating draft…', async () => {
      const edit = routingEdit;
      const draft = await request('/routing/preview', {body: draftInput()});
      if (edit === routingEdit) showDraft(draft, 'Draft is valid against saved aliases. No route is active.');
      else by('routing-result').textContent = 'The earlier draft was valid. Your current edits have not been validated.';
    });
  });
  by('routing-form').addEventListener('submit', event => {
    event.preventDefault();
    void runAction(submitControl(event), 'Saving draft…', async () => {
      const edit = routingEdit;
      const record = await request('/routing/drafts', {body: draftInput()});
      if (edit === routingEdit) showDraft(record.draft, 'Draft saved. No route is active.');
      else by('routing-result').textContent = 'The earlier draft was saved. Your current edits have not been saved.';
      await listRoutingDrafts(record.draftId);
    });
  });

  by('lock').addEventListener('click', () => {
    if (busy) return;
    key = '';
    accounts = [];
    senderScope = false;
    scopeEnvironment = null;
    clearRouting();
    by('routing-panel').hidden = true;
    legacyView([]);
    setSelected(null);
    panel().hidden = true;
    by('access').hidden = false;
    by('scope').textContent = 'Private operator console';
    alert('');
    if (hosted) { location.assign('/.auth/logout'); return; }
    by('operator-key').focus();
  });
  addEventListener('pagehide', () => {
    stopPoll();
    clearQr();
    key = '';
    accounts = [];
    senderScope = false;
    scopeEnvironment = null;
    clearRouting();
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
  if (hosted) {
    by('access').hidden = true;
    by('lock').textContent = 'Sign out';
    void runAction(null, 'Loading accounts…', async () => {
      await reload();
      panel().hidden = false;
    });
  }
})();
