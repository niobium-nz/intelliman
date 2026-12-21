using System.Security.Cryptography;

namespace Intelliman.Server.Poc;

internal static class SenderPage
{
    public static IResult Display(HttpContext context, bool choose, bool transfer)
    {
        string transferLink = transfer ? """<p><a href="/operator/whatsapp/sender/selection">Transfer the original TEST destination</a></p>""" : "";
        string nonce = Convert.ToBase64String(RandomNumberGenerator.GetBytes(24));
        context.Response.Headers.ContentSecurityPolicy = $"default-src 'none'; connect-src 'self'; img-src blob:; " +
            $"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
        return Results.Content($$"""
            <!doctype html>
            <html lang="en">
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>Sender A · Intelliman TEST</title>
            <style nonce="{{nonce}}">
              body { margin: 0; background: #eef3f0; color: #112f29; font: 17px/1.55 system-ui, sans-serif; }
              main { max-width: 30rem; margin: 7vh auto; padding: 2rem; background: white; border-radius: 1rem; }
              small { color: #236449; letter-spacing: .12em; font-weight: 700; }
              h1 { margin: .5rem 0; line-height: 1.2; }
              a { color: #105946; }
              img { width: min(100%, 360px); margin: 1rem auto; image-rendering: pixelated; }
              img:not([hidden]) { display: block; }
              button { border: 0; border-radius: .6rem; color: white; background: #095442; padding: .8rem 1rem; font: inherit; }
              button:disabled { background: #536962; }
              section { margin-top: 1rem; }
              label { display: block; margin-block: .75rem; }
              select, input[type=search] { display: block; width: 100%; color: inherit; background: white; border: 1px solid #718b82; padding: .5rem; font: inherit; }
              #detail { overflow-wrap: anywhere; font-weight: 600; }
              [hidden] { display: none; }
              footer { font-size: .9rem; margin-top: 2rem; color: #45635c; }
            </style>
            <main>
              <small>INTELLIMAN &nbsp; / &nbsp; TEST &nbsp; / &nbsp; OPERATOR VERIFIED</small>
              <h1>Sender A</h1>
              <p id="status" role="status">Checking the connection…</p>
              <img hidden alt="Scan with the Sender A phone in WhatsApp Linked devices">
              <button hidden type="button">Show pairing code</button>
              <a hidden href="/operator/login">Sign in again</a>
              {{transferLink}}
              <button hidden type="button" id="list">Load TEST groups</button>
              <section hidden id="chooser">
                <label>Find a group<input type="search" autocomplete="off" id="filter"></label>
                <label>TEST destination<select size="6" id="groups"></select></label>
                <p id="detail" aria-live="polite"></p>
                <label><input id="confirmed" type="checkbox" disabled> I verified this is the approved TEST group. At least two owner-controlled administrators retain access and I recorded them privately.</label>
                <button type="button" id="save" disabled>Save private selection</button>
              </section>
              <footer>Keep the code private. This page cannot send messages or change group membership.</footer>
            </main>
            <script nonce="{{nonce}}">
              const message = document.querySelector('p'), image = document.querySelector('img');
              const button = document.querySelector('button'), login = document.querySelector('a');
              let until = 0, refresh = 0, timer, closed = false;
              function hide() {
                image.hidden = true;
                if (image.hasAttribute('src')) URL.revokeObjectURL(image.src);
                image.removeAttribute('src');
              }
              async function read(op, choice) {
                const headers = {'X-Intelliman-Operation': op};
                const options = {};
                if (choice) {
                  headers['Content-Type'] = 'application/json';
                  options.method = 'POST';
                  options.body = JSON.stringify({choice, administratorsVerified: true});
                }
                const result = await fetch('/operator/whatsapp/sender/' + op, {
                  ...options, headers, cache: 'no-store', mode: 'same-origin', redirect: 'error',
                  signal: AbortSignal.timeout(['groups', 'select'].includes(op) ? 22000 : 8000)
                });
                if (result.status === 403) login.hidden = false;
                if (!result.ok || closed) throw Error(String(result.status));
                return result;
              }
              async function check() {
                button.hidden = true;
                try {
                  const {status} = await (await read('status')).json();
                  if (status === 'WORKING') {
                    hide();
                    list.hidden = {{(choose ? "false" : "true")}};
                    message.textContent = list.hidden ? 'Sender A is linked. Wait for the TEST destination selection step.'
                      : 'Sender A is linked. Load the groups only when you are ready to select a TEST destination.';
                    return;
                  }
                  if (status === 'SCAN_QR_CODE') {
                    if ({{(transfer ? "true" : "false")}}) throw Error();
                    if (Date.now() >= until) {
                      hide();
                      message.textContent = 'Have the Sender A phone ready. Open WhatsApp, then Linked devices and Link a device.';
                      button.hidden = false;
                      return;
                    }
                    if (Date.now() >= refresh) {
                      const blob = await (await read('qr')).blob();
                      if (closed || Date.now() >= until) throw Error();
                      hide();
                      image.src = URL.createObjectURL(blob);
                      image.hidden = false;
                      refresh = Date.now() + 8000;
                    }
                    message.textContent = 'Scan with Sender A. The code refreshes for two minutes.';
                  } else {
                    hide();
                    if (status !== 'STARTING') throw Error();
                    message.textContent = 'Sender A is starting…';
                  }
                  if (!closed) timer = setTimeout(check, 2000);
                } catch {
                  hide();
                  message.textContent = login.hidden ? 'Sender A is unavailable. Reload to check again.' : 'Your session ended.';
                }
              }
              button.onclick = () => { until = Date.now() + 120000; refresh = 0; check(); };
              const byId = id => document.getElementById(id);
              const list = byId('list'), chooser = byId('chooser'), groups = byId('groups'), filter = byId('filter');
              const detail = byId('detail'), confirmed = byId('confirmed'), save = byId('save');
              const reasons = {community: 'Community', membership: 'Membership unverified',
                administrators: 'Fewer than two administrators', restricted: 'Posting restricted',
                ambiguous: 'Indistinguishable groups', unsupported: 'Group details unavailable'};
              let rows = [], expiry;
              function clearGroups() {
                clearTimeout(expiry);
                rows = [];
                chooser.hidden = true;
                filter.value = '';
                groups.replaceChildren();
                detail.textContent = '';
                confirmed.checked = false;
                confirmed.disabled = save.disabled = true;
              }
              function describe(row) {
                const parts = [row.name || 'Unnamed group'];
                if (row.size != null) parts.push(row.size + ' members');
                if (row.created) parts.push(new Date(row.created * 1000).toISOString().slice(0,19).replace('T',' ') + ' UTC');
                if (row.reason) parts.push(reasons[row.reason]);
                return parts.join(' · ');
              }
              function render() {
                groups.replaceChildren();
                rows.forEach((row, i) => {
                  if ((row.name || '').toLowerCase().includes(filter.value.toLowerCase())) {
                    groups.add(new Option(describe(row), String(i)));
                  }
                });
                groups.selectedIndex = -1;
                groups.onchange();
                message.textContent = groups.length + ' of ' + rows.length + ' groups shown. Check the name, size and creation time.';
              }
              function failed(error) {
                clearGroups();
                list.disabled = false;
                list.hidden = !login.hidden;
                message.textContent = !login.hidden ? 'Your session ended.' : error.message === '409'
                  ? 'The group or account changed. Load the groups and check again.'
                  : 'Could not verify the full group list. Try a fresh read.';
              }
              list.onclick = async () => {
                clearGroups();
                list.disabled = true;
                message.textContent = 'Reading Sender A’s groups…';
                try {
                  const data = await (await read('groups')).json();
                  if (closed) return;
                  rows = data;
                  list.disabled = false;
                  chooser.hidden = false;
                  render();
                  expiry = setTimeout(() => {
                    clearGroups();
                    message.textContent = 'For privacy, the list has been cleared. Load it again to choose a group.';
                  }, 180000);
                } catch (error) { failed(error); }
              };
              filter.oninput = render;
              groups.onchange = () => {
                const row = rows[groups.value];
                detail.textContent = row ? describe(row) : '';
                confirmed.checked = false;
                confirmed.disabled = !row?.choice;
                save.disabled = true;
              };
              confirmed.onchange = () => { save.disabled = confirmed.disabled || !confirmed.checked; };
              save.onclick = async () => {
                const choice = rows[groups.value]?.choice;
                if (!choice || confirmed.disabled || !confirmed.checked) return;
                clearGroups();
                list.disabled = true;
                message.textContent = 'Checking the account and group again…';
                try {
                  const blob = await (await read('select', choice)).blob();
                  if (closed) return;
                  const link = document.createElement('a');
                  link.href = URL.createObjectURL(blob);
                  link.download = 'intelliman-test-destination.txt';
                  link.click();
                  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
                  list.hidden = true;
                  message.textContent = 'Check Downloads for intelliman-test-destination.txt. Keep it private. No route has been enabled.';
                } catch (error) { failed(error); }
              };
              addEventListener('pagehide', () => { closed = true; clearTimeout(timer); hide(); clearGroups(); });
              check();
            </script>
            </html>
            """, "text/html; charset=utf-8");
    }
}