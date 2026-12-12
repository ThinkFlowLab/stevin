# Images for pull requests to other projects

This branch holds no code and shares no history with `main`. It keeps screenshots that pull requests to other
projects link to, at a commit, so that the link keeps showing what was reviewed. Do not delete the branch or rewrite
it: a removed commit breaks those links. Add a new commit instead.

## `sciencediscovery/d1/`

For the pull request that adds Stevin as a built-in source to
[ScienceDiscovery](https://github.com/openJiuwen-ai/sciencediscovery). Taken on Linux with Chrome at 1600×1000.

| File | What it shows |
| --- | --- |
| `1-stevin-page-ink-and-margin.webp` | A Stevin page: a question and an idea written by hand, and the margin with the claims, the signed statements and their state. The page is the test fixture `tests/fixtures/ink/problem1-16.jsonl.gz`. |
| `2a-stevin-gear-mcp.webp` | Stevin's settings (the gear, Services tab): MCP on, one board open to programs, and the server's address and token to copy. |
| `2b-sd-mcp-servers-en.webp`, `-zh.webp` | ScienceDiscovery's Settings, MCP servers: Stevin built in, connected, switched on for sessions. |
| `3a-sd-permission-en.webp`, `-zh.webp` | A session asks before it calls a Stevin tool. |
| `3b-sd-answer-en.webp`, `-zh.webp` | A question about a claim on that page, answered from Stevin's records: the claim, its signed statement and the kernel's certificate. |
