// The welcome page of a hosted installation (the test server has a front, tests/test_page_browser.py): the notice on everyone's data is there and plain to see; with many
// boards the list scrolls inside the page while the notice, the new board's field and the About link stay in view; a new
// board is made and opened, a name that is not one is refused; a board is archived out of the list and restored.
import { waitFor, run, eq } from './drive.js';

export default async function ({ nav, loaded, load }) {
  const went = [];
  nav.go = (url) => went.push(url);
  const $ = (id) => document.getElementById(id);
  const inView = (e) => { const r = e.getBoundingClientRect(); return r.top >= 0 && r.bottom <= window.innerHeight + 1 && r.height > 0; };
  await loaded;
  for (let i = 0; i < 30; i++) await fetch(`/api/boards/many-${i}/pages`, { method: 'POST' });
  await load();
  await run([
    ['the_notice_is_first_and_says_all_data', () => {
      const n = $('notice');
      if (!/All data/i.test(n.textContent) || !/will/.test(n.textContent) || !n.textContent.includes('the test operator')) throw new Error(n.textContent);
      if (n.getBoundingClientRect().top > window.innerHeight / 3) throw new Error(`the notice starts at ${n.getBoundingClientRect().top}px`);
      if (parseFloat(getComputedStyle(n).borderTopWidth) < 2) throw new Error('the notice has no frame');
    }],
    ['with_many_boards_the_about_link_and_the_field_stay_in_view', () => {
      eq(document.querySelectorAll('#boards li').length >= 30, true, 'thirty boards and more listed');
      const main = document.querySelector('main');
      if (main.scrollHeight <= main.clientHeight) throw new Error('the list does not scroll on its own');
      for (const e of [$('notice'), $('new-board'), document.querySelector('footer')]) if (!inView(e)) throw new Error(`${e.id || e.tagName} is out of view`);
      if (document.scrollingElement.scrollHeight > window.innerHeight + 1) throw new Error('the page itself scrolls');
    }],
    ['the_about_link', () => {
      const a = $('about');
      eq(a.getAttribute('href'), 'about', 'relative, so it stays under the installation\'s own path');
      if (!inView(a)) throw new Error('the About link is out of view');
    }],
    ['a_bad_name_is_refused', async () => {
      $('board-name').value = 'a/b';            // the field's own pattern refuses it before the page's check
      eq($('new-board').checkValidity(), false, 'the form is invalid');
      $('new-board').requestSubmit();
      await new Promise((r) => setTimeout(r, 200));
      eq(went.length, 0, 'nothing opened');
    }],
    ['a_new_board_is_made_listed_and_opened', async () => {
      $('board-name').value = 'welcome-new';
      $('new-board').requestSubmit();
      await waitFor(() => went.length === 1, 'the new board opened');
      eq(went[0], './?board=welcome-new&page=1', 'where it went');
      await load();
      eq(document.querySelector('#boards li').dataset.board, 'welcome-new', 'the newest first');
    }],
    ['archived_out_of_the_list_and_restored', async () => {
      const row = () => document.querySelector('#boards li[data-board="welcome-new"]');
      row().querySelector('button').click();
      await waitFor(() => !row() && !$('archived').hidden, 'the board archived');
      const kept = document.querySelector('#archived-list li');
      if (!kept || !kept.textContent.includes('welcome-new')) throw new Error('not among the archived');
      kept.querySelector('button').click();
      await waitFor(() => row(), 'the board restored');
    }],
  ]);
}
