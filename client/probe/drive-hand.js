// The writing hand's switch (client/layout.js): the margin changes sides and the paper moves under the pointer without
// changing size. Ink must still appear where the pointer is, a wheel must still zoom about it, and both again after
// the switch back.
import { drag, line, waitFor, run } from './drive.js';

export default async function (stevin) {
  const paper = document.getElementById('paper'), sheet = document.getElementById('sheet');
  const left = () => paper.getBoundingClientRect().left;
  const strokes = () => [...stevin.layers.strokes.values()];
  const point = (p) => (Array.isArray(p) ? [p[0], p[1]] : [p.x, p.y]);

  /** Draw a line between two screen points of the paper; the new stroke must lie where they are on the page. */
  async function drawn(a, b) {
    const before = new Set(stevin.layers.strokes.keys());
    await drag(line(a, b));
    const made = strokes().filter((r) => !before.has(r.ev.id));
    if (made.length !== 1) throw new Error(`${made.length} new strokes`);
    const pts = made[0].ev.points.map(point), first = pts[0], last = pts[pts.length - 1];
    const wantA = stevin.layers.toPage(...a), wantB = stevin.layers.toPage(...b);
    for (const [got, want, which] of [[first, wantA, 'starts'], [last, wantB, 'ends']]) {
      if (Math.hypot(got[0] - want[0], got[1] - want[1]) > 2) throw new Error(`the stroke ${which} at ${got.map(Math.round)}, the pointer was at ${want.map(Math.round)}`);
    }
  }
  /** Tap the toolbar's switch and wait until the paper has moved. */
  async function switched(hand) {
    const was = left();
    document.getElementById('hand-toggle').click();
    if (stevin.layout.hand !== hand) throw new Error(`the hand is ${stevin.layout.hand}`);
    await waitFor(() => Math.abs(left() - was) > 50, 'the paper to move');
  }

  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['right_handed_ink_is_under_the_pointer', async () => {
      if (stevin.layout.hand !== 'right') throw new Error(`the page starts ${stevin.layout.hand}-handed`);
      await drawn([200, 200], [320, 230]);
    }],
    ['left_handed_the_margin_is_on_the_right', async () => {
      await switched('left');
      if (left() > 1) throw new Error(`the paper starts ${left()} px from the screen's left edge`);
    }],
    ['left_handed_a_wheel_zooms_about_the_pointer', async () => {
      const at = [300, 300], under = stevin.layers.toPage(...at), r = paper.getBoundingClientRect();
      sheet.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, ctrlKey: true, deltaY: -200, clientX: r.left + at[0], clientY: r.top + at[1] }));
      const now = stevin.layers.toPage(...at);
      if (Math.hypot(now[0] - under[0], now[1] - under[1]) > 2) throw new Error(`the point under the pointer moved from ${under.map(Math.round)} to ${now.map(Math.round)}`);
      if (!(stevin.layers.view.zoom > 1)) throw new Error(`the zoom is ${stevin.layers.view.zoom}`);
    }],
    ['left_handed_ink_is_under_the_pointer', () => drawn([200, 400], [320, 430])],
    ['right_handed_again_ink_is_under_the_pointer', async () => {
      await switched('right');
      await drawn([420, 200], [520, 260]);
    }],
  ]);
}
