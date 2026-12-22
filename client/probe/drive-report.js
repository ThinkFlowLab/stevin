// The toolbar's Report button on the real page (client/report.js). A tap opens its menu. The quick report
// shows its wait (the button pulses, the strip counts), a second tap stops it, and what came back is said on the strip;
// the test server has no sandbox, so the zip comes without a PDF and the strip says why. Writing the report asks the
// page's driver (none runs here): the strip says the Chair is starting it, and a tap on Report asks it to stop.
import { waitFor, run, drag } from './drive.js';

// Headless Chrome with --dump-dom does not finish while a download is pending, so the save is caught here; the zip's
// name is checked instead.
const saved = [];
const click = HTMLAnchorElement.prototype.click;
HTMLAnchorElement.prototype.click = function () {
  if (this.href.startsWith('blob:') || this.href.includes('/reports/')) { saved.push(this.download || this.href); return; }
  click.call(this);
};

export default async function (stevin) {
  const button = document.getElementById('page-report');
  const menu = document.getElementById('report-menu');
  const strip = () => document.getElementById('services').textContent;
  const choose = async (label) => {
    button.click();
    await waitFor(() => !menu.hidden, 'the menu');
    const item = [...menu.querySelectorAll('.menu-item')].find(b => b.querySelector('.label').textContent === label);
    if (!item) throw new Error(`no "${label}" in ${menu.textContent}`);
    item.click();
  };
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['a_tap_opens_the_menu_with_write_and_quick', async () => {
      button.click();
      await waitFor(() => !menu.hidden, 'the menu');
      const labels = [...menu.querySelectorAll('.label')].map(l => l.textContent);
      if (labels.join('|') !== 'Write the report|Quick report') throw new Error(labels.join('|'));
      button.click();                                              // a second tap closes it
      await waitFor(() => menu.hidden, 'the menu closed');
    }],
    ['an_empty_page_says_why_on_the_strip', async () => {
      await choose('Quick report');
      await waitFor(() => /report failed: empty page/.test(strip()), `the refusal on the strip (${strip()})`);
    }],
    ['the_quick_reports_wait_is_shown_and_the_outcome_said', async () => {
      await drag([[200, 200], [260, 240], [320, 210]], { pointerType: 'pen' });
      await waitFor(() => stevin.layers.strokes.size > 0 && stevin.link.seq > 0, 'the stroke logged');
      await choose('Quick report');
      if (!button.classList.contains('working')) throw new Error('the button does not show the wait');
      if (!/building the quick report · \d+ s/.test(strip())) throw new Error(`the strip does not count: ${strip()}`);
      await waitFor(() => /report: saved without a PDF \(no sandbox/.test(strip()), `the outcome on the strip (${strip()})`, 15000);
      if (button.classList.contains('working')) throw new Error('still working');
      if (saved.length !== 1 || !/^t-15-\d+-\d-report-\d{8}-\d{6}\.zip$/.test(saved[0])) throw new Error(`saved ${JSON.stringify(saved)}`);
    }],
    ['a_second_tap_stops_the_quick_report', async () => {
      await choose('Quick report');
      button.click();
      if (button.classList.contains('working') || !/report: stopped/.test(strip())) throw new Error(`not stopped: ${strip()}`);
    }],
    ['writing_it_is_the_chairs_job_on_the_strip_and_a_tap_stops_it', async () => {
      await choose('Write the report');
      await waitFor(() => /Chair: report · starting · \d+ s · tap Report to stop/.test(strip()), `the job on the strip (${strip()})`);
      if (!button.classList.contains('working')) throw new Error('the button does not pulse');
      const rid = stevin.reportButton.reports.at(-1).id;                // the model call's live count, as the driver sends it
      stevin.reportButton.ticker({ type: 'ticker', reportId: rid, thinking: 1200, answer: 34 });
      stevin.reportButton.changed();
      if (!/· 1,234 tokens ·/.test(strip())) throw new Error(`no live count: ${strip()}`);
      button.click();                                              // no menu now: the tap is a stop
      await waitFor(() => /stopping/.test(strip()), `the stop asked (${strip()})`);
      if (!menu.hidden) throw new Error('the menu opened instead of stopping');
    }],
  ]);
}
