using System.Security.Cryptography;

namespace Intelliman.Server.Poc;

internal static class TrialPage
{
    public static IResult Display(HttpContext context, Guid? queueRun)
    {
        bool queue = queueRun.HasValue;
        string action = queue ? "authorize" : "deliver";
        string heading = queue ? "Sender A queue approval" : "Sender A client check · IM-106";
        string review = queueRun is Guid run ? $$"""
                <div class="sample"><small>ONE QUEUED TEXT</small><pre>{{System.Net.WebUtility.HtmlEncode(DeliveryTrial.QueueText(run))}}</pre></div>
                <p>Approval lasts 30 minutes. This page cannot send the post. After Sender A goes idle, one matching queue command can deliver this text.</p>
                <label><input type="checkbox" id="confirm"> I checked the group and its current members. At least two owner-controlled administrators are present. I authorize this queued TEST text once.</label>
                <button type="button" id="authorize" disabled>Authorize one queued text</button>
                """ : $$"""
                <div class="sample"><small>1 &nbsp; TEXT</small><pre>{{DeliveryTrial.Text}}</pre></div>
                <div class="sample"><small>2 &nbsp; IMAGE AND CAPTION</small>
                  <img width="240" alt="Three horizontal bands of blue, green and gold" src="data:image/png;base64,{{DeliveryTrial.Png}}">
                  <div>{{DeliveryTrial.Caption}}</div>
                </div>
                <label><input type="checkbox" id="confirm"> I checked the group and its current members. At least two owner-controlled administrators are present. I authorize Sender A to send these two posts to this TEST group now.</label>
                <button type="button" id="deliver" disabled>Send both IM-106 posts</button>
                """;
        string nonce = Convert.ToBase64String(RandomNumberGenerator.GetBytes(24));
        context.Response.Headers.ContentSecurityPolicy = $"default-src 'none'; connect-src 'self'; img-src data:; " +
            $"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
        return Results.Content($$"""
            <!doctype html>
            <html lang="en">
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>{{heading}} · TEST</title>
            <style nonce="{{nonce}}">
              * { box-sizing:border-box }
              body { margin:0; background:#eff4f1; color:#12352e; font:16px/1.5 system-ui,sans-serif }
              main { margin:5vh auto; padding:clamp(1rem,4vw,2rem); max-width:36rem; border-radius:1rem; background:white }
              small { color:#166653; font-size:.77rem; font-weight:750; letter-spacing:.12em }
              h1 { margin:.5rem 0; font-size:1.85rem; letter-spacing:-.04em }
              h2 { margin:.6rem 0 0; font-size:1.2rem; overflow-wrap:anywhere }
              p { margin:.6rem 0 } [hidden] { display:none }
              #status { border-left:3px solid #1a8866; padding:.4rem .9rem; margin:1rem 0; background:#eef8f2 }
              #detail, footer { color:#44645b; font-size:.92rem }
              .sample { padding:.8rem 1rem; margin:.75rem 0; background:#f2f5f4; border-radius:.7rem }
              pre { overflow-wrap:anywhere; font:inherit; white-space:pre-wrap; margin:.4rem 0 0 }
              img { display:block; width:12rem; max-width:100%; border-radius:.35rem; margin:.4rem 0 }
              input { max-width:100%; font:inherit; accent-color:#08634b }
              input[type=file] { display:block; margin:1rem 0; font-size:.95rem }
              input[type=checkbox] { width:1.2rem; height:1.2rem; vertical-align:middle }
              button { width:100%; padding:.85rem; border:0; border-radius:.5rem; font:inherit; font-weight:650; background:#075f4b; color:white; cursor:pointer }
              button:disabled { color:#e7edec; background:#516861; cursor:default }
              label { display:block; margin:1rem 0 } footer { margin-top:1.25rem }
            </style>
            <main>
              <small>INTELLIMAN &nbsp; / &nbsp; TEST &nbsp; / &nbsp; OPERATOR VERIFIED</small>
              <h1>{{heading}}</h1>
              <p role="status" id="status">Checking the saved WhatsApp login…</p>
              <section id="choose" hidden>
                <label>Choose <strong>intelliman-test-destination.txt</strong> from Downloads.
                  <input type="file" id="file" accept=".txt,text/plain"></label>
                <p>The protected TEST sender checks the saved reference. Previewing does not post anything.</p>
                <button type="button" id="preview" disabled>{{(queue ? "Preview queued text" : "Preview destination and posts")}}</button>
              </section>
              <section id="review" hidden>
                <small>DESTINATION</small>
                <h2><bdi id="name"></bdi></h2>
                <p id="detail"></p>
                {{review}}
              </section>
              <footer id="note">Keep the file and group information private. No pairing or membership changes are needed.</footer>
            </main>
            <script nonce="{{nonce}}">
              'use strict';
              const queue = {{(queue ? "true" : "false")}};
              const displayedRun = '{{queueRun?.ToString("D")}}';
              const displayedFixture = '{{(queue ? "" : DeliveryTrial.Fixture)}}';
              const el = id => document.getElementById(id);
              const status = text => { el('status').textContent = text; };
              const input = el('file'), confirm = el('confirm'), send = el('{{action}}'), preview = el('preview');
              const previewMs = {{(queue ? 2 : DeliveryTrial.PreviewMinutes) * 60000}};
              let ticket, timer, heartbeat, deadline, closed = false, submitted = false;
              function expire() { finish('Preview expired. No posts requested.'); }
              async function checkLink() {
                const current = ticket;
                if (!current || submitted || closed) return;
                if (performance.now() >= deadline) return expire();
                let linked = false;
                try { linked = (await call('status')).status === 'WORKING'; } catch {}
                // A late status reply must not override a submission or a closed page.
                if (!linked && ticket === current && !submitted && !closed)
                  finish('Session unavailable. No posts requested.');
              }
              function clear() {
                clearTimeout(timer);
                clearInterval(heartbeat);
                input.value = '';
                ticket = null;
                el('name').textContent = el('detail').textContent = '';
                el('review').hidden = el('choose').hidden = true;
                confirm.checked = false;
                send.disabled = preview.disabled = true;
              }
              function finish(text, storage) {
                clear();
                status(text);
                el('note').textContent = (!queue && storage ? 'Credential file check — ' + storage + '. ' : '') +
                  (queue ? 'Close this tab and report the stage. Keep the group and file private.' :
                    'Close this tab. Report only the stage and the two receipt outcomes. Keep group details private.');
              }
              async function call(op, data) {
                const reply = await fetch(location.pathname + '/' + op, {
                  method:data ? 'POST' : 'GET', credentials:'same-origin', redirect:'error', cache:'no-store',
                  headers:{'Content-Type':'application/json','X-Intelliman-Operation':op,
                    ...(queue && data ? {'X-Intelliman-Queue-Run':displayedRun} : {}),
                    ...(!queue && data ? {'X-Intelliman-Fixture':displayedFixture} : {})},
                  body:data ? JSON.stringify(data) : undefined, signal:AbortSignal.timeout(op === 'status' ? 8000 : op === 'preview' ? 25000 : 90000)
                });
                if (closed || !reply.ok) throw Error();
                return reply.json();
              }
              async function start() {
                const until = Date.now() + 90000;
                try {
                  while (!closed && Date.now() < until) {
                    const state = (await call('status')).status;
                    if (closed) return;
                    if (state === 'WORKING') {
                      status('Sender A is linked. Preview the saved destination before sending.');
                      el('choose').hidden = false;
                      return;
                    }
                    if (state === 'SCAN_QR_CODE') return finish('QR requested. Stop without scanning.');
                    if (state === 'FAILED') return finish('Session failed. No posts requested.');
                    await new Promise(done => setTimeout(done, 1800));
                  }
                  finish('Still starting. No posts requested.');
                } catch { finish('Sign-in or status unavailable. No posts requested.'); }
              }
              input.onchange = () => { preview.disabled = input.files.length !== 1 || submitted; };
              preview.onclick = async () => {
                if (preview.disabled || closed || submitted) return;
                const file = input.files[0];
                clear();
                status('Verifying the saved group and posting permissions…');
                try {
                  if (file.size > 82) throw Error();
                  const reference = (await file.text()).trim();
                  if (!/^test-sender-v1\.[0-9a-f]{64}$/.test(reference) || closed) throw Error();
                  const row = await call('preview', {reference});
                  if (closed) return;
                  if (row.stage === 'short-login') return finish('Too little sign-in time left for the full preview. No posts requested.');
                  if (row.stage === 'reserved') return finish(queue ? 'Queue trial already reserved. Do not retry.' : 'Trial already reserved. Check the phone. Do not retry.', row.storage);
                  if (row.stage !== 'preview') return finish('Group verification failed. No posts requested.', row.storage);
                  ticket = row.ticket;
                  el('name').textContent = row.name;
                  el('detail').textContent = row.size + ' members' + (row.created ? ' · Created ' + new Date(row.created * 1000).toISOString().slice(0,10) : '');
                  el('review').hidden = false;
                  status(queue ? 'Check the group and the queued text. The preview expires in two minutes.' :
                    'Check the destination and both posts. The preview expires in {{DeliveryTrial.PreviewMinutes}} minutes. Allow time for both posts before expiry.');
                  deadline = performance.now() + previewMs;
                  timer = setTimeout(expire, previewMs);
                  // Keep the ephemeral TEST replica active only while comparing the two posts.
                  if (!queue) heartbeat = setInterval(checkLink, 60000);
                } catch { finish('Preview unavailable. Check the saved file. No posts requested.'); }
              };
              confirm.onchange = () => { send.disabled = !confirm.checked || !ticket || submitted; };
              send.onclick = async () => {
                if (!ticket || !confirm.checked || send.disabled || closed || submitted) return;
                if (performance.now() >= deadline) return expire();
                submitted = true;
                const body = {ticket, {{(queue ? "confirmQueuePost" : "confirmBothPosts")}}:true};
                clear();
                status(queue ? 'Checking the group and recording approval. Keep this page open.' :
                  'Checking the group again and submitting the posts. Keep this page open. Do not retry.');
                try {
                  const outcome = await call('{{action}}', body);
                  if (queue) {
                    const message = outcome.stage === 'authorized' ? 'Queue approval saved. No text sent by this page.' :
                      outcome.stage === 'changed' ? 'Group or session changed. Approval declined.' :
                      outcome.stage === 'reserved' ? 'Queue trial already reserved. Do not retry.' : 'Approval unknown. Do not retry.';
                    return finish(message, outcome.storage);
                  }
                  const stages = {
                    accepted:'Both requests accepted. Verify the text, image and caption on a receiving phone.',
                    reserved:'Trial already reserved. Check the phone. Do not retry.',
                    changed:'The group, session or preview changed. No new submission.',
                    'text-uncertain':'Text outcome unknown. Image skipped. Do not retry.',
                    'text-only':'Text accepted. Image skipped. Do not retry.',
                    'image-uncertain':'Text accepted. Image outcome unknown. Do not retry.'
                  };
                  finish(stages[outcome.stage] || 'Outcome unknown. Do not retry.', outcome.storage);
                } catch { finish(queue ? 'Approval unknown. Do not retry.' : 'Outcome unknown. Check the receiving phone. Do not retry.'); }
              };
              addEventListener('pagehide', () => { closed = true; clear(); });
              clear();
              start();
            </script>
            </html>
            """, "text/html; charset=utf-8");
    }
}