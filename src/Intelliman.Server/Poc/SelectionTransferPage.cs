using System.Security.Cryptography;

namespace Intelliman.Server.Poc;

internal static class SelectionTransferPage
{
    internal static IResult Display(HttpContext context, string sender)
    {
        string nonce = Convert.ToBase64String(RandomNumberGenerator.GetBytes(24));
        context.Response.Headers.ContentSecurityPolicy = $"default-src 'none'; connect-src 'self'; " +
            $"script-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
        return Results.Content($$"""
            <!doctype html>
            <html lang="en">
            <meta charset="utf-8">
            <title>Intelliman · Private TEST destination</title>
            <main>
              <h1>Transfer the original TEST destination</h1>
              <p>Use the private Mac helper. This page accepts only a blinded request and a one-time decision.</p>
              <p><a href="{{sender}}">Return to Sender A status</a>. Continue only after Sender A is linked.</p>
              <label for="request">Request from the Mac helper</label>
              <textarea id="request" maxlength="2048" autocomplete="off" spellcheck="false"></textarea>
              <button id="preview" type="button">Read the approved selection</button>
              <p id="result" role="status"></p>
              <label for="reply">Response for the Mac helper</label>
              <textarea id="reply" readonly autocomplete="off" spellcheck="false"></textarea>
              <label for="decision">One-time decision from the Mac helper</label>
              <textarea id="decision" maxlength="2048" autocomplete="off" spellcheck="false" disabled></textarea>
              <button id="release" type="button" disabled>Return the sealed selection</button>
              <p>This does not send a message or change membership. Keep the envelopes private.</p>
            </main>
            <script nonce="{{nonce}}">
              const byId = name => document.getElementById(name);
              const request = byId('request'), preview = byId('preview'), reply = byId('reply');
              const result = byId('result'), decision = byId('decision'), release = byId('release');
              function close() {
                preview.disabled = release.disabled = request.disabled = decision.disabled = true;
                request.value = decision.value = reply.value = '';
              }
              async function call(op, value) {
                const response = await fetch('{{sender}}/' + op, {
                  method:'POST', body:JSON.stringify(JSON.parse(value)), mode:'same-origin', redirect:'error',
                  cache:'no-store', headers:{'Content-Type':'application/json','X-Intelliman-Operation':op},
                  signal:AbortSignal.timeout(21000)
                });
                if (!response.ok) throw Error([400,403,503].includes(response.status) ? String(response.status) : 'service');
                return response.json();
              }
              preview.onclick = async () => {
                const input = request.value;
                close();
                try {
                  const summary = await call('selection-preview', input);
                  reply.value = JSON.stringify(summary);
                  result.textContent = 'Return this response to the Mac helper. Check the original group on your phone before confirming.';
                  decision.disabled = release.disabled = false;
                } catch (error) {
                  const reason = error instanceof SyntaxError ? ' Check the copied request.' :
                    ['400','403','503'].includes(error.message) ? ' The server returned ' + error.message + '.' : '';
                  result.textContent = 'The selection could not be verified. Nothing was transferred.' + reason;
                }
              };
              release.onclick = async () => {
                const input = decision.value;
                close();
                try {
                  const envelope = await call('selection-release', input);
                  reply.value = JSON.stringify(envelope);
                  result.textContent = 'Return this sealed response to the Mac helper, then close the page.';
                } catch {
                  result.textContent = 'The transfer could not be confirmed. Do not repeat this decision.';
                }
              };
              addEventListener('pagehide', close);
            </script>
            </html>
            """, "text/html; charset=utf-8");
    }
}
