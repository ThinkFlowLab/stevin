// Voice on the real page (doc/spec/2-page/voice.md), with Chrome's fake microphone (a beep) and a
// fake speech endpoint on the test server: hold the toolbar's talk button, release, and a `say` of source voice carries
// the transcript as its text and the recording's id (no condensing). A tap latches the
// recording on, with the red frame and bar, and a second tap or the bar's Send sends it; Cancel or Escape sends nothing.
import { waitFor, pause, serverState, run, eq } from './drive.js';

export default async function (stevin) {
  const panel = document.getElementById('chair'), talk = document.getElementById('talk');
  const bar = document.getElementById('rec-bar'), frame = document.getElementById('rec-frame');
  const thread = async () => (await serverState()).thread || [];
  const press = (t) => talk.dispatchEvent(new PointerEvent(t, { bubbles: true, cancelable: true, pointerId: 1, pointerType: 'mouse', button: 0, buttons: t === 'pointerdown' ? 1 : 0 }));
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['voice_is_available_here', () => { if (!stevin.voice.available) throw new Error('no microphone API'); if (talk.disabled) throw new Error('talk disabled'); }],
    ['a_recording_without_speech_is_not_sent', async () => {
      // Chrome's fake microphone beeps now and then, so whether a short hold catches a beep varies: the gate is set out of
      // reach here, so that this checks what happens to a quiet recording, every time
      stevin.voice.silent = 1e9;
      const before = (await thread()).length;
      press('pointerdown');
      await waitFor(() => talk.classList.contains('live'), 'listening');       // the microphone open, as a real hold would wait
      await pause(1500); press('pointerup');
      await waitFor(() => /nothing was heard/.test(panel.querySelector('.chair-status').textContent), 'nothing was heard');
      eq((await thread()).length, before, 'nothing sent');
      stevin.voice.silent = 0;                 // from here on the fake microphone counts as speech
    }],
    ['holding_talk_listens_and_opens_the_panel', async () => {
      press('pointerdown');
      await waitFor(() => talk.classList.contains('live'), 'listening');
      if (panel.hidden) throw new Error('the panel did not open');
      if (!/listening/.test(panel.querySelector('.chair-status').textContent)) throw new Error('no listening shown');
      await pause(1500);
      press('pointerup');
    }],
    ['release_sends_the_transcript_marked_as_spoken', async () => {
      let say = null;
      for (let i = 0; i < 60 && !say; i++) { await pause(100); say = (await thread()).find(e => e.source === 'voice') || null; }
      if (!say) throw new Error('no say');
      eq([say.text, say.transcript, say.condensed], ['for all n in N, is n squared plus n even?', 'for all n in N, is n squared plus n even?', undefined], 'the say');
      if (!/^au-\d+-[0-9a-f]+$/.test(say.audio || '')) throw new Error(`no recording id: ${say.audio}`);
      await waitFor(() => panel.querySelector('.turn.say .heard'), 'marked as spoken');
      eq(panel.querySelector('.turn.say .body').textContent, 'for all n in N, is n squared plus n even?', 'the transcript shown');
    }],
    ['a_tap_records_until_the_next_tap_even_before_the_microphone_opens', async () => {
      // the first use opens the microphone slowly (a permission prompt, a cold device): the tap is remembered
      stevin.voice.stream = null;                                   // as on a page's first use
      const says = async () => (await thread()).filter(e => e.type === 'say').length, before = await says();
      press('pointerdown'); press('pointerup');
      await waitFor(() => talk.classList.contains('live'), 'listening after a tap');
      if (bar.hidden || frame.hidden) throw new Error('no recording bar or frame');
      await pause(1500);
      if (!talk.classList.contains('live')) throw new Error('stopped without a second tap');
      press('pointerdown'); press('pointerup');
      await waitFor(() => !talk.classList.contains('live'), 'the second tap stops');
      if (!bar.hidden || !frame.hidden) throw new Error('the bar stayed');
      for (let i = 0; i < 60 && (await says()) === before; i++) await pause(100);
      eq(await says(), before + 1, 'one say sent');
    }],
    ['cancel_on_the_bar_sends_nothing', async () => {
      await pause(1000);                                        // the Chair's reply to the last say, if any, is in
      const before = (await thread()).filter(e => e.type === 'say').length;
      press('pointerdown'); press('pointerup');
      await waitFor(() => !bar.hidden, 'the bar');
      await pause(1200);
      bar.querySelector('.cancel').click();
      await waitFor(() => bar.hidden && !talk.classList.contains('live'), 'cancelled');
      await pause(1000);
      eq((await thread()).filter(e => e.type === 'say').length, before, 'nothing sent');
    }],
    ['escape_cancels_a_recording', async () => {
      press('pointerdown'); press('pointerup');
      await waitFor(() => !bar.hidden, 'the bar');
      document.activeElement && document.activeElement.blur();
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
      await waitFor(() => bar.hidden && !stevin.voice.recording, 'cancelled by Escape');
    }],
  ]);
}
