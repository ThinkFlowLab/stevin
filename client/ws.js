// WebSocket link to the workspace server (R-18). Events are queued until acked, so a
// stroke drawn while the socket is down is sent once it is back.

export class Link {
  constructor(url, { onState, onServerEvent, onHello } = {}) {
    this.url = url;
    this.onState = onState || (() => {});
    this.onServerEvent = onServerEvent || (() => {});
    this.onHello = onHello || (() => {});
    this.pending = new Map();   // id -> { ev, resolve, reject }
    this.order = [];            // ids in send order
    this.state = 'closed';
    this.seq = 0;
    this.backoff = 500;
    this.ws = null;
    this.closedByUser = false;
  }

  connect() {
    this.closedByUser = false;
    this._setState('connecting');
    const ws = new WebSocket(this.url);
    this.ws = ws;
    ws.onopen = () => { this.backoff = 500; this._setState('open'); this._flush(); };
    ws.onmessage = (m) => this._receive(JSON.parse(m.data));
    ws.onclose = () => {
      if (this.ws !== ws) return;               // an older socket, closed after a newer one was opened
      this._setState(this.suspended ? 'suspended' : 'closed');
      if (this.closedByUser || this.suspended) return;
      clearTimeout(this.retry);
      this.retry = setTimeout(() => this.connect(), this.backoff);
      this.backoff = Math.min(this.backoff * 2, 8000);
    };
    ws.onerror = () => { /* onclose follows */ };
  }

  close() { this.closedByUser = true; if (this.ws) this.ws.close(); }

  /** A tab out of view lets go of its socket: otherwise a tablet with many pages open in tabs has every hidden
   *  tab reconnect after a restart, and the browser, which lets one handshake per host run at a time, keeps the visible
   *  page "connecting" for about 70 s behind them. `wake` reconnects; the caller reads the page's state again. */
  suspend() {
    if (this.closedByUser || this.suspended) return;
    this.suspended = true;
    clearTimeout(this.retry);
    if (this.ws && this.ws.readyState !== WebSocket.CLOSED) this.ws.close();
  }

  /** The page is back in view: a tablet's browser suspends a hidden page, timers included, so a socket that
   *  closed meanwhile was never reopened and the page stood still until a reload. Reopened at once; the caller fetches the
   *  page state either way, since a socket the suspension broke may still read as open. */
  wake() {
    if (this.closedByUser) return;
    this.suspended = false;
    const ws = this.ws;
    if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
      clearTimeout(this.retry);
      this.backoff = 500;
      this.connect();
    }
  }

  /** Queue an event; resolves with the ack, rejects on a server error. */
  send(ev) {
    return new Promise((resolve, reject) => {
      this.pending.set(ev.id, { ev, resolve, reject });
      this.order.push(ev.id);
      if (this.state === 'open') this._write(ev);
    });
  }

  get unacked() { return this.pending.size; }

  _write(ev) { try { this.ws.send(JSON.stringify(ev)); } catch (e) { console.warn('send failed', e); } }

  _flush() { for (const id of this.order) { const p = this.pending.get(id); if (p) this._write(p.ev); } }

  _receive(msg) {
    if (msg.type === 'hello') { this.onHello(msg); return; }
    if (msg.type === 'ack' || msg.type === 'error') {
      const p = this.pending.get(msg.id);
      if (p) {
        this.pending.delete(msg.id);
        this.order = this.order.filter(id => id !== msg.id);
        if (msg.type === 'ack') { this.seq = Math.max(this.seq, msg.seq); p.resolve(msg); }
        else p.reject(new Error(msg.reason));
      } else if (msg.type === 'error') console.warn('server error', msg);
      return;
    }
    this.onServerEvent(msg);
  }

  _setState(s) { this.state = s; this.onState(s); }
}
