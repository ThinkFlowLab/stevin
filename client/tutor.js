// The tutor (doc/spec/5-agents/tutor.md, R-144): self-study on a page of its own. The toolbar's Tutor
// button asks for the subject in one line and opens a new page of the same board as a tutor page; the Chair may offer the
// same as a button under a reply, and the mathematician's tap opens it. The server writes the page's kind, the link back
// to this page, and "Teach me <subject>." as the first message to the Chair, which starts the tutor's first turn.
// A tutor page has no Tutor button of its own: there is no tutor on a tutor page.

/** POST a new tutor page; resolves to the page's name. `via` names the Chair's proposal when it was its offer. */
export async function openTutor(board, subject, origin, via = null) {
  const body = { kind: 'tutor', subject, ...(origin ? { origin } : {}), ...(via ? { via: { chairId: via.chairId, proposal: via.proposal } } : {}) };
  const r = await fetch(`api/boards/${encodeURIComponent(board)}/pages`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                                            body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
  return d.page;
}

export class TutorButton {
  /** `button` the toolbar's, `pop` its popover; opts: {board, page, goTo, toggle, say} (say: a line on the strip). */
  constructor(button, pop, opts) {
    this.button = button; this.pop = pop; this.opts = opts;
    pop.innerHTML = '';
    const label = document.createElement('label');
    label.className = 'row';
    label.textContent = 'Learn on a page of its own:';
    this.input = document.createElement('input');
    this.input.type = 'text'; this.input.maxLength = 300; this.input.placeholder = 'a subject, e.g. étale cohomology';
    this.input.setAttribute('aria-label', 'the subject to learn');
    const go = document.createElement('button');
    go.className = 'menu-item'; go.textContent = 'Open a tutor page';
    const note = document.createElement('p');
    note.className = 'small';
    note.textContent = 'The tutor asks what you know, writes a syllabus, teaches a section at a time and sets exercises; this page links to it.';
    pop.append(label, this.input, go, note);
    const submit = async () => {
      const subject = this.input.value.trim().replace(/\s+/g, ' ');
      if (!subject) { this.input.focus(); return; }
      go.disabled = true;
      try {
        const page = await openTutor(opts.board, subject, { page: opts.page });
        opts.goTo(page);
      } catch (err) {
        go.disabled = false;
        if (opts.say) opts.say(`tutor: ${err.message}`);
      }
    };
    go.addEventListener('click', submit);
    this.input.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter') submit(); });
    button.addEventListener('click', () => { opts.toggle(pop, button); if (!pop.hidden) this.input.focus(); });
  }

  /** The page's kind (state.page): a tutor page hides the button and shows its subject in the button's place. */
  update(page) {
    const tutor = (page || {}).kind === 'tutor';
    this.button.hidden = tutor;
    if (tutor) this.pop.hidden = true;
    return tutor;
  }
}
