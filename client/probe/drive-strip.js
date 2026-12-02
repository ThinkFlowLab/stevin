// The status strip made shorter (doc/spec/2-page/toolbar-strip-and-gear.md): one dot for the services, named only when
// one is not up; the agents' work beside it; the money alone. Here the test server has no kernel, so the kernel is
// named.
import { waitFor, run, eq } from './drive.js';
import { bytes, servicesView } from '../status.js';

export default async function (stevin) {
  const text = () => document.getElementById('services').textContent;
  const dot = () => document.getElementById('services-dot').className;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['all_up_is_one_green_dot_and_no_words', () => {
      const v = servicesView({ link: { state: 'ok', text: '' }, kernel: { state: 'ok', text: 'Lean 4.33' }, models: { state: 'ok', text: 'models: 2 on cloud' },
        sandbox: { state: 'ok', text: 'sandbox: python 3.12' }, agents: { state: 'ok', text: '' } }, { text: '', title: '' });
      eq([v.state, v.text], ['ok', 'all services OK'], 'all up');
    }],
    ['one_down_colours_the_dot_and_is_named_alone', () => {
      const v = servicesView({ link: { state: 'ok', text: '' }, kernel: { state: 'down', text: 'kernel unreachable' }, models: { state: 'ok', text: 'models: 2 on cloud' },
        sandbox: { state: 'warn', text: 'sandbox not answering' } }, { text: '', title: '' });
      eq([v.state, v.text], ['down', 'kernel unreachable · sandbox not answering'], 'faults');
    }],
    ['the_agents_work_stays_beside_the_dot', () => {
      const v = servicesView({ link: { state: 'ok', text: '' } }, { text: 'Genius: thinking · 12 s', title: '' });
      eq([v.state, v.text], ['ok', 'all services OK · Genius: thinking · 12 s'], 'work');
    }],
    ['on_the_page_only_what_is_not_up_is_named', async () => {
      await stevin.pollStatus();
      const q = new URLSearchParams(location.search);
      const d = await (await fetch(`/api/status?board=${q.get('board')}&page=${q.get('page')}`)).json();
      const kernelUp = d.kernel && d.kernel.available && !d.kernel.off;
      if (kernelUp && /Lean |Mathlib/.test(text())) throw new Error(`the kernel is up and named: ${text()}`);
      if (!kernelUp && !/kernel/.test(text())) throw new Error(`the kernel is not up and not named: ${text()}`);
      if (/models: \d|sandbox: python/.test(text())) throw new Error(`a service that is up is named: ${text()}`);
      if (!kernelUp && !/down|warn/.test(dot())) throw new Error(`dot ${dot()}`);
    }],
    ['the_money_alone', async () => {
      const t = document.getElementById('cloud').textContent;
      if (/call|lookup/.test(t)) throw new Error(t);
    }],
    ['the_storage_in_absolute_units', async () => {
      await waitFor(() => /^[\d.]+ (kB|MB|GB|TB) of 10 GB/.test(document.getElementById('storage').textContent), 'the storage in units');
      eq([bytes(512 * 2 ** 10), bytes(61 * 2 ** 20), bytes(0.25 * 2 ** 30), bytes(1.4 * 2 ** 30), bytes(10 * 2 ** 30), bytes(0)],
        ['512 kB', '61 MB', '256 MB', '1.4 GB', '10 GB', '0 kB'], 'units that follow the size');
    }],
    ['five_segments_became_three', () => eq(document.querySelectorAll('#status .dot').length, 3, 'dots in the strip: services, money, storage')],
  ]);
}
