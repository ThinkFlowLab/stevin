// The pairing page (server/door.py): the link's secret is in its fragment, which never reaches a server or its logs;
// it is sent back once, and the server answers with this device's cookie. The fragment is cleared at once.

const secret = location.hash.slice(1);
history.replaceState(null, '', location.pathname);
const said = document.getElementById('said');
const label = document.getElementById('label');
const ua = navigator.userAgent;
label.value = /iPad/.test(ua) ? 'iPad' : /Android/.test(ua) ? 'Android tablet' : /Windows/.test(ua) ? 'Windows' : /Mac/.test(ua) ? 'Mac' : 'a tablet';

const say = (text, bad = false) => { said.textContent = text; said.className = bad ? 'bad' : ''; };
if (!secret) say('Open the link the computer shows (./stevinctl door pair, or its gear › Services › Devices).', true);

document.getElementById('pair').addEventListener('click', async () => {
  if (!secret) return;
  say('pairing…');
  try {
    const r = await fetch('api/door/claim', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ secret, label: label.value }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { say(d.error || `the computer answered HTTP ${r.status}`, true); return; }
    say('Paired. Opening your boards…');
    location.replace('/');
  } catch (err) { say('The computer did not answer.', true); }
});
