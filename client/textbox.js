// The text tool's box (doc/spec/2-page/typed-text-and-keys.md). A tap with the text tool opens a box
// there; what is typed shows in it, in the browser's font, until it is committed: Enter on an empty line, Escape, a tap
// elsewhere, or another tool. The commit typesets the source (client/typeset.js) and the object replaces the box. The
// box is only a preview: the page holds the typeset object.

export const TEXT_SIZES = { small: 16, normal: 22, large: 30 };   // page px, a capital's height; normal is an author's handwriting
export const ASCENT = 1.25;            // the first line's base line below the box's top, in capitals' heights: where the
const LINE = 1.75;                     // typeset object's first base line is put (client/app.js commitText)
const CAP = 0.7;                       // a sans-serif capital's height, in em

export class TextBox {
  /** `toScreen(x, y)` and `zoom()` give the view; `commit({x, y, size, colour, source})` sends the event and resolves
   *  once its ink is drawn; `onOpen(textarea)` lets the input method attach (client/leaninput.js). */
  constructor(paper, { toScreen, zoom, commit, onOpen }) {
    this.paper = paper;
    this.toScreen = toScreen;
    this.zoom = zoom;
    this.send = commit;
    this.onOpen = onOpen || (() => {});
    this.ta = null;
    this.at = null;
  }

  get open() { return !!this.ta; }

  /** A box with its top left corner at the page point (x, y); a box already open is committed first. `edit`: the
   *  text a double tap reopened, { value, replaces }, its commit replacing the old ink (an emptied box deletes it). */
  openAt(x, y, size, colour, hex, edit = null) {
    this.commit();
    const ta = document.createElement('textarea');
    ta.className = 'textbox';
    ta.rows = 1;
    ta.wrap = 'off';
    ta.spellcheck = false;
    ta.setAttribute('autocapitalize', 'off');
    ta.setAttribute('autocomplete', 'off');
    ta.setAttribute('autocorrect', 'off');
    ta.setAttribute('aria-label', 'typed text: Enter on an empty line or Escape puts it on the page');
    ta.style.color = hex;
    // a press in the box is the box's, not the sheet's, whose pointerdown would start a stroke; but a press in an empty new
    // box goes on to the sheet, where it is a tap elsewhere, or the second tap of a double tap on the ink beneath
    for (const t of ['pointerdown', 'pointerup', 'pointermove', 'wheel']) ta.addEventListener(t, (e) => {
      if (!(ta.value === '' && this.at && this.at.replaces == null && t !== 'wheel')) e.stopPropagation();
    });
    ta.addEventListener('keydown', (e) => this.key(e));
    ta.addEventListener('input', () => this.fit());
    // focus that leaves for another element commits; a window that loses focus (another program) does not
    ta.addEventListener('blur', () => setTimeout(() => { if (this.ta === ta && document.hasFocus() && document.activeElement !== ta) this.commit(); }, 0));
    this.ta = ta;
    this.at = { x, y, size, colour, ...(edit ? { replaces: edit.replaces, ...(edit.wrap ? { wrap: edit.wrap } : {}) } : {}) };
    this.original = edit ? edit.value : null;
    if (edit) ta.value = edit.value;
    this.paper.append(ta);
    this.place();
    ta.focus({ preventScroll: true });    // the box stands where the tap was: the sheet never scrolls to show it
    if (edit) ta.setSelectionRange(ta.value.length, ta.value.length);
    this.ime = this.onOpen(ta) || null;      // the input method, flushed at the commit
    return ta;
  }

  /** Where the box stands at the current view: its first line's base line where the ink's will be. */
  place() {
    if (!this.ta) return;
    const z = this.zoom(), { x, y, size } = this.at;
    const [sx, sy] = this.toScreen(x, y);
    const fs = size * z / CAP, lh = LINE * size * z;
    const baseInLine = (lh - fs) / 2 + 0.86 * fs;      // a line box's base line: half the leading, then the font's ascent
    Object.assign(this.ta.style, { left: `${sx - 3}px`, top: `${sy + ASCENT * size * z - baseInLine}px`, fontSize: `${fs}px`, lineHeight: `${lh}px` });
    this.fit();
  }

  fit() {
    const ta = this.ta;
    if (!ta) return;
    ta.style.width = '0px'; ta.style.height = '0px';
    ta.style.width = `${Math.max(ta.scrollWidth + 4, parseFloat(ta.style.fontSize) * 2)}px`;
    ta.style.height = `${ta.scrollHeight}px`;
  }

  key(e) {
    if (e.isComposing) return;
    const ta = this.ta;
    if (e.key === 'Escape') { e.preventDefault(); this.commit(); return; }
    if (e.key === 'Enter' && !e.shiftKey && ta.selectionStart === ta.selectionEnd) {
      const v = ta.value, i = ta.selectionStart;
      const from = v.lastIndexOf('\n', i - 1) + 1, to = v.indexOf('\n', i);
      if (!v.slice(from, to < 0 ? v.length : to).trim()) { e.preventDefault(); this.commit(); }   // Enter on an empty line
    }
  }

  /** Put what was typed on the page; an empty box leaves nothing. The box stays, faded, until the ink is drawn. */
  commit() {
    const ta = this.ta;
    if (!ta) return Promise.resolve();
    if (this.ime) this.ime.flush();          // an abbreviation still open becomes its character
    this.ta = null;
    this.ime = null;
    const source = ta.value.replace(/\s+$/, '');
    const edited = this.at.replaces != null;
    if (edited && source === this.original) { ta.remove(); return Promise.resolve(); }      // reopened and left as it was
    if (!source.trim() && !edited) { ta.remove(); return Promise.resolve(); }
    if (!source.trim()) { ta.remove(); return Promise.resolve(this.send({ ...this.at, source: '' })); }   // emptied: the old ink goes
    ta.readOnly = true;
    ta.classList.add('pending');
    if (document.activeElement === ta) ta.blur();
    return Promise.resolve(this.send({ ...this.at, source })).catch(() => {}).finally(() => ta.remove());
  }
}
