// The notice of a later release (R-268): the daily check found 2027.01-rc1 for an installation at 2026.12-rc1. It names
// the release, links its notes, shows the command that updates, and OK dismisses it on the server, for every device.
import { waitFor, run } from './drive.js';

export default async function (stevin) {
  const m = await import('../update.js');
  let note = null;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['the_notice_names_the_release_and_the_command', async () => {
      await m.announceRelease();
      await waitFor(() => document.getElementById('release-note'), 'the notice');
      note = document.getElementById('release-note');
      const text = note.textContent;
      if (!text.startsWith('Stevin 2027.01-rc1 is out')) throw new Error(`notice: ${text}`);
      if (!text.includes('This installation is at 2026.12-rc1.')) throw new Error(`own: ${text}`);
      if (!text.includes('type in a terminal')) throw new Error(`where: ${text}`);
      const a = note.querySelector('a');
      if (!a || a.href !== 'https://github.com/o/s/releases/tag/2027.01-rc1' || a.target !== '_blank') throw new Error(`link: ${a && a.href}`);
      const code = note.querySelector('code').textContent;
      if (!/^cd \S+ && \.\/stevinctl update$/.test(code)) throw new Error(`command: ${code}`);
    }],
    ['it_blocks_nothing_and_sits_in_the_corner', () => {
      const r = note.getBoundingClientRect();
      if (r.right > innerWidth || r.bottom > innerHeight || r.left < innerWidth / 3) throw new Error(`at ${JSON.stringify(r)}`);
      const under = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
      if (under && note.contains(under)) throw new Error('it covers the page');
    }],
    ['ok_dismisses_it_on_the_server', async () => {
      [...note.querySelectorAll('button')].find((b) => b.textContent === 'OK').click();
      await waitFor(() => !document.getElementById('release-note'), 'the notice gone');
      let d = {};
      for (let i = 0; i < 40 && !d.seen; i++) d = await (await fetch('api/release')).json();      // the POST lands
      if (!d.seen) throw new Error(`not seen on the server: ${JSON.stringify(d)}`);
      if (m.showRelease(d) !== null) throw new Error('shown again');
    }],
  ]);
}
