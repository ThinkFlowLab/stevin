// "Providers" on the real page (doc/spec/2-page/toolbar-strip-and-gear.md): the gear's Models tab shows, for a model
// the test's server has a scan and a learned exclusion of, who is in use and who is left out with the reason; a tap on
// "Probe again" has a provider checked, and passed, the row goes and it is in use.
import { waitFor, run, eq } from './drive.js';

export default async function (stevin) {
  const box = () => document.getElementById('providers');
  const rows = (kind) => [...box().querySelectorAll(`.providers-out[data-kind="${kind}"]`)];
  const onServer = async (kind) => (await (await fetch('/api/providers')).json()).models[0].kinds[kind].excluded.map((x) => x.provider);
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['the_models_tab_lists_the_model_with_its_counts', async () => {
      document.getElementById('settings-open').click();
      document.querySelector('#settings .tabs [data-tab="models"]').click();
      await waitFor(() => box().querySelector('details.providers-model'), 'the model');
      const sum = box().querySelector('summary').textContent;
      if (!/^open-27b · 2 left out for text, 1 for an image · scanned 2020-01-01/.test(sum)) throw new Error(`the summary says: ${sum}`);
      if (!/measured over a month ago/.test(sum)) throw new Error('an old scan does not say so');
    }],
    ['each_provider_left_out_says_why_and_who_excluded_it', async () => {
      box().querySelector('summary').click();
      eq(rows('text').map((r) => r.dataset.provider), ['learnedco', 'scanbad'], 'left out for text');
      eq(rows('image').map((r) => r.dataset.provider), ['muteco'], 'left out for an image');
      const scan = rows('text')[1].textContent, learned = rows('text')[0].textContent;
      if (!/^scanbad\u{1F3C3} 5 of 9 \(\u{1F4CA} 2020-01-01\)/u.test(scan)) throw new Error(`the scan's row says: ${scan}`);
      if (!/an empty reply: 2 times .* \(here .*, until /.test(learned)) throw new Error(`the learned row says: ${learned}`);
      if (!/in use, the most trusted first: fineco \(trust 0\.\d\d, 9 of 9\)/.test(box().querySelector('.providers-used').textContent)) throw new Error('the providers in use are not named with their trust');
      if (rows('text')[0].querySelector('button')) throw new Error('a passing failure has a button: it comes back by itself');
      const probed = rows('image')[0].textContent;
      if (!/\u{1F910} 3 of 3 \(\u{1F4CA} 2020-01-01\)\u{1F910} 2 of 2 \(\u23F1\uFE0F \d{4}-\d\d-\d\d \d\d:\d\d\)/u.test(probed)) throw new Error(`a failed probe is not said: ${probed}`);
      if (/\u23F1/.test(scan)) throw new Error('a provider never probed says it was');
      if (rows('image')[0].querySelector('.providers-why').title !== 'silent 3 of 3: measured by a scan') throw new Error('a sign has no words');
      if (!/no answer .* a probe$/.test(box().querySelector('.providers-legend').textContent)) throw new Error('the signs are not explained');
    }],
    ['the_check_mark_for_probes_is_on_and_says_what_it_does', async () => {
      if (!document.getElementById('provider-probes').checked) throw new Error('probes are not on by default');
      const note = document.getElementById('provider-probes-note').textContent;
      if (!/One provider is asked one probe in any hour in which you work/.test(note) || !/cut at 32000 tokens/.test(note)) throw new Error(`the note says: ${note}`);
    }],
    ['probe_again_has_the_provider_checked_and_passed_it_is_used_again', async () => {
      const button = rows('text')[1].querySelector('button');
      eq(button.textContent, 'Probe again', 'the button');
      button.click();
      await waitFor(async () => !(await onServer('text')).includes('scanbad'), 'the server to use it again');
      await waitFor(() => rows('text').length === 1, 'the row to go');
      eq(await onServer('image'), ['muteco'], 'the other kind is not touched');
      if (!box().querySelector('details.providers-model').open) throw new Error('the model closed when its list was read again');
      const used = box().querySelector('.providers-used').textContent;
      if (!/scanbad \(put back \d{4}-\d\d-\d\d; the scan had: runaway 5 of 9\)/.test(used)) throw new Error(`a provider that passed is not said to be in use: ${used}`);
    }],
  ]);
}
