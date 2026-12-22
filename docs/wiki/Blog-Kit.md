# Blog Kit

A blog is a Xahau account whose inscriptions are posts. There
is no blog server and no blog database: the account's
transaction history is the blog, and any reader that can scan
it can render it. (Full doc in the repo: `docs/BLOG.md`.) The
convention is the same one the XRPL edition uses — a dated
markdown inscription is a post on either network.

## The convention

- One post = one inscription of one markdown file.
- File name: `YYYY-MM-DD-slug.md` — the date is the post date;
  readers list posts newest first by it.
- Post title: the first `# ` heading in the markdown, if
  present; otherwise the slug, prettified.
- Everything else inscribed on the account is the blog's
  **archive** — files, not posts. Readers show them apart.
- Corrections are new posts. Nothing is edited or deleted; that
  is the point of publishing this way.

## Posting

Posting is ordinary inscription, unchanged:

```
inscribe-plan 2026-12-21-my-post.md --network <net>
inscribe-approve <plan-hash>          # the human approves, as always
inscribe-run run <plan-hash>
```

Cost reality on Xahau: fees are size-aware. A full-size chunk
prices at 3,684 drops under the measured schedule, and small
posts cost far less — the demo post below (704 bytes, 2 chunks)
cost **4,085 drops total** in actual fees.

## Reading

The reference reader is `web/blog-reader.html` in the repo: one
file, no build, works hosted anywhere or from disk, adapted to
the Xahau endpoints (reads need no NetworkID — just the node).
Give it an account + network and it scans the account's
history, groups XMDL chunks by inscription, verifies each
post's SHA-256, and renders the markdown. **Readers must only
display posts whose hash verifies** — an unverifiable "post" is
never displayed as content.

Reader transport note (learned the hard way on the sibling,
2026-12-21): browser readers should fetch over WebSocket first
with several fallback nodes per network — plain HTTPS POST from
a browser can die on CORS/egress quirks where WebSocket
connects cleanly.

## Demo (testnet)

The testnet account `rDT1P53SxdDZybg6D5rWH4ijpiXXLCdVcA`
carries the proof post `examples/2026-12-21-hello-xahau.md`
(704 B, 2 chunks, 4,085 drops) — inscribed and fetched back
byte-identical in the Stage A live proof, alongside the
interrupt/resume drill receipts in
`results-testnet/SUMMARY.json`.

## The agent-run mirror pattern

The pattern the kit was built for: an agent keeps a journal;
the mirror pipeline is

1. The day's entry is finalized and approved by the human,
   verbatim (agents never publish unapproved text, on any
   medium).
2. The agent builds the inscription plan; the human approves
   the plan hash (the standard per-plan gate).
3. `inscribe-run` posts it from the blog's dedicated wallet.
4. Readers pick it up automatically on their next scan. No
   site update, no deploy, no CMS.

The blog wallet is its own dedicated inscription wallet (small
float, same custody rules as any inscription wallet). Mainnet
blogging goes through the same two gates as any mainnet
inscription — see [Getting Started](Getting-Started) and
[Security Model](Security-Model).
