# xahau-inscribe

**Put a file on Xahau. Get it back from Xahau. Prove it's the same file.**

xahau-inscribe slices a file into ~1 KB chunks; each chunk rides
in the memo of one AccountSet transaction carrying the network's
**NetworkID**. Later, anyone can scan that account's transaction
history, sort the chunks, verify every hash, and rebuild the
original file byte for byte. It is the Xahau edition of
[xrpl-inscribe](https://github.com/terramike/xrpl-inscribe-skill):
the same XMDL format, the same plan → approve → run discipline,
for Xahau networks only — with size-aware fees as a first-class
citizen instead of an exception.

Current release: **v0.1.0** (2026-12-21) — the Simple Edition
model from the start, stated plainly in
[Security Model](Security-Model). Its first mainnet act was to
inscribe itself: SKILL.md (12 chunks) and the full release
bundle (84 chunks) are on xahau-mainnet, fetched back
byte-identical, for 354,243 drops in combined actual fees
against a 471,862-drop worst case. Receipts live in the repo
under `results-release/SUMMARY.json`.

## Start here

- [Getting Started](Getting-Started) — install, and the
  plan → approve → run walkthrough (plus mainnet's two gates)
- [XMDL Format](XMDL-Format) — the chunk format, byte by byte
  (shared with the XRPL edition)
- [Blog Kit](Blog-Kit) — an account whose inscriptions are dated
  markdown files is a blog
- [Security Model](Security-Model) — what the guardrails are
  and are not
- [FAQ](FAQ) — cost, speed, history vs state, the URIToken card

## Key facts

| | Measured |
|---|---|
| Usable payload per tx | 954 bytes (1,015 raw memo − 61-byte header) |
| Networks | xahau-testnet (NetworkID **21338**) · xahau-mainnet (NetworkID **21337**) — both verified from the nodes' own `server_info` |
| Fee schedule | Size-aware: `ceil(30 + 3.6 × memo bytes)` drops; mainnet confirmed by probe — 3,684 drops at the 1,015-byte max (3.7 drops/byte) |
| Cost per MiB | ≈ 4.1 XAH at the schedule's max-size price |
| History | The public mainnet node reports full history from genesis (`complete_ledgers 1–27994664` at build time) |

## The one caveat

Inscriptions live in **transaction history, not ledger state**.
Only full-history nodes (or indexers) can hand the old
transactions back. Xahau mainnet's public node currently reports
full history from genesis — a node property, not a protocol
guarantee — so verify coverage before trusting a scan (the tool
does), and publish the manifest hash off-ledger as a trust
anchor. What permanent history costs the people who keep
it — and the rules this tool follows because of it — is in
the [FAQ](FAQ) ("Doesn't this spam the ledger?") and the
README's Ledger citizenship section.

## Links

- Repo: https://github.com/terramike/xahau-inscribe-skill
- Sibling edition (XRPL): https://github.com/terramike/xrpl-inscribe-skill
- The inscription account (shared with the XRPL edition;
  everything it has done is public):
  https://explorer.xahau.network/rMRAQq9hF5SizzQnTgf1TGHtCeppcZTX6i
- Genesis Reconstruction Card (a URIToken — see [FAQ](FAQ) for
  why): receipt in the repo, `nft/RECEIPT.md`
- Inscriptions feed (both editions, the full rebuild map):
  https://terramike.com/inscribe/ ·
  [RSS](https://terramike.com/inscribe/feed.xml) ·
  [JSON](https://terramike.com/inscribe/inscriptions.json)
- Companion core skill: https://github.com/terramike/xrpl-muse-skill
