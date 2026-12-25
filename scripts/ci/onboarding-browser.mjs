// The actual shipped HTML/CSS/JS in Chrome, with only a loopback fictional API.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {randomBytes} from 'node:crypto';
import {mkdir, readFile, writeFile} from 'node:fs/promises';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {setTimeout as delay} from 'node:timers/promises';
import {test} from 'node:test';

const base = '/operator/whatsapp/onboarding';
const boundary = base + '/api';
const key = randomBytes(32).toString('hex');
const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC', 'base64');
const rotatedImage = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAIAAAB7QOjdAAAAEklEQVR4AQEHAPj/AP8AAP8AAAj+Af/qXXn3AAAAAElFTkSuQmCC', 'base64');
const choose = 'a'.repeat(64);
const assets = new URL('../../src/Intelliman.Server/Onboarding/Assets/', import.meta.url);
const files = new Map([[base, ['index.html', 'text/html']], [base + '/style.css', ['onboarding.css', 'text/css']],
  [base + '/app.js', ['onboarding.js', 'text/javascript']]]);

function reply(res, code, body, type = 'application/json') {
  res.writeHead(code, {'Content-Type': type, 'Cache-Control': 'private, no-store',
    'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"});
  res.end(code === 204 ? undefined : type === 'application/json' ? JSON.stringify(body) : body);
}

async function listen(server) {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return 'http://127.0.0.1:' + server.address().port;
}

async function until(check, label) {
  const end = Date.now() + 15000;
  let last;
  while (Date.now() < end) {
    try {
      if (await check()) return;
    } catch (error) {
      last = error;
    }
    await delay(150);
  }
  throw new Error('Did not reach ' + label, {cause: last});
}

test('private onboarding UI links a second account, keeps the first, saves an alias, and locks', {timeout: 90000}, async () => {
  let scanned = false, refreshed = false, active = true, legacyAvailable = false, legacySaved = false;
  let rotateCode = false, qrConflict = false, groupConnecting = true, pausePending = false, pauseChecks = 0;
  const calls = [];
  const linked = new Map([['existing', {alias: 'existing', status: 'Linked'}]]);
  const aliases = new Map();
  let routingSaved = null, hostedBrowser = false;
  const hostedStatusOrigins = [];
  let groupWait = null, statusWait = null, rejectGroup = false;
  const draftId = 'draft-' + 'b'.repeat(64);
  const expectedDraft = {
    senderAccountAlias: 'second',
    pageSettings: {backend: 'LurkApiPublic', intervalSeconds: 1800, timeoutSeconds: 90, batchLimit: 4},
    sources: [
      {kind: 'FacebookPage', alias: 'page', pageId: '123', watchStartUtc: '2026-12-25T00:00:00Z', intervalSeconds: 1200},
      {kind: 'WhatsApp', alias: 'inbox', accountAlias: 'reader-a', groupAlias: 'source-news'}
    ],
    routes: [
      {alias: 'page-route', sourceKind: 'FacebookPage', sourceAlias: 'page', nextHop: 'Destination',
        destinations: [{accountAlias: 'second', groupAlias: 'news'}]},
      {alias: 'reader-route', sourceKind: 'WhatsApp', sourceAlias: 'inbox', nextHop: 'Queue',
        destinations: [{accountAlias: 'second', groupAlias: 'news'}], rewriteProfileId: 'brief', rewriteProfileVersion: 'v1'}
    ]
  };
  const fixture = createServer(async (req, res) => {
    try {
      const file = files.get(req.url);
      if (file) {
        const content = await readFile(new URL(file[0], assets));
        return reply(res, 200, hostedBrowser && req.url === base
          ? content.toString('utf8').replace('data-operator-access="loopback"', 'data-operator-access="hosted"') : content, file[1]);
      }
      if (req.url === '/.auth/logout' && hostedBrowser) {
        hostedBrowser = false;
        return reply(res, 200, 'Signed out of synthetic platform session', 'text/plain');
      }
      if (!req.url?.startsWith(boundary + '/') || (hostedBrowser ? req.headers.authorization !== undefined : req.headers.authorization !== 'Bearer ' + key)) {
        return reply(res, req.url?.startsWith(boundary + '/') ? 401 : 404, {});
      }
      // Match the production hosted browser's exact-origin admission before invoking an API.
      // The loopback fixture origin is deliberately fictional; no authenticated principal or provider enters it.
      if (hostedBrowser && req.method === 'POST') {
        if (req.url.endsWith('/status')) hostedStatusOrigins.push(req.headers.origin ?? '(absent)');
        if (req.headers.origin !== 'http://' + req.headers.host || req.headers['sec-fetch-site'] !== 'same-origin')
          return reply(res, 403, {});
      }
      calls.push(req.method + ' ' + req.url.slice(boundary.length));
      let body = {};
      if (req.method === 'POST') {
        assert.equal(req.headers['x-intelliman-operation'], req.url.startsWith(boundary + '/routing/') ? 'routing-draft' : 'onboarding');
        const chunks = [];
        for await (const chunk of req) chunks.push(chunk);
        body = JSON.parse(Buffer.concat(chunks).toString('utf8'));
      }
      const segments = req.url.slice(boundary.length + 1).split('/');
      const [resource, name, action, subaction] = segments;
      if (resource === 'routing') {
        if (name === 'choices' && req.method === 'GET') return reply(res, 200, {
          linkedReaders: ['reader-a'], pageBackends: ['ScrapeCreatorsPublic', 'LurkApiPublic'],
          rewriteProfiles: [{profileId: 'brief', version: 'v1'}]
        });
        if (name === 'readers' && action === 'reader-a' && subaction === 'groups' && req.method === 'GET')
          return reply(res, 200, ['source-news']);
        if (name === 'preview' && req.method === 'POST') {
          assert.deepEqual(body, expectedDraft);
          return reply(res, 200, body);
        }
        if (name === 'drafts') {
          if (req.method === 'POST' && action === draftId && subaction === 'prepare' && routingSaved) {
            assert.deepEqual(body, {});
            return reply(res, 200, {revision: 'r-' + 'a'.repeat(64), draftId, environment: 'Test',
              createdUtc: routingSaved.createdUtc, state: 'Prepared'});
          }
          if (req.method === 'POST') {
            assert.deepEqual(body, expectedDraft);
            assert.equal(routingSaved, null);
            routingSaved = {draftId, environment: 'Test', createdUtc: '2026-12-25T00:00:00Z', draft: body};
            return reply(res, 200, routingSaved);
          }
          if (action === draftId && routingSaved) return reply(res, 200, routingSaved);
          if (!action) return reply(res, 200, routingSaved ? [{
            draftId, senderAccountAlias: 'second', sourceCount: 2, routeCount: 2, createdUtc: routingSaved.createdUtc
          }] : []);
        }
        return reply(res, 404, {});
      }
      if (resource === 'legacy') {
        // Product's hosted OnboardingEndpoint never maps this emergency
        // proxy-only route. A visible hosted action must not call it.
        if (hostedBrowser) return reply(res, 404, {});
        assert.equal(name, 'historical');
        assert.equal(action, 'groups');
        assert.equal(segments.length, 3);
        if (!legacyAvailable) return reply(res, 503, {});
        const original = {alias: 'Original-News', name: 'Example original group', selectable: true};
        const extra = {alias: 'more-news', name: 'Example additional group', selectable: true};
        if (req.method === 'POST') {
          assert.deepEqual(body, {alias: 'more-news', choice: choose});
          assert.equal(legacySaved, false);
          legacySaved = true;
          return reply(res, 200, extra);
        }
        return reply(res, 200, {saved: legacySaved ? [original, extra] : [original],
          available: [{choice: choose, name: extra.name, memberCount: 6, createdAt: null}]});
      }
      assert.equal(resource, 'accounts');
      const saved = aliases.get(name);
      if (!name) {
        if (req.method === 'GET') return reply(res, 200, {
          environment: 'TEST', role: 'Sender', accounts: [...linked.values()], routingDrafts: true,
          legacyGroupChecks: !hostedBrowser,
          legacyAccounts: [{alias: 'historical', lastVerifiedAtUtc: '2026-12-22T00:00:00Z',
            drafts: [{accountAlias: 'historical', groupAlias: 'Original-News'}]}]
        });
        assert.equal(linked.has(body.alias), false);
        linked.set(body.alias, {alias: body.alias, status: 'Pending'});
        return reply(res, 204);
      }
      if (!linked.has(name)) return reply(res, 404, {});
      if (action === 'refresh') {
        assert.equal(req.method, 'POST');
        assert.equal(name, 'second');
        assert.equal(linked.get(name).status, 'Pending');
        assert.equal(refreshed, false);
        refreshed = true;
        return reply(res, 204);
      }
      if (action === 'status') {
        assert.equal(req.method, 'POST');
        if (hostedBrowser && statusWait) { const wait = statusWait; statusWait = null; await wait; }
        if (pausePending && name === 'second') {
          return reply(res, 200, {alias: name, status: ++pauseChecks === 1 ? 'Linked' : 'Stopped'});
        }
        if (scanned && name === 'second') linked.set(name, {alias: name, status: 'Linked'});
        return reply(res, 200, {alias: name, status: linked.get(name).status === 'Linked' ? 'Linked' :
          (name === 'second' && !refreshed ? 'Stopped' : 'ScanQrCode')});
      }
      if (action === 'qr') {
        assert.equal(name, 'second');
        if (qrConflict) return reply(res, 409, {});
        return reply(res, 200, rotateCode ? rotatedImage : image, 'image/png');
      }
      if (action === 'pause') {
        assert.equal(linked.get(name).status, 'Linked');
        assert.equal(pausePending, false);
        pausePending = true;
        return reply(res, 200, {alias: name, status: 'Pausing'});
      }
      if (action === 'cancel') {
        assert.equal(linked.get(name).status, 'Pending');
        linked.delete(name);
        return reply(res, 204);
      }
      assert.equal(action, 'groups');
      if (req.method === 'GET') return reply(res, 200, saved ? [{...saved, selectable: false}] : []);
      if (subaction === 'news' && segments[4] === 'reference') {
        assert.ok(active);
        assert.equal(name, 'second');
        return reply(res, 200, {accountAlias: name, groupAlias: subaction});
      }
      if (subaction === 'export') {
        assert.ok(active);
        assert.equal(name, 'second');
        assert.deepEqual(body, {aliases: 'news'});
        return reply(res, 200, {environment: 'TEST', accountAlias: name, slot: 'im-0123456789abcdef0123456789abcdef',
          accountFingerprint: 'a'.repeat(64), destinationGroups: {news: '123456789@g.us'}});
      }
      if (subaction === 'check') {
        if (groupWait) { const wait = groupWait; groupWait = null; await wait; }
        if (rejectGroup) return reply(res, 403, {});
        if (groupConnecting) {
          groupConnecting = false;
          return reply(res, 503, {code: 'account-starting'});
        }
        return reply(res, 200, {
          saved: saved ? [{...saved, selectable: active}] : [],
          available: active ? [{choice: choose, name: '<Example group>', memberCount: 4, createdAt: null}] : []
        });
      }
      assert.equal(body.choice, choose);
      assert.equal(body.alias, 'news');
      assert.equal(name, 'second');
      const group = {alias: 'news', name: '<Example group>', selectable: true};
      aliases.set(name, group);
      reply(res, 200, group);
    } catch {
      reply(res, 500, {});
    }
  });

  let driver, driverDone;
  try {
    const app = await listen(fixture);
    const probe = createServer();
    const webdriver = await listen(probe);
    const port = probe.address().port;
    await new Promise((resolve, reject) => probe.close(error => error ? reject(error) : resolve()));
    driver = spawn(process.env.CHROMEWEBDRIVER ? process.env.CHROMEWEBDRIVER + '/chromedriver' : 'chromedriver',
      ['--port=' + port, '--allowed-ips=127.0.0.1'], {stdio: 'ignore'});
    driverDone = once(driver, 'exit').catch(() => {});
    async function rpc(method, path, body, timeout = 15000) {
      let response;
      try {
        response = await fetch(webdriver + path, {
          method, headers: {'Content-Type': 'application/json'}, body: body === undefined ? undefined : JSON.stringify(body),
          signal: AbortSignal.timeout(timeout)
        });
      } catch (error) {
        throw new Error('WebDriver ' + method + ' ' + path + ' did not respond within its request budget', {cause: error});
      }
      const result = await response.json();
      assert.ok(response.ok, result.value?.message || 'WebDriver request failed');
      return result.value;
    }

    await until(async () => (await rpc('GET', '/status')).ready, 'Chromedriver');
    const response = await rpc('POST', '/session', {capabilities: {alwaysMatch: {
      browserName: 'chrome', 'goog:chromeOptions': {args: ['--headless=new', '--disable-dev-shm-usage',
        '--disable-background-networking', '--disable-sync', '--no-first-run', '--window-size=425,900']}
    }}}, 35000); // A cold hosted Chrome launch has a separate budget; fixture assertions are unchanged.
    const prefix = '/session/' + response.sessionId;
    const run = (script, args = []) => rpc('POST', prefix + '/execute/sync', {script, args});
    const idle = () => until(() => run("return document.querySelector('#operation-status').hidden && !document.querySelector('main').hasAttribute('aria-busy')"), 'manual operation settled');
    async function progress(id, label) {
      await until(() => run("return !document.querySelector('#operation-status').hidden && document.querySelector('#operation-label').textContent === arguments[1] && document.getElementById(arguments[0]).disabled && document.getElementById(arguments[0]).dataset.loading === 'true'", [id, label]), label);
      assert.equal(await run("return document.querySelector('#refresh').disabled && document.querySelector('main').getAttribute('aria-busy') === 'true' && document.querySelector('#operation-status').getAttribute('role') === 'status' && getComputedStyle(document.querySelector('#operation-status .spinner')).display !== 'none'"), true);
    }
    await rpc('POST', prefix + '/url', {url: app + base});
    await until(() => run("return !!document.querySelector('#unlock')"), 'operator page');
    await run("document.querySelector('#operator-key').value = arguments[0]; document.querySelector('#unlock').requestSubmit()", [key]);
    await until(() => run("return document.querySelector('#scope').textContent === 'TEST · Sender'"), 'authenticated scope');
    await idle();
    assert.equal(await run("return document.querySelector('#legacy-accounts').textContent.includes('Original-News')"), true);
    assert.equal(calls.filter(c => c.includes('/legacy/')).length, 0);
    await run("document.querySelector('#legacy-accounts button').click()");
    await until(() => run("return document.querySelector('#notice').textContent.includes('original TEST operator is unavailable')"), 'historical only while owner unavailable');
    await idle();
    assert.equal(await run("return document.querySelector('#legacy-add-group').hidden"), true);
    legacyAvailable = true;
    await run("document.querySelector('#legacy-accounts button').click()");
    await until(() => run("return !document.querySelector('#legacy-add-group').hidden && document.querySelector('#legacy-saved').textContent.includes('Original-News')"), 'live legacy groups');
    await idle();
    await run("document.querySelector('#legacy-group-choice').selectedIndex = 1; document.querySelector('#legacy-group-alias').value = 'more-news'; document.querySelector('#legacy-add-group').requestSubmit()");
    await until(() => run("return document.querySelector('#legacy-saved').textContent.includes('more-news') && document.querySelector('#notice').textContent.includes('historical / more-news')"), 'saved legacy alias');
    await idle();
    assert.equal(calls.filter(c => c === 'POST /legacy/historical/groups').length, 1);
    await run("document.querySelector('#legacy-saved li:last-child button').click()");
    await until(() => run("return !document.querySelector('#legacy-reference-box').hidden && JSON.parse(document.querySelector('#legacy-reference').value).GroupAlias === 'more-news'"), 'verified original runtime route reference');
    await idle();
    await run("document.querySelector('#account-alias').value = 'second'; document.querySelector('#add-account').requestSubmit()");
    await until(() => run("return !document.querySelector('#pairing').hidden && document.querySelector('#pairing-status').textContent === 'Stopped'"), 'pending slot is stopped');
    await idle();
    await run("document.querySelector('#refresh-link').click()");
    await until(() => run("return !document.querySelector('#qr-box').hidden && document.querySelector('#qr').naturalWidth > 0"), 'private QR on the same pending slot');
    await idle();
    rotateCode = true;
    await until(() => run("return !document.querySelector('#qr-box').hidden && document.querySelector('#qr').naturalWidth === 2"), 'provider rotation while status stays ready');
    qrConflict = true;
    await until(() => run("return document.querySelector('#qr-box').hidden && !document.querySelector('#qr').hasAttribute('src')"), 'old code hidden on status/read race');
    assert.equal(await run("return document.querySelector('#operation-status').hidden"), true, 'background QR polling does not show a manual spinner');
    qrConflict = false;
    await until(() => run("return !document.querySelector('#qr-box').hidden && document.querySelector('#qr').naturalWidth === 2"), 'same slot resumes displaying the current code');
    assert.equal(calls.filter(c => c === 'POST /accounts/second/refresh').length, 1);
    assert.equal(calls.filter(c => c === 'POST /accounts').length, 1);
    scanned = true;
    await run("document.querySelector('#check-link').click()");
    await until(() => run("return !document.querySelector('#group-panel').hidden && document.querySelector('#accounts').textContent.includes('existing')"), 'linked account');
    await idle();
    await idle();
    let releaseGroup;
    groupWait = new Promise(resolve => { releaseGroup = resolve; });
    await run("document.querySelector('#load-groups').click()");
    await progress('load-groups', 'Checking receiving groups…');
    await until(() => calls.filter(c => c === 'POST /accounts/second/groups/check').length === 1, 'deliberately delayed group request');
    await run("document.querySelector('#load-groups').click(); document.querySelector('#refresh').click()");
    assert.equal(calls.filter(c => c === 'POST /accounts/second/groups/check').length, 1);
    releaseGroup();
    await until(() => run("return !document.querySelector('#add-group').hidden"), 'group picker after the saved account connects');
    await idle();
    assert.equal(await run("return !document.querySelector('#load-groups').disabled && !document.querySelector('#refresh').disabled && !document.querySelector('#load-groups').hasAttribute('data-loading')"), true);
    assert.equal(calls.filter(c => c === 'POST /accounts/second/groups/check').length, 2);
    await run("document.querySelector('#group-choice').selectedIndex = 1; document.querySelector('#group-alias').value = 'news'; document.querySelector('#add-group').requestSubmit()");
    await until(() => run("return document.querySelector('#notice').textContent.includes('Saved and verified second / news')"), 'saved alias');
    await idle();
    assert.equal(await run("return document.querySelector('#saved').textContent.includes('<Example group>')"), true);
    await run("document.querySelector('#load-groups').click()");
    await until(() => run("return !!document.querySelector('#saved button')"), 'verified route selection');
    await idle();
    await run("document.querySelector('#saved button').click()");
    await until(() => run("return !document.querySelector('#reference-box').hidden && JSON.parse(document.querySelector('#reference').value).AccountAlias === 'second'"), 'scoped route reference');
    await idle();
    // Capture the fictional download in-memory; no actual private browser file or ID in the page.
    await run("const create = URL.createObjectURL; URL.createObjectURL = function(blob) { URL.createObjectURL = create; blob.text().then(value => window.fixtureBindingFile = JSON.parse(value)); return create.call(this, blob); }; const click = HTMLAnchorElement.prototype.click; HTMLAnchorElement.prototype.click = function() { HTMLAnchorElement.prototype.click = click; window.fixtureBindingName = this.download; }; document.querySelector('.binding-choice').checked = true; document.querySelector('#export-bindings').click()");
    await until(() => run("return window.fixtureBindingName === 'intelliman-private-sender-bindings.json' && window.fixtureBindingFile?.destinationGroups?.news === '123456789@g.us'"), 'explicit private selected-binding download');
    await idle();
    assert.equal(calls.filter(c => c === 'POST /accounts/second/groups/export').length, 1);
    assert.equal(await run("return document.body.textContent.includes('123456789@g.us')"), false);
    if (process.env.IM171_FIXTURE_ARTIFACT) {
      await mkdir('artifacts/verification', {recursive: true});
      const snapshot = await rpc('GET', prefix + '/screenshot');
      await writeFile('artifacts/verification/whatsapp-onboarding-fictional.png', Buffer.from(snapshot, 'base64'));
    }
    active = false;
    await run("document.querySelector('#load-groups').click()");
    await until(() => run("return document.querySelector('#saved').textContent.includes('Access not verified')"), 'changed access');
    await idle();
    await run("document.querySelector('#pause-link').click()");
    await until(() => run("return document.querySelector('#notice').textContent.includes('Account paused.')"), 'paused account after readback');
    await idle();
    assert.equal(calls.filter(c => c === 'POST /accounts/second/pause').length, 1);
    assert.equal(pauseChecks, 2);
    // Both source kinds, per-Page polling, separate reader aliases, direct and Queue next hops.
    await run("document.querySelector('#routing-open').click()");
    await until(() => run("return !document.querySelector('#routing-workspace').hidden && document.querySelector('#routing-sender').value === 'second' && document.querySelector('#routing-rows').children.length === 1"), 'routing editor');
    await idle();
    await run(`const row = document.querySelector('#routing-rows').firstElementChild;
      const f = n => row.querySelector('[data-route-field="' + n + '"]');
      f('source').value='page'; f('pageId').value='123'; f('watch').value='2026-12-25T00:00:00'; f('interval').value='1200';
      f('route').value='page-route'; f('destinations').value='news';
      document.querySelector('#routing-backend').value='LurkApiPublic';
      document.querySelector('#routing-add').click();`);
    await until(() => run("return document.querySelector('#routing-rows').children.length === 2"), 'second source row');
    await idle();
    await run(`const row = document.querySelector('#routing-rows').lastElementChild;
      const f = n => row.querySelector('[data-route-field="' + n + '"]');
      f('kind').value='WhatsApp'; f('kind').dispatchEvent(new Event('change'));
      f('source').value='inbox'; f('reader').value='reader-a'; f('reader').dispatchEvent(new Event('change'));
      f('route').value='reader-route'; f('hop').value='Queue'; f('hop').dispatchEvent(new Event('change'));
      f('profile').value='0'; f('destinations').value='news';`);
    await until(() => run("return !!document.querySelector('#routing-rows fieldset:last-child select[data-route-field=group] option[value=source-news]') || !!document.querySelector('select[data-route-field=group] option[value=source-news]')"), 'reader scoped group alias');
    await idle();
    await run(`const row=document.querySelector('#routing-rows').lastElementChild;
      row.querySelector('[data-route-field=group]').value='source-news'; document.querySelector('#routing-preview').click();`);
    await until(() => run("return document.querySelector('#routing-result').textContent.includes('Draft is valid') && document.querySelector('#routing-summary').textContent.includes('Queue (brief / v1)')"), 'validated logical draft');
    await idle();
    assert.equal(routingSaved, null);
    await run("document.querySelector('#routing-form').requestSubmit()");
    await until(() => run("return document.querySelector('#routing-result').textContent.includes('Draft saved.') && document.querySelector('#routing-saved').value.startsWith('draft-')"), 'saved draft receipt');
    await idle();
    assert.deepEqual(routingSaved.draft, expectedDraft);
    await run("document.querySelector('#routing-load').click()");
    await until(() => run("return document.querySelector('#routing-result').textContent.includes('Opened saved draft.') && document.querySelector('#routing-rows').children.length === 2"), 'reopened immutable logical draft');
    await idle();
    assert.equal(await run("return document.querySelector('#routing-rows').lastElementChild.querySelector('[data-route-field=group]').value"), 'source-news');
    await run("document.querySelector('#routing-prepare').click()");
    await until(() => run("return document.querySelector('#routing-result').textContent.includes('Prepared revision r-') && document.querySelector('#routing-result').textContent.includes('Nothing is active.')"), 'prepared private revision summary');
    await idle();
    assert.equal(calls.filter(c => c === 'POST /routing/drafts/' + draftId + '/prepare').length, 1);
    assert.equal(calls.filter(c => c === 'POST /routing/preview').length, 1);
    assert.equal(calls.filter(c => c === 'POST /routing/drafts').length, 1);
    assert.equal(await run("return document.documentElement.scrollWidth <= innerWidth"), true);
    await run("document.querySelector('#lock').click()");
    await until(() => run("return document.querySelector('#workspace').hidden && !document.querySelector('#access').hidden"), 'locked console');
    assert.equal(await run("return document.querySelector('#operator-key').value === '' && localStorage.length === 0 && sessionStorage.length === 0 && document.querySelector('#routing-rows').children.length === 0 && document.querySelector('#routing-summary').children.length === 0"), true);
    assert.equal(calls.filter(c => c === 'POST /accounts/second/groups').length, 1);
    assert.ok(calls.every(c => !/send|messages|history/.test(c)));
    // Use the server-marked platform-authenticated page with no bearer copied into the browser.
    hostedBrowser = true;
    await rpc('POST', prefix + '/url', {url: app + base});
    await until(() => run("return document.body.dataset.operatorAccess === 'hosted' && !document.querySelector('#workspace').hidden && document.querySelector('#scope').textContent === 'TEST · Sender'"), 'synthetic hosted sign-in session');
    await idle();
    assert.equal(await run("return document.querySelector('#access').hidden && document.querySelector('#operator-key').value === '' && document.querySelector('#lock').textContent === 'Sign out'"), true);
    const oldLegacyCalls = calls.filter(c => c.includes('/legacy/')).length;
    assert.equal(await run("return document.querySelector('#legacy-accounts button').textContent"), 'View saved aliases');
    await run("document.querySelector('#legacy-accounts button').click()");
    await until(() => run("return !document.querySelector('#legacy-groups').hidden && document.querySelector('#legacy-saved').textContent.includes('Original-News') && document.querySelector('#legacy-group-status').textContent.includes('Last verified')"), 'hosted historical aliases');
    await idle();
    assert.equal(calls.filter(c => c.includes('/legacy/')).length, oldLegacyCalls);
    assert.equal(await run("return document.querySelector('#notice').hidden && document.querySelector('#legacy-add-group').hidden && document.querySelector('#legacy-reference-box').hidden && document.querySelector('#legacy-saved').textContent.includes('Current access not checked')"), true);
    await run("document.querySelector('#accounts li:last-child button').click()");
    await until(() => run("return document.querySelector('#saved').textContent.includes('second / news')"), 'hosted saved aliases');
    await idle();
    assert.equal(await run("return document.querySelector('#export-panel').hidden"), true);
    // Regress the actual hosted saved-account status button, not just read-only list/render.
    await idle();
    let releaseStatus;
    statusWait = new Promise(resolve => { releaseStatus = resolve; });
    await run("document.querySelector('#check-saved-link').click()");
    await progress('check-saved-link', 'Checking link status…');
    await until(() => hostedStatusOrigins.length === 1, 'hosted saved-account status POST observed');
    assert.equal(hostedStatusOrigins[0], app, 'browser must send exact origin for hosted status POST with no-referrer page policy');
    await run("document.querySelector('#check-saved-link').click()");
    assert.equal(hostedStatusOrigins.length, 1);
    releaseStatus();
    await until(() => run("return document.querySelector('#selected-status').textContent === 'Stopped'"), 'hosted saved-account status success');
    await idle();
    assert.equal(await run("return document.querySelector('#notice').hidden"), true);
    // A delayed hosted rejection must clear progress and restore buttons, without another request.
    rejectGroup = true;
    const beforeRejected = calls.filter(c => c === 'POST /accounts/second/groups/check').length;
    groupWait = new Promise(resolve => { releaseGroup = resolve; });
    await run("document.querySelector('#load-groups').click()");
    await progress('load-groups', 'Checking receiving groups…');
    await until(() => calls.filter(c => c === 'POST /accounts/second/groups/check').length === beforeRejected + 1, 'delayed hosted rejection request');
    releaseGroup();
    await until(() => run("return document.querySelector('#notice').textContent.includes('not authorized')"), 'hosted error shown');
    await idle();
    assert.equal(calls.filter(c => c === 'POST /accounts/second/groups/check').length, beforeRejected + 1);
    assert.equal(await run("return !document.querySelector('#load-groups').disabled && !document.querySelector('#lock').disabled"), true);
    await run("document.querySelector('#lock').click()");
    await until(() => run("return location.pathname === '/.auth/logout'"), 'native sign-out');
    assert.equal(hostedBrowser, false);
    await rpc('DELETE', prefix);
  } finally {
    if (driver && driver.exitCode === null) {
      driver.kill();
      await Promise.race([driverDone, delay(3000)]);
    }
    fixture.closeAllConnections();
    await new Promise(resolve => fixture.close(resolve));
  }
});
