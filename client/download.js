// Saving what a route of the workspace builds (the R-20 archive, the quick report): fetched and saved as a file, not
// followed as a bare link, so the wait is shown and a failure is said on the strip with the server's reason
// (a bare link that meets a 500 says nothing on the page).

/** The name the server gave the file, from Content-Disposition. */
export function fileName(h, fallback) {
  const m = /filename="([^"]+)"/.exec(h.get('Content-Disposition') || '');
  return m ? m[1] : fallback;
}

/** GET `url`: {headers, blob} when it answered 200; otherwise throws with the server's `error` (server/app._failed). */
export async function fetchFile(url, { signal } = {}) {
  const r = await fetch(url, { signal });
  if (!r.ok) {
    let why = `${r.status}`;
    try { why = (await r.json()).error || why; } catch (_) { /* not JSON */ }
    throw new Error(why);
  }
  return { headers: r.headers, blob: await r.blob() };
}

/** Hands `blob` to the browser as a download named `name`. */
export function saveBlob(blob, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}

const secs = (t0) => Math.max(0, Math.round((Date.now() - t0) / 1000));
const size = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);
const SAID_MS = 10000;             // how long an outcome stays on the strip

/** The toolbar's Export button: the page's archive (R-20). A tap builds it (seconds: the ink is rendered), the button
 *  shows the wait and the strip counts (invariant 8), a second tap stops it (R-76), and what came back is said. */
export class ExportButton {
  /** `button` the toolbar's anchor (its href the archive's route, set by app.js); `changed()` when the strip should be
   *  read again. */
  constructor(button, { changed }) {
    Object.assign(this, { button, changed });
    this.job = null;                 // {t0, ctl} while the archive is built
    this.said = null;                // {text, warn, until} after
    this.idle = button.title;
    button.addEventListener('click', (e) => { e.preventDefault(); this.tap(); });
  }

  tap() { if (this.job) this.stop(); else this.run(); }

  async run() {
    const job = this.job = { t0: Date.now(), ctl: new AbortController() };
    this.said = null;
    this.show();
    try {
      const { headers, blob } = await fetchFile(this.button.href, { signal: job.ctl.signal });
      if (this.job !== job) return;
      const name = fileName(headers, 'archive.zip');
      saveBlob(blob, name);
      this.finish(job);
      this.say(`archive: saved ${name} · ${size(blob.size)} · ${((Date.now() - job.t0) / 1000).toFixed(1)} s`, false);
    } catch (err) {
      if (this.job !== job) return;                                  // stopped: stop() has said so
      this.finish(job);
      this.say(`archive failed: ${err.message || err}`, true);
    }
  }

  stop() {
    const job = this.job;
    job.ctl.abort();
    this.finish(job);
    this.say('archive: stopped', false);
  }

  finish(job) { if (this.job === job) { this.job = null; this.show(); } }

  show() {
    this.button.classList.toggle('working', !!this.job);
    this.button.title = this.job ? 'building the archive; tap again to stop' : this.idle;
    this.changed();
  }

  /** The strip's piece: {text, warn} or null. */
  view() {
    if (this.job) return { text: `archive: building · ${secs(this.job.t0)} s · tap again to stop`, warn: false };
    if (this.said && Date.now() < this.said.until) return this.said;
    return null;
  }

  say(text, warn) { this.said = { text, warn, until: Date.now() + SAID_MS }; this.changed(); setTimeout(() => this.changed(), SAID_MS + 50); }
}
