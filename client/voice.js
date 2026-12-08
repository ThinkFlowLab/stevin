// Voice (doc/spec/2-page/voice.md): talk to the Chair. A tap on the talk button (the toolbar's, the
// panel's) starts a recording and the next tap sends it (on the tablet a held button hid under the thumb);
// a press held longer than LATCH_S still sends on release, and the pen's barrel button is held. Sent, the recording
// becomes 16 kHz mono WAV here in the browser (Whisper reads it without ffmpeg, OpenRouter accepts it) and goes to the server, which keeps it beside the
// page's log, and transcribes it (server/speech.py). The transcript comes back, and the panel sends it as one `say`. The browser's own speech API is not used: it sends audio to its vendor.
// The microphone needs a secure context: `localhost` on the computer, HTTPS on the tablet.

const RATE = 16000;
const MIN_S = 0.35;                    // shorter than this was a slip, not speech
const LATCH_S = 0.6;                   // a press shorter than this latches the recording on; a longer one was a hold

/** Float samples to a 16-bit PCM WAV. */
export function wavOf(samples, rate = RATE) {
  const buf = new ArrayBuffer(44 + samples.length * 2), v = new DataView(buf);
  const text = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  text(0, 'RIFF'); v.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVE');
  text(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  text(36, 'data'); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) { const s = Math.max(-1, Math.min(1, samples[i])); v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true); }
  return new Blob([buf], { type: 'audio/wav' });
}

/** The loudest 50 ms window's RMS: under SILENT, nobody spoke (Whisper fills silence with "Thank you."). */
export function loudness(pcm, rate = RATE) {
  const w = Math.max(1, Math.round(rate * 0.05));
  let best = 0;
  for (let i = 0; i + w <= pcm.length; i += w) {
    let s = 0;
    for (let j = i; j < i + w; j++) s += pcm[j] * pcm[j];
    best = Math.max(best, Math.sqrt(s / w));
  }
  return best;
}
const SILENT = 0.01;

/** A recording, whatever the browser recorded it as, resampled to 16 kHz mono. */
async function toWav(blob) {
  const raw = await blob.arrayBuffer();
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const audio = await ctx.decodeAudioData(raw);
  ctx.close();
  const off = new OfflineAudioContext(1, Math.max(1, Math.ceil(audio.duration * RATE)), RATE);
  const src = off.createBufferSource();
  src.buffer = audio; src.connect(off.destination); src.start();
  const out = await off.startRendering();
  const pcm = out.getChannelData(0);
  return { wav: wavOf(pcm), seconds: audio.duration, loud: loudness(pcm) };
}

export class Voice {
  /** `url` takes the WAV; `onState(state, detail)` says listening / transcribing / idle / error; `onResult(r)` gets
   *  { transcript, audioId, seconds }. */
  constructor({ url, onState, onResult }) {
    Object.assign(this, { url, onState: onState || (() => {}), onResult });
    this.silent = SILENT;                // under this loudness nothing is sent (a test's fake microphone lowers it)
    this.rec = null;
    this.stream = null;
    this.t0 = 0;
  }

  /** Recording, or the microphone being opened for one. */
  get recording() { return !!(this.rec || this.held); }

  get available() { return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder); }

  async start() {
    if (this.rec || this.held) return;
    this.held = true;                    // a recording is wanted; a stop before the microphone is ready is remembered
    this.cancelled = false;
    if (!this.available) { this.onState('error', 'the microphone needs a secure page: open it on localhost, or over HTTPS on the tablet'); return; }
    try {
      this.stream = this.stream || await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    } catch (err) {
      this.held = false;
      // "Permission denied by system": the browser was allowed, the operating system was not (the computer's own setting)
      const why = /by system/i.test(err.message)
        ? 'Windows blocks the microphone for the browser: Settings › Privacy & security › Microphone, turn on “Microphone access” and “Let desktop apps access your microphone”, then reload'
        : err.name === 'NotAllowedError' ? 'the page was not allowed the microphone: allow it in the address bar’s site settings, then reload'
        : err.name === 'NotFoundError' ? 'no microphone found: check Settings › System › Sound › Input'
        : `no microphone: ${err.message}`;
      this.onState('error', why);
      return;
    }
    if (!this.held) { this.onState('idle'); return; }     // released while the microphone was being opened: nothing to record
    const chunks = [];
    const rec = new MediaRecorder(this.stream);
    rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onstop = () => this.finish(new Blob(chunks, { type: rec.mimeType }), (performance.now() - this.t0) / 1000);
    this.rec = rec;
    this.t0 = performance.now();
    rec.start();
    this.onState('listening');
  }

  stop() {
    this.held = false;
    if (!this.rec) return;
    const rec = this.rec;
    this.rec = null;
    if (rec.state !== 'inactive') rec.stop();
  }

  /** Stop without sending: nothing goes to the server. */
  cancel() {
    this.cancelled = true;
    if (!this.rec) { this.held = false; this.onState('idle'); return; }
    this.stop();
  }

  /** The talk button's tap: start, or send what is being recorded. */
  toggle() { if (this.recording) this.stop(); else this.start(); }

  async finish(blob, held) {
    if (this.cancelled || held < MIN_S || !blob.size) { this.onState('idle'); return; }
    this.onState('transcribing');
    try {
      const { wav, seconds, loud } = await toWav(blob);
      if (loud < this.silent) { this.onState('error', 'nothing was heard: is the microphone on?'); return; }
      const r = await fetch(this.url, { method: 'POST', headers: { 'Content-Type': 'audio/wav' }, body: wav });
      const body = await r.json();
      if (r.status === 422) { this.onState('error', 'nothing was heard'); return; }
      if (!r.ok) { this.onState('error', body.error || `${r.status}`); return; }
      this.onState('idle');
      this.onResult({ ...body, recordedSeconds: Math.round(seconds * 10) / 10 });
    } catch (err) { this.onState('error', err.message); }
  }

  /** Tap to talk on a button, tap again to send; a long press is still a hold that sends on release. Pen, mouse or finger
   *  (the button is not on the paper, so a finger is no palm there). */
  bind(button) {
    if (!button) return;
    button.disabled = false;
    let down = null;                     // the press that started a recording: when, to tell a tap from a hold
    button.addEventListener('pointerdown', (e) => {
      e.preventDefault(); e.stopPropagation();
      try { button.setPointerCapture(e.pointerId); } catch (_) { /* fine */ }
      if (this.recording) { down = null; this.stop(); return; }
      down = performance.now();
      this.start();
    });
    button.addEventListener('pointerup', (e) => {
      e.stopPropagation();
      if (down !== null && (performance.now() - down) / 1000 >= LATCH_S) this.stop();
      down = null;
    });
    button.addEventListener('pointercancel', (e) => { e.stopPropagation(); down = null; });
    button.addEventListener('contextmenu', (e) => e.preventDefault());
  }
}
