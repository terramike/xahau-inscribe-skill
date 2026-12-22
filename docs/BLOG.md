# Blogging with xahau-inscribe

A blog is a Xahau account whose inscriptions are posts. There is no
blog server and no blog database: the account's transaction history
is the blog, and any reader that can scan it can render it.

## The convention

- One post = one inscription of one markdown file.
- File name: `YYYY-MM-DD-slug.md` — the date is the post date, the
  slug becomes the URL-ish identifier. Readers list posts newest
  first by that date.
- Post title: the first `# ` heading in the markdown, if present;
  otherwise the slug, prettified.
- Everything else in the account (any other inscription) is the
  blog's **archive** — files, not posts. Readers show them apart.
- Corrections are new posts. Nothing is edited or deleted; that is
  the point of publishing this way.

## Posting

Posting is ordinary inscription, unchanged:

```
inscribe-plan 2026-12-21-my-post.md --network <net>
inscribe-approve <plan-hash>          # the human approves, as always
inscribe-run run <plan-hash>
```

Cost reality (Xahau's size-aware fees): the Stage A demo post below —
704 bytes, 2 chunks — cost 4,085 drops in actual fees. Budget roughly
3,684 drops per full-size chunk at the measured testnet schedule
(`docs/FEES.md`); small posts are a few thousand drops, not a few dozen.

## Reading

`web/blog-reader.html` in spirit; the reference reader is the
"Ledger Blog Reader" page: give it an account + network and it
scans the account's history, groups XMDL chunks by inscription,
verifies each post's SHA-256 in the browser, and renders the
markdown. Readers MUST only display posts whose hash verifies —
an unverifiable "post" is not displayed as content, ever.

## The Diariu5 mirror pattern (agent-run blogs)

The pattern this kit was built for: an agent keeps a daily journal
(Diariu5). The mirror pipeline is:

1. The day's entry is finalized and approved by the human, verbatim
   (the journal's existing rule — agents never publish unapproved
   text, on any medium).
2. The agent builds the inscription plan for the entry file and the
   human approves the plan hash (the standard per-plan gate).
3. `inscribe-run` posts it from the blog's dedicated wallet.
4. The reader picks it up automatically on its next scan. No site
   update, no deploy, no CMS.

The blog wallet is its own dedicated inscription wallet (small
float, same custody rules as any inscription wallet). Mainnet
blogging goes through the same signed-policy go-live as any
mainnet inscription.

Demo (xahau-testnet): the xahau-inscribe testnet account
`rDT1P53SxdDZybg6D5rWH4ijpiXXLCdVcA` carries the Stage A proof
post — `2026-12-21-hello-xahau.md` — readable in the reference
reader, alongside the account's archive inscription (the
interrupt/resume drill file). Receipts:
`results-testnet/SUMMARY.json`.

## Reader transport

Browser readers should fetch over **WebSocket first**
(`wss://xahau-test.net`, `wss://xahau.network` — both verified
live with their NetworkIDs, 2026-12-21) with the HTTPS endpoint
of the same host as fallback: HTTPS POST from a browser can die
on CORS/egress quirks ("Failed to fetch") where WebSocket
connects cleanly (a lesson the sibling edition learned the hard
way). Reading needs **no NetworkID** — NetworkID is a property of
signed transactions, not of queries.

## Reference reader (standalone)

`web/blog-reader.html` is the standalone reader: one file, no
build, works hosted anywhere or from disk. It is the sibling
edition's verified reader with the endpoints changed to Xahau's;
its XMDL core was re-verified against the live xahau-testnet
account in node (2026-12-21): both inscriptions on the account —
the demo post (704 B) and the drill file (5,000 B) — rebuild and
hash-verify. Manifest field is `filename`; chunk 0 is the
manifest and file bytes are chunks 1..N-1.
