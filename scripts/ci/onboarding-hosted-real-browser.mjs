// Real Chrome against the actual ASP.NET hosted operator endpoints through
// the test's loopback synthetic platform adapter. No external account/QR.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {setTimeout as delay} from 'node:timers/promises';

const origin = process.env.INTELLIMAN_REAL_BROWSER_ORIGIN;
assert.match(origin ?? '', /^http:\/\/127\.0\.0\.1:\d+$/);
const stage = process.env.INTELLIMAN_FIXTURE_CUSTODY_LABEL;
assert.ok(stage === 'TEST' || stage === 'PROD', 'exact fictional owning label required');
const page = '/operator/whatsapp/onboarding';
const probe = createServer();
probe.listen(0, '127.0.0.1');
await once(probe, 'listening');
const port = probe.address().port;
await new Promise((resolve, reject) => probe.close(error => error ? reject(error) : resolve()));
const driver = spawn(process.env.CHROMEWEBDRIVER ? process.env.CHROMEWEBDRIVER + '/chromedriver' : 'chromedriver',
  ['--port=' + port, '--allowed-ips=127.0.0.1'], {stdio: 'ignore'});
const exited = once(driver, 'exit').catch(() => {});
let browser;
async function call(method, path, body, timeout = 15000) {
  const response = await fetch('http://127.0.0.1:' + port + path, {
    method, headers: {'Content-Type': 'application/json'},
    body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(timeout)
  });
  const result = await response.json();
  assert.ok(response.ok, result.value?.message || 'WebDriver request failed');
  return result.value;
}
async function until(check, why) {
  const end = Date.now() + 17000;
  let last;
  while (Date.now() < end) {
    try { if (await check()) return; } catch (err) {last = err;}
    await delay(120);
  }
  throw new Error('Actual browser did not reach ' + why, {cause: last});
}
try {
  await until(async () => (await call('GET', '/status')).ready, 'Chrome driver');
  const created = await call('POST', '/session', {capabilities: {alwaysMatch: {
    browserName: 'chrome', 'goog:chromeOptions': {args: ['--headless=new', '--disable-dev-shm-usage',
      '--disable-background-networking', '--disable-sync', '--no-first-run', '--window-size=900,1100']}
  }}}, 35000);
  browser = '/session/' + created.sessionId;
  const run = (script, args=[]) => call('POST', browser + '/execute/sync', {script,args});
  const click = id => run('document.getElementById(arguments[0]).click()', [id]);
  const idle = () => until(() => run("return document.querySelector('#operation-status').hidden && !document.querySelector('main').hasAttribute('aria-busy')"), 'operator idle');
  const select = alias => run("Array.from(document.querySelectorAll('#accounts button')).find(b=>b.querySelector('strong').textContent===arguments[0]).click()",[alias]);
  const status = expected => until(() => run("return document.querySelector('#selected-status').textContent===arguments[0]",[expected]), expected);
  const contains = (selector, text) => until(() => run("return document.querySelector(arguments[0]).textContent.includes(arguments[1])",[selector,text]), text);
  await call('POST', browser + '/url', {url:origin+page});
  await until(() => run("return document.body.dataset.operatorAccess==='hosted' && !document.querySelector('#workspace').hidden && document.querySelector('#scope').textContent===arguments[0]",[stage+' · Sender']), 'actual signed-in fixture shell');
  await idle();
  assert.equal(await run("return document.querySelector('#legacy-accounts button').textContent"),'View saved aliases');
  await run("document.querySelector('#legacy-accounts button').click()");
  await contains('#legacy-saved','historical / Original-News');
  await idle();
  assert.equal(await run("return document.querySelector('#legacy-add-group').hidden && document.querySelector('#legacy-reference-box').hidden && document.querySelector('#notice').hidden"),true);

  await select('north');
  await contains('#saved','north / news');
  await idle();
  await click('load-groups');
  await contains('#notice','Checking this saved account');
  await until(()=>run("return !document.querySelector('#operation-status').hidden && document.querySelector('#load-groups').disabled"),'real group loading spinner');
  await until(()=>run("return !document.querySelector('#add-group').hidden"),'actual group availability');
  await idle();
  await run("document.querySelector('#group-choice').selectedIndex=1; document.querySelector('#group-alias').value='news-copy'; document.querySelector('#add-group').requestSubmit()");
  await contains('#notice','Saved and verified north / news-copy');
  await idle();
  await click('load-groups');
  await until(()=>run("return Array.from(document.querySelectorAll('#saved button')).length===2"),'verified same-account aliases');
  await idle();
  await run("document.querySelector('#saved button').click()");
  await until(()=>run("return !document.querySelector('#reference-box').hidden && JSON.parse(document.querySelector('#reference').value).AccountAlias==='north'"),'logical route reference');
  await idle();

  await click('pause-link');
  await until(()=>run("return !document.querySelector('#operation-status').hidden && document.querySelector('#pause-link').disabled && document.querySelector('#operation-label').textContent==='Pausing account…'"),'real pause spinner');
  await status('Waiting for pause confirmation');
  await run("document.querySelector('#pause-link').click()");
  await status('Stopped');
  await contains('#notice','Account paused.');
  await idle();
  await click('check-saved-link');
  await status('Stopped');
  await idle();
  await click('load-groups');
  await until(()=>run("return !document.querySelector('#add-group').hidden"),'same saved account restored');
  await idle();
  assert.equal(await run("return document.querySelector('#saved').textContent.includes('news-copy')"),true);

  // All these linking operations are synthetic on a test-only phone event;
  // there is no connector or actual WhatsApp session in this fixture.
  await run("document.querySelector('#account-alias').value='new-link';document.querySelector('#add-account').requestSubmit()");
  await until(()=>run("return !document.querySelector('#qr-box').hidden && document.querySelector('#qr').naturalWidth>0"),'fictional new QR');
  await idle();
  await click('refresh-link');
  await until(()=>run("return !document.querySelector('#qr-box').hidden && document.querySelector('#qr').naturalWidth>0"),'same pending QR');
  await idle();
  const scanned=await fetch(origin+'/fixture/scan',{method:'POST'});
  assert.equal(scanned.status,204);
  await click('check-link');
  await until(()=>run("return !document.querySelector('#group-panel').hidden && document.querySelector('#accounts').textContent.includes('new-link')"),'fictional link saved through actual app');
  await idle();
  await run("document.querySelector('#account-alias').value='pending-cancel';document.querySelector('#add-account').requestSubmit()");
  await until(()=>run("return !document.querySelector('#pairing').hidden && !document.querySelector('#qr-box').hidden"),'second pending slot');
  await idle();
  await click('cancel-link');
  await contains('#notice','Linking cancelled.');
  await idle();
  assert.equal(await run("return !document.querySelector('#accounts').textContent.includes('pending-cancel')"),true);
  await select('north');
  await idle();

  await click('routing-open');
  await until(()=>run("return !document.querySelector('#routing-workspace').hidden && document.querySelector('#routing-sender').value==='north' && document.querySelector('#routing-rows').children.length===1"),'actual routing catalog');
  await idle();
  await run(`const row=document.querySelector('#routing-rows').firstElementChild;
    const f=n=>row.querySelector('[data-route-field="'+n+'"]');
    f('source').value='page'; f('pageId').value='123'; f('watch').value='2026-12-25T00:00'; f('interval').value='1200';
    f('route').value='page-route'; f('destinations').value='news'; document.querySelector('#routing-backend').value='LurkApiPublic';
    document.querySelector('#routing-add').click();`);
  await until(()=>run("return document.querySelector('#routing-rows').children.length===2"),'second source row');
  await idle();
  await run(`const row=document.querySelector('#routing-rows').lastElementChild;
    const f=n=>row.querySelector('[data-route-field="'+n+'"]');
    f('kind').value='WhatsApp'; f('kind').dispatchEvent(new Event('change'));
    f('source').value='inbox'; f('reader').value='reader-a'; f('reader').dispatchEvent(new Event('change'));
    f('route').value='reader-route'; f('hop').value='Queue'; f('hop').dispatchEvent(new Event('change'));
    f('profile').value='0'; f('destinations').value='news';`);
  await until(()=>run("return !!document.querySelector('#routing-rows fieldset:last-child select[data-route-field=group] option[value=source-news]')"),'scoped reader groups');
  await idle();
  await run("document.querySelector('#routing-rows').lastElementChild.querySelector('[data-route-field=group]').value='source-news';document.querySelector('#routing-preview').click()");
  await contains('#routing-result','Draft is valid');
  await idle();
  await run("document.querySelector('#routing-form').requestSubmit()");
  await contains('#routing-result','Draft saved.');
  await idle();
  await click('routing-load');
  await contains('#routing-result','Opened saved draft.');
  await idle();
  await click('routing-prepare');
  await contains('#routing-result','Nothing is active.');
  await idle();
  assert.equal(await run("return document.querySelector('#reference-box').hidden && localStorage.length===0 && sessionStorage.length===0"),true);
  await click('lock');
  await until(()=>run("return location.pathname==='/.auth/logout'"),'fixture native sign-out');
  console.log('PASS actual hosted browser workflow');
} finally {
  if(browser) await call('DELETE', browser).catch(()=>{});
  if(driver.exitCode===null) { driver.kill(); await Promise.race([exited,delay(3000)]); }
}
