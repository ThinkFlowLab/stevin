// "Outside this computer" on the real page (invariant 6, doc/spec/7-platform/consent.md): the gear's panel shows a
// check-mark per component, a tap changes the installation's consent on the server, and speech that may not leave and has
// nowhere of the author's to go greys the talk button with the reason; ticked again, it comes back. The MCP section
// (R-263) lists the boards there are, with All boards and New boards, and a tap changes what a program may reach; above
// them, whether stevin-mcp runs, its address, and the token's Copy where this browser is the computer's own.
import { waitFor, run, eq } from './drive.js';

export default async function (stevin) {
  const rows = () => [...document.querySelectorAll('#consent-rows input[type=checkbox]')];
  const box = (c) => rows().find((b) => b.dataset.component === c);
  const talk = document.getElementById('talk');
  const consentOnServer = async () => Object.fromEntries((await (await fetch('/api/consent')).json()).rows.map((r) => [r.component, r.consented]));
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['the_panel_has_ten_check_marks', async () => {
      document.getElementById('settings-open').click();
      await waitFor(() => rows().length === 10, 'ten check-marks');
      eq(rows().map((b) => b.dataset.component), ['models', 'speech', 'mathlib_search', 'literature', 'web_research', 'experiments', 'kernel', 'updates', 'telemetry', 'mcp'], 'their order');
      if (!/sends your recordings/.test(box('speech').parentElement.textContent)) throw new Error('no plain words on the speech row');
      const warned = box('web_research').parentElement.querySelector('.consent-warning');
      if (!warned || !/can send your whole question .* cannot be taken back/.test(warned.textContent)) throw new Error('no warning beside web research');
    }],
    ['unticking_speech_withdraws_it_on_the_server_and_greys_talk', async () => {
      if (!box('speech').checked) throw new Error('speech not consented at the start');
      box('speech').click();
      await waitFor(async () => (await consentOnServer()).speech === false, 'the server to hold the withdrawal');
      await waitFor(() => talk.disabled, 'talk greyed');
      if (!/^No locally hosted speech recognition .* → Speech\.$/.test(talk.title)) throw new Error(`talk says: ${talk.title}`);
      if (!/off now: nothing runs on a machine you control/.test(box('speech').parentElement.textContent)) throw new Error('the row does not say it is off');
    }],
    ['ticking_it_again_gives_talk_back', async () => {
      box('speech').click();
      await waitFor(async () => (await consentOnServer()).speech === true, 'the server to hold the consent');
      await waitFor(() => !talk.disabled, 'talk back');
      eq((await consentOnServer()).models, true, 'nothing else changed');
    }],
    ['the_mcp_section_lists_this_board_under_all_boards', async () => {
      const mcp = () => [...document.querySelectorAll('#mcp-boards input[type=checkbox]')];
      const one = (k, b) => mcp().find((x) => x.dataset.mcp === k && (!b || x.dataset.board === b));
      // a board is a directory of page logs: one page of this board is written for certain
      await fetch('/api/boards/t/pages', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      await stevin.consent.load();
      await waitFor(() => one('board', 't'), 'this board in the MCP section');
      // the test's consent opens every board: this one shows ticked and cannot be unticked on its own
      if (!one('all').checked || !one('new').checked || !one('board', 't').checked || !one('board', 't').disabled) throw new Error('All boards not shown');
    }],
    ['the_mcp_section_shows_the_server_its_address_and_where_the_token_is_copied', async () => {
      // the test's server answers /info on a port of its own; the token's Copy is offered only to the computer's own browser
      const server = await (await fetch('/api/mcp')).json();
      const line = () => document.querySelector('#mcp-boards .mcp-server');
      await waitFor(() => line() && line().dataset.running === '1', 'the server shown running');
      if (!line().textContent.includes(server.url)) throw new Error(`no address in: ${line().textContent}`);
      const buttons = [...line().querySelectorAll('button')].map((b) => b.textContent);
      eq(buttons, server.here ? ['Copy address', 'Copy token'] : ['Copy address'], 'the Copy buttons');
      if (!server.here && !/copied on the computer itself/.test(line().textContent)) throw new Error('a device is not told where the token is');
    }],
    ['unticking_all_boards_and_ticking_this_one_is_held_by_the_server', async () => {
      const mcp = () => [...document.querySelectorAll('#mcp-boards input[type=checkbox]')];
      const one = (k, b) => mcp().find((x) => x.dataset.mcp === k && (!b || x.dataset.board === b));
      const onServer = async () => (await (await fetch('/api/consent')).json()).mcp;
      one('all').click();
      await waitFor(async () => (await onServer()).allBoards === false, 'All boards off on the server');
      await waitFor(() => one('board', 't') && !one('board', 't').disabled && !one('board', 't').checked, 'this board on its own, unticked');
      one('board', 't').click();
      await waitFor(async () => (await onServer()).boards.some((b) => b.board === 't' && b.ticked), 'this board ticked on the server');
      one('all').click();
      await waitFor(async () => (await onServer()).allBoards === true, 'All boards on again');
    }],
  ]);
}
