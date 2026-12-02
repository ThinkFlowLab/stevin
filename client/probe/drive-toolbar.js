// The toolbar on one row and the gear in tabs: four groups (the page's file operations, drawing, the agents,
// the settings), narrow enough for the tablet's 1280 px; the page button says the number and its list each page in full;
// one colour button with the five behind it; the writing hand and the keys on buttons of their own; the gear's five tabs,
// each with the status rows that belong to it.
import { waitFor, run, eq, pause } from './drive.js';

export default async function (stevin) {
  const P = new URLSearchParams(location.search).get('page');
  const $ = (s) => document.querySelector(s);
  const visible = (e) => !!e && !e.hidden && e.getBoundingClientRect().height > 0;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['the_toolbar_is_one_row_that_fits_1280_px', () => {
      const bar = $('#toolbar');
      const kids = [...bar.children].filter(k => !k.classList.contains('spacer'));
      const tops = new Set(kids.map(k => Math.round(k.getBoundingClientRect().top)));
      eq(tops.size, 1, 'every group on one line');
      if (bar.getBoundingClientRect().height > 46) throw new Error(`the bar is ${bar.getBoundingClientRect().height} px high`);
      const gap = parseFloat(getComputedStyle(bar).columnGap) || 0;
      const need = kids.reduce((w, k) => w + k.getBoundingClientRect().width, 0) + gap * kids.length + 20;
      if (need > 1280) throw new Error(`the groups need ${Math.round(need)} px, more than the tablet's 1280`);
    }],
    ['the_groups_are_in_order', () => {
      const ids = [...$('#toolbar').querySelectorAll('button[id], a[id]')].map(b => b.id);
      const at = (id) => { const i = ids.indexOf(id); if (i < 0) throw new Error(`no ${id}`); return i; };
      const order = ['boards-link', 'page-menu', 'page-history', 'page-new', 'page-delete', 'page-export', 'fit', 'colour', 'pen-settings', 'undo', 'redo',
        'papers-open', 'page-report', 'page-tutor', 'talk', 'chair-open', 'chair-ask', 'pick-agents', 'pick-prover', 'pick-critic', 'hand-toggle', 'keymap-open', 'settings-open'];
      for (let i = 1; i < order.length; i++) if (at(order[i - 1]) > at(order[i])) throw new Error(`${order[i - 1]} after ${order[i]}`);
      if (at('fit') > ids.indexOf('colour') || $('#tool-group').compareDocumentPosition($('#colour')) !== Node.DOCUMENT_POSITION_FOLLOWING) throw new Error('the tools before the colour');
      eq(document.getElementById('page-prev'), null, 'no previous-page button');
      eq(document.getElementById('page-next'), null, 'no next-page button');
      const s = $('#settings-open').getBoundingClientRect(), bar = $('#toolbar').getBoundingClientRect();
      if (bar.right - s.right > 20) throw new Error('the gear is not at the right edge');
    }],
    ['the_page_button_says_the_number_and_its_list_each_page', async () => {
      eq($('#page-number').textContent, P, 'the number');
      $('#page-menu').click();
      await waitFor(() => visible($('#page-list')) && $('#page-list button.active'), 'the list');
      eq($('#page-list button.active').textContent, `page ${P}`, 'this page in full');
      $('#page-menu').click();
      await waitFor(() => $('#page-list').hidden, 'a second tap closes it');
    }],
    ['one_colour_button_with_five_behind_it', async () => {
      $('#colour').click();
      await waitFor(() => visible($('#colour-pick')), 'the colours');
      eq($('#colour-pick').querySelectorAll('button').length, 5, 'five colours');
      $('#colour-pick button[data-colour="blue"]').click();
      await waitFor(() => $('#colour-pick').hidden, 'the list closes');
      eq(localStorage.getItem('stevin.penColour'), 'blue', 'the pen is blue');
      if (!/blue/.test($('#colour').title)) throw new Error(`the button says ${$('#colour').title}`);
      $('#colour').click(); $('#colour-pick button[data-colour="graphite"]').click();
    }],
    ['the_hand_button_moves_the_margin', async () => {
      const side = () => ($('#margin').getBoundingClientRect().left < innerWidth / 2 ? 'left' : 'right');
      const before = stevin.layout.hand, was = side();
      $('#hand-toggle').click();
      await pause(50);
      if (stevin.layout.hand === before) throw new Error('the hand did not change');
      if (side() === was) throw new Error('the margin did not move');
      if (!$('#hand-toggle').title.includes(stevin.layout.hand)) throw new Error(`the title says ${$('#hand-toggle').title}`);
      $('#hand-toggle').click();
      await pause(50);
      eq(stevin.layout.hand, before, 'back');
    }],
    ['the_keys_button_shows_and_hides_the_keys', async () => {
      $('#keymap-open').click();
      if ($('#keymap').hidden) throw new Error('the keys did not show');
      $('#keymap-open').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
      $('#keymap-open').click();
      if (!$('#keymap').hidden) throw new Error('a second tap left them up');
    }],
    ['the_gear_has_five_tabs_each_with_its_status', async () => {
      localStorage.removeItem('stevin.settingsTab');
      $('#settings-open').click();
      eq([...document.querySelectorAll('#settings .tabs button')].map(b => b.textContent), ['Services', 'Models', 'Lessons', 'Money', 'Storage'], 'the tabs');
      const shown = () => [...document.querySelectorAll('#settings section[data-tab]')].filter(s => !s.hidden).map(s => s.dataset.tab);
      eq(shown(), ['services'], 'services first');
      eq(document.getElementById('status-detail'), null, 'no status in full');
      await waitFor(() => /kernel/.test($('#detail-services').textContent), 'the kernel under Services');
      if (!visible(document.getElementById('consent-rows').closest('section'))) throw new Error('consent not under Services');
      for (const [tab, dl, word] of [['models', '#detail-models', 'models'], ['money', '#detail-money', 'spend'], ['storage', '#detail-storage', 'storage']]) {
        document.querySelector(`#settings .tabs [data-tab="${tab}"]`).click();
        eq(shown(), [tab], `${tab} alone`);
        await waitFor(() => $(dl).textContent.includes(word), `${word} under ${tab}`);
        if (tab === 'money' && !visible($('#daily-usd')) && !visible($('#markers-row'))) throw new Error('the limit is not under Money');
      }
      eq(localStorage.getItem('stevin.settingsTab'), 'storage', 'the tab is kept');
      document.querySelector('#settings .tabs [data-tab="lessons"]').click();
      if (!visible($('#lessons-feed'))) throw new Error('lessons not under Lessons');
      $('#settings-open').click();
    }],
  ]);
}
