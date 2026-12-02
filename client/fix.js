/* Fix on a tutor page (doc/spec/5-agents/tutor.md, R-265): while the teaching material has a problem (a row with the
 * warning sign, a derived result outdated, a name with two definitions) and no Fix runs, one bar with Fix; while one
 * runs, the bar says so. On a tutor page it takes the place of the pending page's bar. The server folds it
 * (server/fix.py); this module only shows it and sends the tap. */

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

export const FIX_WORDS = 'Potential problem with teaching material detected. Advice: choose more capable models and click Fix';
export const SAME_MODELS = "The models haven't changed since the problem was found. Fix anyway?";

/** What the bar shows for a page's Fix: null (hidden), {say, button} or {say} while one runs. */
export function fixView(fix) {
  if (!fix) return null;
  if (fix.active) return { say: `Fixing the teaching material · round ${Math.max(1, fix.rounds)} of ${fix.maxRounds} · the Chair is at work` };
  const p = fix.problems || {};
  if (!(p.rows || []).length && !(p.clashes || []).length) return null;
  return { say: FIX_WORDS, button: 'Fix' };
}

export class FixBar {
  constructor(bar, { start, confirm = (q) => window.confirm(q) }) {
    this.bar = bar;
    this.start = start;
    this.confirm = confirm;
    this.asked = false;              // the same models: asked once
  }

  /** Shows the bar; true when it is shown, so that the pending page's bar stands aside. */
  show(fix) {
    const v = fixView(fix);
    this.bar.hidden = !v;
    if (!v) return false;
    this.bar.replaceChildren();
    const say = el('span', 'say');
    say.append(el('span', 'suspect', '⚠ '));
    if (v.button) {
      const [before, advice] = v.say.split('Advice: ');
      say.append(before);
      say.append(el('b', null, `Advice: ${advice}`));
    } else {
      say.append(v.say);
    }
    this.bar.append(say);
    if (v.button) {
      const b = el('button', 'primary', v.button);
      b.title = 'the Chair brings the teaching material into a consistent form; what it changes is accepted in advance';
      b.addEventListener('click', async () => {
        if (!fix.modelsChanged && !this.asked) {
          this.asked = true;
          if (!this.confirm(SAME_MODELS)) return;
        }
        b.disabled = true;
        try { await this.start(); } catch (err) { b.disabled = false; console.warn('fix refused', err.message); }
      });
      this.bar.append(b);
    }
    return true;
  }
}
