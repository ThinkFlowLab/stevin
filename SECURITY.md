# Security

Stevin runs programs a model wrote and Lean files a model wrote, and it decides a mark from what Lean accepted. A way
around any of its walls is a security problem: a program or a Lean file that reaches the network, the file system
outside its directory, the model key or another installation's records; a proof that passes the certificate check
without proving its statement; data that leaves the mathematician's machines without their consent.

**Report it privately**, through GitHub's private vulnerability reporting: the repository's *Security* tab, *Report a
vulnerability*. Only the maintainers see the report. Please do not open an issue, start a discussion or post on Zulip
about it until a fix is released.

A report helps most with the smallest file or page that shows the problem, the commit it was seen on, and what you
expected instead. Every confirmed route around the certificate check becomes a test fixture
(`tests/fixtures/lean/`), as every known route already is.
