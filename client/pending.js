/* A change of signed meaning, pending (doc/spec/3-statements/page-history-and-review.md, R-160): from the first clash
 * with a signed definition until Accept, a reset to an earlier commit, or every clashing row forgotten. The page stays
 * editable; the rows that reach a clashing name hold their Prove, Formalise and Re-formalize; the whole page shows it,
 * as it shows the money hold or the recording microphone: a frame round the screen and this bar, with Revise. The
 * server folds it (server/review.py); this module only shows it. */

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

export function pendingWords(p) {
  const names = [...new Set((p.clashes || []).map(c => c.name))];
  const what = names.map(n => `\`${n}\``).join(', ');
  return `pending: ${what} ${names.length === 1 ? 'has' : 'have'} two definitions`;
}

export class PendingBar {
  constructor(bar, { revise }) {
    this.bar = bar;
    this.revise = revise;
    this.frame = document.getElementById('pending-frame');
    if (!this.frame) {
      this.frame = el('div');
      this.frame.id = 'pending-frame';
      this.frame.hidden = true;
      document.body.append(this.frame);
    }
  }

  show(pending) {
    const on = !!(pending && (pending.clashes || []).length);
    this.bar.hidden = !on;
    this.frame.hidden = !on;
    document.body.classList.toggle('pending', on);
    if (!on) return;
    this.bar.replaceChildren();
    const held = (pending.reach || []).length;
    this.bar.append(el('span', 'say', `${pendingWords(pending)}${held ? ` · ${held} row${held === 1 ? '' : 's'} on hold until it is revised` : ''}`
      + (pending.review ? ' · a review is open' : '')));
    const b = el('button', 'primary', pending.review ? 'Back to the review' : 'Revise');
    b.title = 'open the review: the rows as committed beside the rows as the change makes them, and the Chair';
    b.addEventListener('click', () => this.revise());
    this.bar.append(b);
  }
}
