# proxy/broker.py: what differs from the Jiuwen sandbox's broker (`sandbox/broker/broker.py` there)

Copied from the Jiuwen sandbox broker (stdlib only, the one process that reads the
OpenRouter key). The fork adds a dollar ceiling per day; everything else, including the 402 wording,
streaming usage handling and the admin plane, is unchanged. Regenerate with `diff` against the
original to check this list.

1. `BIND` (default `127.0.0.1`): both listeners bind to loopback; the original bound `0.0.0.0` behind
   Docker port publishing.
2. `DAILY` (default on) and `_period_start()` / `_roll_if_new_day(app)`: an app's counters, including
   `cost`, are zeroed the first time they are touched after local midnight; `period_start` records
   the window.
3. App record: `budget_usd` (0 = no dollar ceiling), `period_start`, and `used.cost`.
4. `usage_from` also reads `usage.cost` (OpenRouter includes it on non-streamed replies); `record`
   accumulates it.
5. `over_budget` returns the ceiling that was hit (`"25000000 tokens"` or `"$30.00 today"`) or False;
   the 402 message names it.
6. Admin verb `POST /api/apps/<name>/budget_usd {"budget_usd": 30}`; `reset` also zeroes `cost`.
7. `State.upgrade()` at boot fills the new fields for records saved by the original.
8. `_upstream` drops the client's `Accept-Encoding` and asks the upstream for `identity`: with gzip
   forwarded (aiohttp's default), the reply body cannot be parsed and the call is counted as unmetered.
9. `Consent` and `component_of` (invariant 6): before the budget, a call is refused with 403
   ("consent: … may not leave this computer") unless `config/consent.toml` (`CONSENT_FILE`) says `true` for its
   component: `speech` for `/v1/audio/...`, `models` for the rest. Read again when the file changes; a missing file
   consents to nothing.
10. The hold (R-50, R-108): `Spending` reads `config/spending.toml` (`SPENDING_FILE`) on change
    (daily limit, hold on or off, hold percent); `used.since_checkpoint` counts dollars since the mathematician's last
    action; `hold_check` sets `app.hold` (`share` or `daily`) when a line is crossed, and every call is then answered
    423 with the hold report, before the budget's 402. Admin verbs `checkpoint` (ignored while held) and `release`,
    `GET /api/apps/<name>/hold`; on the proxy port `GET /<app>/hold` with the app token. A new day lifts a daily hold;
    `reset` lifts any.

- **A hold the workspace asks for** (R-112): `POST /api/apps/<name>/hold {reason}` sets the
    application's hold with that reason (the storage budget's is `storage`) when none stands; calls are then answered 423
    as at the money hold, and `release` lifts it. `STATE.hold_for`.

Not changed: `dashboard.html` (its "est. cost" is still computed in the browser from the display
prices; the server-side `cost` and `budget_usd` appear in `/api/state` and in `stevinctl proxy status`).
