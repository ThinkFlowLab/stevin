// The toolbar's Tutor button on the real page (client/tutor.js, R-144): a tap opens its popover, the subject is
// typed and Open makes a tutor page of the same board, linked both ways; the page list says so, and a tutor page has no
// Tutor button of its own. The page is not left: the button's goTo is caught here.
import { waitFor, run } from './drive.js';

export default async function (stevin) {
  const button = document.getElementById('page-tutor');
  const pop = document.getElementById('tutor-menu');
  const went = [];
  stevin.tutorButton.opts.goTo = (page) => went.push(page);
  const board = new URLSearchParams(location.search).get('board');
  const here = new URLSearchParams(location.search).get('page');
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['a_research_page_has_the_button', () => { if (button.hidden) throw new Error('hidden'); }],
    ['a_tap_opens_the_popover_with_the_subject_field', async () => {
      button.click();
      await waitFor(() => !pop.hidden, 'the popover');
      if (document.activeElement !== pop.querySelector('input')) throw new Error('the field is not focused');
    }],
    ['an_empty_subject_opens_nothing', async () => {
      pop.querySelector('.menu-item').click();
      await new Promise(r => setTimeout(r, 300));
      if (went.length) throw new Error(`went to ${went}`);
    }],
    ['open_makes_a_tutor_page_linked_both_ways', async () => {
      pop.querySelector('input').value = 'étale cohomology';
      pop.querySelector('.menu-item').click();
      await waitFor(() => went.length === 1, 'the new page');
      const two = await (await fetch(`/api/pages/${board}/${went[0]}`)).json();
      if (two.page.kind !== 'tutor' || two.page.subject !== 'étale cohomology' || two.page.origin.page !== here) throw new Error(JSON.stringify(two.page));
      const one = await (await fetch(`/api/pages/${board}/${here}`)).json();
      if (!one.page.tutorPages.some(t => t.page === went[0])) throw new Error(JSON.stringify(one.page));
    }],
    ['a_tutor_page_hides_the_button', async () => {
      stevin.tutorButton.update({ kind: 'tutor' });
      if (!button.hidden) throw new Error('still shown on a tutor page');
      stevin.tutorButton.update({ kind: 'research' });
    }],
  ]);
}
