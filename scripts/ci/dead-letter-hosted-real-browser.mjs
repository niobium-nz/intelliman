// Real Chrome against the actual mapped private dead-letter review through
// the fictional configured TEST/PROD-labelled backend and response-loss bridge. No provider/settle/send.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {setTimeout as delay} from 'node:timers/promises';

const origin = process.env.INTELLIMAN_REAL_BROWSER_ORIGIN;
assert.match(origin ?? '', /^http:\/\/127\.0\.0\.1:\d+$/);
const page = '/operator/dead-letter';
const custodyLabel=process.env.INTELLIMAN_FIXTURE_CUSTODY_LABEL;
assert.ok(['TEST','PROD'].includes(custodyLabel));
const credential=process.env.INTELLIMAN_FIXTURE_OPERATOR_KEY;
assert.match(credential??'',/^[a-f0-9]{64}$/);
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
  await until(async()=> (await call('GET','/status')).ready,'Chrome driver');
  const created=await call('POST','/session',{capabilities:{alwaysMatch:{
    browserName:'chrome','goog:chromeOptions':{args:['--headless=new','--disable-dev-shm-usage',
      '--disable-background-networking','--disable-sync','--no-first-run','--window-size=900,1100']}
  }}},35000);
  browser='/session/'+created.sessionId;
  const run=(script,args=[])=>call('POST',browser+'/execute/sync',{script,args});
  const click=id=>run('document.getElementById(arguments[0]).click()',[id]);
  const input=(id,value)=>run("const e=document.getElementById(arguments[0]); e.value=arguments[1]; e.dispatchEvent(new Event('input',{bubbles:true}));",[id,value]);
  const idle=()=>until(()=>run("return document.querySelector('#busy').textContent===''"),'review idle');
  const contains=(selector,text)=>until(()=>run("return document.querySelector(arguments[0]).textContent.includes(arguments[1])",[selector,text]),text);
  await call('POST',browser+'/url',{url:origin+page});
  await until(()=>run("return document.querySelector('#inspect').disabled && !!document.querySelector('#key')"),'private shell');
  assert.equal(await run("return document.querySelector('#custody').textContent"),'PRIVATE · '+custodyLabel);
  await input('key',credential);
  await click('inspect');
  await until(()=>run("return document.querySelector('#busy').textContent.includes('Inspecting') && document.querySelector('#inspect').disabled"),'real inspection spinner');
  await contains('#listing','1 item(s)');
  await idle();
  assert.equal(await run("return document.querySelector('#evidence option').textContent.includes('Evidence ') && !document.querySelector('#evidence option').textContent.includes('9007199254740993')"),true);
  await click('next');
  await contains('#listing','0 item(s)');
  await idle();
  assert.equal(await run("return document.querySelector('#next').disabled && document.querySelector('#preview').disabled"),true);
  await click('inspect');
  await contains('#listing','1 item(s)');
  await idle();
  await input('reason','synthetic browser response loss');
  await click('preview');
  await contains('#preview-result','Choose one returned target');
  await idle();
  assert.equal(await run("return document.querySelector('#admit').disabled && document.querySelector('#target').options[1].textContent.includes('9007199254740995')"),true);
  await run("const e=document.querySelector('#target');e.selectedIndex=1;e.dispatchEvent(new Event('change',{bubbles:true}));");
  await click('preview');
  await contains('#preview-result','Verified preview');
  await idle();
  // The Node protocol tests exercise both cancel and confirm. In this actual
  // browser fixture an explicit affirmative confirmation is simulated.
  await run("window.fixtureConfirmations=0;window.confirm=message=>{if(!message.includes('No send')||!message.includes('synthetic browser response loss'))return false;window.fixtureConfirmations++;return true;}");
  await click('admit');
  await contains('#receipt','Outcome unconfirmed');
  await idle();
  assert.equal(await run("return document.querySelector('#admit').disabled && document.querySelector('#inspect').disabled && !document.querySelector('#status').disabled && window.fixtureConfirmations===1"),true);
  await click('admit'); // disabled; no second record
  await click('status');
  await contains('#receipt','Original dead-letter not settled');
  await idle();
  assert.equal(await run("return !document.querySelector('#inspect').disabled && document.querySelector('#admit').disabled && localStorage.length===0 && sessionStorage.length===0"),true);
  console.log('PASS actual private dead-letter browser workflow');
} finally {
  if(browser) await call('DELETE',browser).catch(()=>{});
  if(driver.exitCode===null){driver.kill();await Promise.race([exited,delay(3000)]);}
}
