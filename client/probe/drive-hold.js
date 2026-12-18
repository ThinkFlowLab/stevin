// The hold on the real page (doc/spec/6-runtime/money-and-storage.md): the server's `hold` message shows the bar under
// the toolbar with what was spent and the two answers; continue goes to /api/hold and the bar goes; the gear's Spending
// section changes the limit on the server.
import { waitFor, run, eq, barKeepsThePage } from './drive.js';

export default async function (stevin) {
  const bar = document.getElementById('hold-bar');
  const held = { held: { reason: 'share' }, daily_usd: 30, spent_today: 4, since_checkpoint: 3.1, hold: true, hold_percent: 10 };
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['the_view_bar_keeps_the_page_too', async () => {                        // every bar under the toolbar
      const v = document.getElementById('view-bar');
      v.textContent = 'a commit, read-only'; v.hidden = false;
      try { barKeepsThePage(v); } finally { v.hidden = true; v.textContent = ''; }
    }],
    ['a_hold_shows_the_bar_with_both_answers', async () => {
      stevin.showHold(held);
      if (bar.hidden) throw new Error('the bar is hidden');
      if (!/spent \$3\.10 since you last acted, 10% of today's \$30\.00/.test(bar.textContent)) throw new Error(`the bar says: ${bar.textContent}`);
      eq([...bar.querySelectorAll('button')].map((b) => b.textContent), ['continue', 'cancel all'], 'the answers');
      barKeepsThePage(bar);
    }],
    ['continue_answers_the_server_and_the_bar_goes', async () => {
      bar.querySelector('button.continue').click();
      await waitFor(() => bar.hidden, 'the bar to go');
      eq((await (await fetch('/api/spending')).json()).hold.held, null, 'released on the server');
    }],
    ['at_the_daily_limit_it_offers_to_raise', async () => {
      stevin.showHold({ ...held, held: { reason: 'daily' } });
      if (!/raise today's limit to \$45\.00 and continue/.test(bar.textContent)) throw new Error(`the bar says: ${bar.textContent}`);
      stevin.showHold({ ...held, held: null });
      if (!bar.hidden) throw new Error('the bar stays');
    }],
    ['a_storage_hold_is_said_once_with_what_was_written', async () => {        // doc/spec/6-runtime/money-and-storage.md
      const storage = { held: { reason: 'share', since_checkpoint: 2 ** 30 }, budget_gb: 10, hold_percent: 10 };
      stevin.showHold({ ...held, held: { reason: 'storage' } }, storage);         // the proxy holds for the storage: said once
      const t = bar.textContent;
      if (bar.hidden || !/wrote 1 GB since you last acted, 10% of the 10 GB storage budget/.test(t) || /spent/.test(t)) throw new Error(`the bar says: ${t}`);
      if (!/running programs included/.test(t) || !/^continue$/.test(bar.querySelector('button.continue').textContent)) throw new Error(t);
      stevin.showHold({ ...held, held: { reason: 'storage' } }, { ...storage, held: { reason: 'budget' } });
      if (!/raise the storage budget to 15 GB and continue/.test(bar.textContent)) throw new Error(`the bar says: ${bar.textContent}`);
      stevin.showHold({ ...held, held: null }, { ...storage, held: null });
      if (!bar.hidden) throw new Error('the bar stays');
    }],
    ['the_weekly_key_budget_offers_to_take_from_the_week', async () => {    // doc/spec/6-runtime/money-and-storage.md
      const weekly = { limit: 100, week_spent: 10, key_left: 90, wallet: 500, part: 'Monday morning', part_start: 1793577600,
        part_end: 1793620800, day_start: 1793577600, day_end: 1793682000, day_usd: 20, part_usd: 10, taken_usd: 0, spent_day: 10,
        spent_part: 10, left: 0 };
      stevin.showHold({ ...held, mode: 'weekly', weekly, held: { reason: 'part' } });
      if (!/the \$10\.00 of Monday morning is spent/.test(bar.textContent)) throw new Error(`the bar says: ${bar.textContent}`);
      eq([...bar.querySelectorAll('button')].map((b) => b.textContent), ['take $5.00 from the rest of the week and continue', 'cancel all'], 'the answers');
      stevin.showHold({ ...held, mode: 'weekly', weekly: { ...weekly, key_left: 0 }, held: { reason: 'week' } });
      if (!/the key's \$100\.00 for this week is spent/.test(bar.textContent)) throw new Error(`the bar says: ${bar.textContent}`);
      eq([...bar.querySelectorAll('button')].map((b) => b.textContent), ['cancel all'], 'no continue when the week is spent');
      stevin.showHold({ ...held, held: null });
      stevin.spendingPanel.show({ settings: { daily_usd: 30, hold: true, hold_percent: 20, day_marker_utc: 5, split_marker_utc: 12 },
        hold: { ...held, held: null, mode: 'weekly', weekly } });
      if (!document.getElementById('daily-row').hidden || document.getElementById('markers-row').hidden) throw new Error('the weekly rows');
      eq(document.getElementById('split-marker').value, '12', 'the split marker');
      if (!/\$100\.00 a week, \$10\.00 spent/.test(document.getElementById('week-now').textContent)) throw new Error(document.getElementById('week-now').textContent);
      eq(document.getElementById('hold-of').textContent, "today's allowance", 'the hold is of today');
      await stevin.spendingPanel.load();                                           // back to what the server says: the daily mode
      if (document.getElementById('daily-row').hidden) throw new Error('the daily row stays hidden');
    }],
    ['the_gear_sets_the_limit', async () => {
      document.getElementById('settings-open').click();
      const daily = document.getElementById('daily-usd');
      await waitFor(() => daily.value !== '', 'the limit shown');
      daily.value = '25';
      daily.dispatchEvent(new Event('change'));
      await waitFor(async () => (await (await fetch('/api/spending')).json()).settings.daily_usd === 25, 'the server to hold $25');
    }],
    ['a_rows_plan_beside_its_search_on_by_default_and_turned_off_here', async () => {
      const early = document.getElementById('plan-early');
      await waitFor(() => early.checked, 'the plan beside the search on by default (R-115)');
      early.checked = false;
      early.dispatchEvent(new Event('change'));
      await waitFor(async () => (await (await fetch('/api/spending')).json()).settings.plan_early === false, 'the server to plan after the search');
    }],
  ]);
}
