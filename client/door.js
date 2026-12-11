// The gear's Devices (server/door.py): whether the door is on, the devices paired with this computer and when each was
// last seen, a button that takes one off, and on the computer itself a link to pair another. A paired device's own page
// may take devices off too, never pair one.

import { el } from './margin.js';

export async function showDevices(box) {
  if (!box) return;
  let d;
  try { d = await (await fetch('api/door')).json(); } catch (err) { box.replaceChildren(el('p', 'small', 'the door did not answer')); return; }
  box.replaceChildren();
  if (!d.on) {
    box.append(el('p', 'small', 'The door is off: only this computer reaches the workspace. ./stevinctl door on lets a tablet on the same network pair.'));
    return;
  }
  box.append(el('p', 'small', `The door is on: https on ${[...(d.names || []), ...(d.addresses || [])].join(', ') || '?'}, port ${d.port}.`));
  const list = el('ul', 'devices');
  for (const x of d.devices || []) {
    const li = el('li');
    const seen = x.seen ? new Date(x.seen * 1000).toLocaleString() : 'never';
    li.append(el('span', null, `${x.label}${x.this ? ' (this device)' : ''} · last seen ${seen} `));
    const b = el('button', null, 'Take off');
    b.type = 'button';
    b.addEventListener('click', async () => {
      await fetch(`api/door/devices/${encodeURIComponent(x.id)}`, { method: 'DELETE' });
      showDevices(box);
    });
    li.append(b);
    list.append(li);
  }
  if (!(d.devices || []).length) list.append(el('li', 'small', 'no device paired yet'));
  box.append(list);
  const pair = el('button', null, 'Pair a device');
  pair.type = 'button';
  const out = el('p', 'small');
  pair.addEventListener('click', async () => {
    const r = await fetch('api/door/pairing', { method: 'POST' });
    if (!r.ok) { out.textContent = r.status === 403 ? 'A device is paired from the computer itself (./stevinctl door pair shows a QR code).' : ((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`); return; }
    const p = await r.json();
    out.textContent = `Open on the tablet within ${Math.round(p.seconds / 60)} minutes, once: ${p.url}. Once paired, the tablet opens Stevin at ${p.home}.`;
  });
  box.append(pair, out);
}
