using System.Security.Cryptography;

namespace Intelliman.Server.Poc;

// IM-110 (#16). The operator explicitly connects one local Mac window after Entra sign-in.
// A transferred MessagePort is private to those pages. Never send the result to window.opener.
internal static class TransferPage
{
    public static IResult Display(HttpContext context)
    {
        string nonce = Convert.ToBase64String(RandomNumberGenerator.GetBytes(24));
        context.Response.Headers.ContentSecurityPolicy = $"default-src 'none'; connect-src 'self'; " +
            $"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
        return Results.Content($$"""
            <!doctype html>
            <html lang="en"><head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>Sender A · TEST destination</title>
            <style nonce="{{nonce}}">
              body{background:#f0f6f6;color:#133031;font:17px/1.55 system-ui;margin:0}
              main{max-width:32rem;margin:10vh auto;background:white;padding:2rem;border:1px solid #d2dfde;border-radius:16px}
              h1{font-size:1.7rem;margin:.45rem 0 1rem}small{color:#235f5c;font-weight:700}
              button{background:#006557;color:white;font:inherit;font-weight:600;padding:.65rem 1.2rem;border:none;border-radius:.55rem}
              button:disabled{opacity:.5}button:enabled{cursor:pointer}#stage{font-weight:600}
            </style></head>
            <body><main><small>INTELLIMAN TEST</small><h1>Sender A destination</h1>
            <p>Use the local transfer window on the operator Mac. Check that its port matches before connecting.
            This page can reconnect the existing sender. It cannot pair an account or send messages.</p>
            <p id="stage" role="status">Signed in. Open the transfer from the operator Mac.</p>
            <button type="button" id="connect" hidden>Connect Sender A</button>
            </main><script nonce="{{nonce}}">
            'use strict';
            const button = document.getElementById('connect');
            const stage = document.getElementById('stage');
            const finish = (peer, message) => {
              peer.close();
              button.hidden = true;
              stage.textContent = message;
            };
            async function call(op, value) {
              const headers = {'X-Intelliman-Operation':op};
              if (value) headers['Content-Type'] = 'application/json';
              const response = await fetch('/operator/whatsapp/sender/' + op, {
                method:value ? 'POST' : 'GET', headers, body:value ? JSON.stringify(value) : undefined,
                credentials:'same-origin', redirect:'error', cache:'no-store', signal:AbortSignal.timeout(25000)
              });
              if (!response.ok) throw Error();
              return response.json();
            }
            function accept(event) {
              if (!window.opener || event.source !== window.opener || event.data !== 'intelliman-test-transfer-v1'
                  || !/^http:\/\/127\.0\.0\.1:[1-9][0-9]{3,4}$/.test(event.origin)
                  || Number(new URL(event.origin).port) < 1024 || event.ports.length !== 1) return;
              window.removeEventListener('message', accept);
              const peer = event.ports[0];
              window.opener = null;
              const stop = () => finish(peer, 'Transfer stopped. Close this window and check the Mac privately.');
              stage.textContent = 'Operator Mac port ' + new URL(event.origin).port;
              button.hidden = false;
              button.addEventListener('click', async () => {
                button.disabled = true;
                stage.textContent = 'Checking the linked sender…';
                try {
                  const start = performance.now();
                  for (;;) {
                    const result = await call('status');
                    if (performance.now() - start >= 90000) throw Error();
                    if (result.status === 'WORKING') break;
                    if (result.status !== 'STARTING') throw Error();
                    await new Promise(done => setTimeout(done, 1500));
                  }
                  let next = 'transfer-preview';
                  peer.onmessage = async ({data}) => {
                    const op = next;
                    next = null;
                    if (!op || data?.operation !== op || !data.input) return stop();
                    try {
                      const result = await call(op, data.input);
                      if (op === 'transfer-preview') {
                        stage.textContent = 'Compare Group Info in the private Mac window within ten minutes.';
                        next = 'transfer-release';
                      }
                      peer.postMessage({operation:op, result});
                      if (!next) finish(peer, 'Encrypted reply returned. Check the Mac for the final result and close this tab.');
                    } catch { stop(); }
                  };
                  stage.textContent = 'Linked. Waiting for the Mac.';
                  peer.postMessage({operation:'linked'});
                } catch { stop(); }
              }, {once:true});
            }
            window.addEventListener('message', accept);
            </script></body></html>
            """, "text/html");
    }
}
