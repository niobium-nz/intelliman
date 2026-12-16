using System.Security.Cryptography;

namespace Intelliman.Server.Poc;

internal static class SenderPage
{
    public static IResult Display(HttpContext context)
    {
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
              footer { font-size: .9rem; margin-top: 2rem; color: #45635c; }
            </style>
            <main>
              <small>INTELLIMAN &nbsp; / &nbsp; TEST &nbsp; / &nbsp; OPERATOR VERIFIED</small>
              <h1>Sender A</h1>
              <p id="status" role="status">Checking the connection…</p>
              <img hidden alt="Scan with the Sender A phone in WhatsApp Linked devices">
              <button hidden type="button">Show pairing code</button>
              <a hidden href="/operator/login">Sign in again</a>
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
              async function read(op) {
                const result = await fetch('/operator/whatsapp/sender/' + op, {
                  headers: {'X-Intelliman-Operation': op}, cache: 'no-store',
                  mode: 'same-origin', redirect: 'error', signal: AbortSignal.timeout(8000)
                });
                if (result.status === 403) login.hidden = false;
                if (!result.ok || closed) throw Error();
                return result;
              }
              async function check() {
                button.hidden = true;
                try {
                  const {status} = await (await read('status')).json();
                  if (status === 'WORKING') {
                    hide();
                    message.textContent = 'Sender A is linked. Wait for the TEST destination selection step.';
                    return;
                  }
                  if (status === 'SCAN_QR_CODE') {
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
              addEventListener('pagehide', () => { closed = true; clearTimeout(timer); hide(); });
              check();
            </script>
            </html>
            """, "text/html; charset=utf-8");
    }
}