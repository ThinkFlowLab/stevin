// A consent asked for on a paired device, followed by pages already open (R-231): the computer's page shows the request
// as a notice with Confirm and Refuse while the gear is closed, Confirm turns it on, and the gear's panel follows a change
// made elsewhere at the next poll, as the device's page does. The device's request is the server's stand-in (/test/ask).
import { waitFor, run } from './drive.js';

export default async function (stevin) {
  const box = (c) => [...document.querySelectorAll('#consent-rows input[type=checkbox]')].find((b) => b.dataset.component === c);
  const onServer = async () => Object.fromEntries((await (await fetch('/api/consent')).json()).rows.map((r) => [r.component, r.consented]));
  const put = (body) => fetch('/api/consent', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const notice = () => document.getElementById('consent-ask');
  await run([
    ['the_page_connects', async () => {
      await waitFor(() => stevin.link.state === 'open', 'the link');
      await put({ updates: false });
      await stevin.consent.load();
      await waitFor(() => box('updates') && !box('updates').checked, 'updates unticked at the start');
      stevin.pollStatus();
    }],
    ['a_request_is_a_notice_with_the_gear_closed', async () => {
      if (!document.getElementById('settings').hidden) throw new Error('the gear is open');
      await fetch('/test/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ components: ['updates'] }) });
      stevin.pollStatus();
      await waitFor(() => notice(), 'the notice');
      if (!/asks to turn on: updates/.test(notice().textContent)) throw new Error(`notice: ${notice().textContent}`);
      const words = [...notice().querySelectorAll('button')].map((b) => b.textContent);
      if (words.join() !== 'Refuse,Confirm') throw new Error(`buttons: ${words}`);
    }],
    ['the_panel_shows_it_waiting_without_a_reload', () =>
      waitFor(() => document.querySelector('#consent-rows .consent-pending'), 'the waiting row in the panel')],
    ['confirm_turns_it_on_and_the_panel_ticks_it', async () => {
      [...notice().querySelectorAll('button')].find((b) => b.textContent === 'Confirm').click();
      await waitFor(async () => (await onServer()).updates === true, 'the server to hold the consent');
      await waitFor(() => box('updates').checked && !document.querySelector('#consent-rows .consent-pending'), 'ticked, nothing waiting');
      stevin.pollStatus();
      await waitFor(() => !notice(), 'the notice gone');
    }],
    ['a_change_made_elsewhere_reaches_the_panel_at_the_next_poll', async () => {
      await put({ updates: false });               // as the device's page sees the computer's confirmation, the other way round
      stevin.pollStatus();
      await waitFor(() => !box('updates').checked, 'unticked without a reload');
    }],
  ]);
}
