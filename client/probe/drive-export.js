// The toolbar's Export button on the real page (client/download.js): the archive is fetched, not followed as
// a bare link, so its wait shows and a failure is said. On an empty page the strip says why; with ink, the zip is saved
// under the server's name and the strip says so; a second tap stops a build.
import { waitFor, run, drag } from './drive.js';

// Headless Chrome with --dump-dom does not finish while a download is pending, so the save is caught here.
const saved = [];
const click = HTMLAnchorElement.prototype.click;
HTMLAnchorElement.prototype.click = function () {
  if (this.href.startsWith('blob:')) { saved.push(this.download); return; }
  click.call(this);
};

export default async function (stevin) {
  const button = document.getElementById('page-export');
  const strip = () => document.getElementById('services').textContent;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['an_empty_page_says_why_on_the_strip', async () => {
      button.click();
      await waitFor(() => /archive failed: empty page/.test(strip()), `the refusal on the strip (${strip()})`);
      if (saved.length) throw new Error(`saved ${JSON.stringify(saved)}`);
    }],
    ['the_archive_is_saved_and_said', async () => {
      await drag([[200, 200], [260, 240], [320, 210]], { pointerType: 'pen' });
      await waitFor(() => stevin.layers.strokes.size > 0 && stevin.link.seq > 0, 'the stroke logged');
      button.click();
      if (!button.classList.contains('working')) throw new Error('the button does not show the wait');
      if (!/archive: building · \d+ s · tap again to stop/.test(strip())) throw new Error(`the strip does not count: ${strip()}`);
      await waitFor(() => /archive: saved t-33-\d+-\d-\d{8}-\d{6}\.zip · \d+ kB/.test(strip()), `the outcome on the strip (${strip()})`, 15000);
      if (button.classList.contains('working')) throw new Error('still working');
      if (saved.length !== 1 || !/^t-33-\d+-\d-\d{8}-\d{6}\.zip$/.test(saved[0])) throw new Error(`saved ${JSON.stringify(saved)}`);
    }],
    ['a_second_tap_stops_it', async () => {
      button.click();
      button.click();
      if (button.classList.contains('working') || !/archive: stopped/.test(strip())) throw new Error(`not stopped: ${strip()}`);
      if (saved.length !== 1) throw new Error(`saved after a stop: ${JSON.stringify(saved)}`);
    }],
  ]);
}
