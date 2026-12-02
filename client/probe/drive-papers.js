// The Papers panel on the real page (client/papers.js): a file dropped on the panel is stored by the server and
// listed with its ref; one past the size limit is refused before it is sent; forgetting takes it off the page and the
// forgotten list brings it back; a URL from a host not yet allowed asks once, the host is kept in the gear's list, and a
// fetch that fails shows the warning sign with Retry.
import { waitFor, run, eq } from './drive.js';

export default async function (stevin) {
  const button = document.getElementById('papers-open');
  const pop = document.getElementById('papers');
  const items = () => [...pop.querySelectorAll('li.paper')];
  const drop = (file) => {
    const dt = new DataTransfer();
    dt.items.add(file);
    pop.querySelector('.paper-drop').dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
  };
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['the_button_is_on_the_strip_without_a_count', () => {
      if (!button || button.dataset.count) throw new Error(`count ${button && button.dataset.count}`);
      if (!button.querySelector('svg')) throw new Error('no icon');
    }],
    ['the_panel_opens_with_its_notice_and_ways_in', async () => {
      button.click();
      await waitFor(() => !pop.hidden && pop.querySelector('.paper-drop'), 'the panel');
      if (!/page images go to/.test(pop.textContent)) throw new Error('no notice of where the images go');
      if (!pop.querySelector('input[type=file]').accept.includes('image/')) throw new Error('no camera on the tablet');
    }],
    ['a_dropped_file_is_stored_and_listed', async () => {
      drop(new File(['%PDF-1.4\n% a paper for the agents\n'], 'sums.pdf', { type: 'application/pdf' }));
      await waitFor(() => items().length === 1 && button.dataset.count === '1', 'r1 listed', 8000);
      const t = items()[0].textContent;
      if (!/r1/.test(t) || !/sums\.pdf/.test(t) || !/waiting to be read/.test(t)) throw new Error(t);
      if (!items()[0].querySelector('a[href$="/file"]')) throw new Error('no link to the file');
    }],
    ['a_file_past_the_limit_is_refused_before_it_is_sent', async () => {
      drop(new File([new Uint8Array(51 * 2 ** 20)], 'huge.pdf', { type: 'application/pdf' }));
      await waitFor(() => /at most 50 MB/.test(pop.textContent), 'the refusal');
      eq(items().length, 1, 'still one paper');
    }],
    ['forget_and_bring_back', async () => {
      [...items()[0].querySelectorAll('button')].find(b => b.textContent === 'forget').click();
      await waitFor(() => items().length === 0 && !button.dataset.count, 'forgotten', 6000);
      [...pop.querySelectorAll('details button')].find(b => b.textContent === 'bring back').click();
      await waitFor(() => items().length === 1 && button.dataset.count === '1', 'back', 6000);
    }],
    ['a_new_host_is_asked_once_and_a_failed_fetch_offers_retry', async () => {
      window.confirm = () => true;
      const form = pop.querySelector('form.row');
      form.querySelector('input').value = 'https://www.papers.example.org/notes.pdf';
      form.requestSubmit();
      await waitFor(() => items().length === 2, 'r2 listed', 8000);
      await waitFor(() => items()[1] && /not read/.test(items()[1].textContent), 'the fetch to fail', 8000);
      if (!/⚠/.test(items()[1].textContent) || ![...items()[1].querySelectorAll('button')].some(b => b.textContent === 'Retry')) throw new Error(items()[1].textContent);
      if (!button.classList.contains('warn')) throw new Error('the button does not warn');
      const panel = await (await fetch('/api/consent')).json();
      eq(panel.paperDomains, ['www.papers.example.org'], 'the host kept');
      document.getElementById('settings-open').click();
      await waitFor(() => /www\.papers\.example\.org/.test(document.getElementById('paper-domains').textContent), 'the gear lists it');
    }],
  ]);
}
