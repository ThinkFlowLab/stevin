# mcpserver/

`stevin-mcp`: Stevin as a server of the Model Context Protocol, for another system's agent (R-263,
`doc/spec/7-platform/mcp.md`). A process of its own on the loopback address, with a token of its own; one more client
of the workspace server, through the routes of a program that is a client (`server/external.py`, R-259 to R-262), and
of the kernel service for a compile. It holds no page drivers' token and no model's key, and no tool signs a
statement, sets a mark, lifts a hold or changes consent or the daily limit.

    ./stevinctl mcp start | stop | status | token | url

It starts and stops with the other services (`[mcp] autostart = true`, the default; `false` in
`config/endpoints.local.toml` keeps it off unless started by hand); `./stevinctl status` shows it. Its port is `[mcp] port` (8620, moved with the
installation's other ports: a worktree slot has its own); its token is `.run/mcp.token`, written when missing,
readable by the account alone. A client's configuration:

| | |
|---|---|
| Transport | Streamable HTTP |
| Address | `http://127.0.0.1:<port>/mcp` (`./stevinctl mcp url`) |
| Header | `Authorization: Bearer <token>` (`./stevinctl mcp token`) |
| Optional header | `X-Stevin-Client: <name>`: the name the client's rows and requests carry on a page's record; else `[mcp] client`. An agent's, the server's or the mathematician's name is passed over |

A program that holds the token reads the boards the mathematician opens to programs and may start work there that costs
money, under the installation's daily limit and hold. What that program sends on to a model service of its own is not
Stevin's to stop, so MCP is a component of consent (R-264): its check-mark and the MCP section in the gear's Services
tab (the boards there are, All boards, New boards), which also shows whether the server runs, its address, and on the
computer itself a Copy of the token (`GET /api/mcp`, `GET /api/mcp/token` of the workspace server). The check-mark is
the switch: a start with the services leaves it as it is. Starting the server by hand (`./stevinctl mcp start`) turns
MCP on and, where nothing is opened yet, ticks All boards and New boards, and says so; a selection made in the gear is
kept by a later start. Unticking MCP closes the door while the process runs. The workspace server's routes decide at every request; this
server refuses every tool while MCP is off and serves an export only while its board is open (`tools.still_open`, the
board in `.run/mcp-files/<export>/.board`).

- `service.py`: the transport and the process. `POST /mcp` takes one JSON-RPC message and answers a request with one
  JSON object; a notification is answered 202; a GET or DELETE of `/mcp` is 405 (no stream, nothing sent unasked);
  nothing is kept between calls. Both eras of the protocol are spoken on the one endpoint: a request that carries its
  version in `params._meta` is the stateless protocol (`MODERN`: `server/discover`, `tools/list`, `tools/call`; the
  headers `MCP-Protocol-Version`, `Mcp-Method` and `Mcp-Name` checked against the body, error -32020; an unsupported
  version is error -32022 with the versions spoken; every result `resultType: "complete"`), and an `initialize` opens
  the handshake of the revisions before it (`LEGACY`: `initialize`, `ping`, `tools/list`, `tools/call`). `GET /info`
  lists the revisions spoken. `Host` and `Origin` are checked by `server/origin.py`, the token by
  `server/bearer.py`'s middleware; `GET /info` is open. `GET /files/{key}/{name}` serves what `page_export` made, with
  no token: the key (192 bits, `secrets.token_urlsafe(24)`, in `.run/mcp-files/<export>/.key`) is the permission, for
  that export's files alone, on the loopback address, while the export is kept (a day); it opens no page, no tool and
  no other export, and is not the export's id. A wrong or expired key, or a name outside the fixed set, is 404. A
  tool's result is `structuredContent` and the same JSON as a text block; a refusal is a tool error (`isError`) with
  the workspace's reason. Written on aiohttp, the workspace's own HTTP library, with no dependency of its own; the
  official `mcp` package's client is what it is tried against, in both eras.
- `tools.py`: the tools, each `(ctx, args) -> dict`, and `TOOLS`, the list with every tool's description and input
  schema. `Workspace` calls `/api/external/…` with the token of `.run/external.token`; `Jobs` keeps this process's
  own work (a compile, an export, a re-check) in memory, so that a tool answers within `wait_s` (forty seconds at most)
  and is asked again with `job`. Exports are kept a day under `.run/mcp-files/<export>/`. The jobs are bounded
  (`AT_ONCE`): one re-check at a time (`[mcp] rechecks`), four compiles, two exports; the same work asked again while
  it runs (the same page or export to re-check, the same page and files to export, the same text, names and clock to
  compile) is the running job, and work past the bound is refused at once with the running jobs' ids. A re-check runs
  in a session of its own with a clock of `RECHECK_PAIR_S` (15 minutes) a certificate; a stop, the clock or the
  server's end sends its process group SIGTERM (`kernel/recheck.py` stops its Lean runs) and SIGKILL after
  `RECHECK_GRACE_S`, and `job_stop` says `stopped` once it is gone. A cut download leaves no `.part`. The newest 64
  finished jobs are kept, a day at most. What a tool's result carries that this server built itself (a compile's
  messages, a re-check's log, steps and manifest, an error's text) goes through `private`: the installation's path,
  home directories and this machine's name are rewritten (`<stevin>`, `~`, `this machine`); no `machine` and no local
  path is returned.

| Tool | Calls |
|---|---|
| `stevin_status`, `page_list`, `page_create`, `page_read`, `row_read`, `page_changes` | the reading routes, a new page |
| `row_write`, `row_request`, `row_adopt`, `job_stop`, `row_offer_proof` | the writing routes; each returns at once |
| `formalise` | `row_write` and `row_request formalise`, on the page named, else on a new page (of the board named, or of `scratch`): one statement per page |
| `mathlib_search` | `GET /api/external/mathlib` |
| `lean_compile` | the kernel service's `/compile`, at the kernel consent allows |
| `page_export` | the archive, the claims as Markdown, the quick report: downloaded here, returned as addresses, sizes and hashes |
| `archive_recheck` | `python -m kernel.recheck` on an exported archive, as a process of this server's |

Tests: `tests/test_mcp.py` (fast: the protocol's messages in both eras, the token and the origin, the list of tools,
every tool through a real workspace server with a fake kernel; the bounds, the same job, and a re-check's stop and
clock with a stand-in process and its child, never Lean).
