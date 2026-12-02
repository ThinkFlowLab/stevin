// The page's models on the toolbar: three buttons, each its model's vendor logo with its price; a tap lists
// the model in full and the shortlist, a tap on one there is a `setting` event of the page; the Prover's list offers
// "same as Agents"; the shortlist and the effort in the gear. Nothing here saves the shortlist: the test's server writes
// the checkout's own config/models.local.toml.
import { waitFor, run, eq, pause } from './drive.js';

export default async function (stevin) {
  const $ = (s) => document.querySelector(s);
  const visible = (e) => !!e && !e.hidden && e.getBoundingClientRect().height > 0;
  const rows = () => [...document.querySelectorAll('#model-pick-list li')];
  let quick = [];
  await run([
    ['the_page_connects_and_the_shortlist_comes', async () => {
      await waitFor(() => stevin.link.state === 'open', 'the link');
      await waitFor(() => (stevin.modelChoice.choice.quick || []).length >= 2, 'a shortlist of two or more', 15000);
      quick = stevin.modelChoice.shortlist();
    }],
    ['each_button_shows_its_models_icon_and_names_it', () => {
      for (const [id, role] of [['#pick-agents', 'Agents'], ['#pick-prover', 'Prover'], ['#pick-critic', 'Critic']]) {
        const b = $(id);
        if (!b.querySelector('.model-icon')) throw new Error(`${id} has no icon`);
        if (!b.title.startsWith(`${role}: `) || !b.title.includes(b.dataset.model)) throw new Error(`${id} says ${b.title}`);
      }
    }],
    ['a_tap_lists_the_model_and_the_shortlist', async () => {
      $('#pick-agents').click();
      await waitFor(() => visible($('#model-pick')), 'the list');
      if (!/^Agents/.test($('#model-pick-role').textContent)) throw new Error($('#model-pick-role').textContent);
      if (!$('#model-pick-now').textContent.includes($('#pick-agents').dataset.model)) throw new Error('the model now is not named in full');
      const ids = rows().map((r) => r.dataset.id);
      for (const q of quick) if (!ids.includes(q)) throw new Error(`${q} is not listed`);
      eq(rows().filter((r) => r.classList.contains('chosen')).length, $('#pick-agents').dataset.model ? 1 : 0, 'the model now chosen, if any');
    }],
    ['another_button_switches_the_list_and_a_second_tap_closes_it', async () => {
      $('#pick-prover').click();
      await pause(30);
      if (!visible($('#model-pick')) || !/^Prover/.test($('#model-pick-role').textContent)) throw new Error('the Prover’s list did not open');
      if (!/^same as Agents/.test(rows()[0].querySelector('.id').textContent) || rows()[0].dataset.id !== '') throw new Error('no "same as Agents" first');
      $('#pick-prover').click();
      await pause(30);
      if (!$('#model-pick').hidden) throw new Error('a second tap left it open');
    }],
    ['a_tap_on_a_model_sets_the_agents_model_of_the_page', async () => {
      const now = $('#pick-agents').dataset.model;
      const other = quick.find((q) => q !== now);
      $('#pick-agents').click();
      await waitFor(() => visible($('#model-pick')), 'the list');
      rows().find((r) => r.dataset.id === other).click();
      if (!$('#model-pick').hidden) throw new Error('the list stayed open');
      await waitFor(() => stevin.pageSettings.model === other, 'the setting in the page’s state', 6000);
      eq($('#pick-agents').dataset.model, other, 'the button shows it');
    }],
    ['the_prover_same_as_agents_follows_the_agents', async () => {
      const other = quick.find((q) => q !== $('#pick-agents').dataset.model);
      $('#pick-prover').click();
      await waitFor(() => visible($('#model-pick')), 'the list');
      rows().find((r) => r.dataset.id === other).click();
      await waitFor(() => stevin.pageSettings.prover_model === other, 'the prover’s setting', 6000);
      $('#pick-prover').click();
      await waitFor(() => visible($('#model-pick')), 'the list');
      rows()[0].click();
      await waitFor(() => stevin.pageSettings.prover_model === '', 'back to the Agents’ model', 6000);
      eq($('#pick-prover').dataset.model, $('#pick-agents').dataset.model, 'the Prover runs on the Agents’ model');
      if (!/same as Agents/.test($('#pick-prover').title)) throw new Error($('#pick-prover').title);
    }],
    ['new_page_names_this_page_and_the_new_page_starts_with_its_models', async () => {
      // the tap is caught before it leaves (it would take this probe's page away); what it would send, sent here, makes
      // a page whose settings are this page's (R-94)
      const q = new URLSearchParams(location.search);
      const board = q.get('board') || 'sum-free', page = q.get('page') || '1';
      const real = window.fetch;
      let sent = null;
      window.fetch = (url, opts) => {
        if (String(url).endsWith(`api/boards/${board}/pages`) && opts?.method === 'POST') { sent = opts; return Promise.reject(new Error('caught by the probe')); }
        return real(url, opts);
      };
      try {
        $('#page-new').click();
        await waitFor(() => sent, 'the New page request');
      } finally { window.fetch = real; }
      eq(JSON.parse(sent.body).origin?.page, page, 'the page it was made from');
      const d = await (await real(`api/boards/${board}/pages`, sent)).json();
      const theirs = (await (await real(`api/pages/${board}/${d.page}`)).json()).settings;
      // the same choices; an unset Prover ("same as Agents") is the default already and is not copied
      const norm = (s) => JSON.stringify(Object.entries(s).filter(([k, v]) => !(k === 'prover_model' && v === '')).sort());
      eq(norm(theirs), norm(stevin.pageSettings), 'the new page’s settings');
    }],
    ['escape_closes_the_list', async () => {
      $('#pick-critic').click();
      await waitFor(() => visible($('#model-pick')), 'the list');
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await pause(30);
      if (!$('#model-pick').hidden) throw new Error('Escape left it open');
    }],
    ['the_gear_shows_the_shortlist_and_the_effort', async () => {
      $('#settings-open').click();
      document.querySelector('#settings .tabs [data-tab="models"]').click();
      eq(document.querySelectorAll('#shortlist li[data-id]').length, quick.length, 'the shortlist');
      if (!visible($('#effort'))) throw new Error('no effort slider');
      if (!/logarithmic/.test($('#effort-row').closest('section').textContent)) throw new Error('no note on the effort’s scale');
      eq(document.getElementById('model-rest'), null, 'no select left');
      // "Allow cheap models (< $1 / M out tokens) to edit": shown as the installation has it, never tapped here
      if (!visible($('#cheap-edits'))) throw new Error('no checkbox for cheap models\' edits');
      if (!/Allow cheap models \(< \$1 \/ M out tokens\) to edit/.test($('#cheap-edits').closest('label').textContent)) throw new Error('its words');
      eq($('#cheap-edits').checked, stevin.modelChoice.choice.cheapEdits === true, 'as the installation has it');
      $('#settings-open').click();
    }],
  ]);
}
