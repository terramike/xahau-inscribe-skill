# xahau-inscribe

**Put a file on Xahau. Get it back from Xahau. Prove it's the same file.**

The Xahau edition of [xrpl-inscribe](https://github.com/terramike/xrpl-inscribe-skill):
the same tool, the same XMDL chunk format, the same plan → approve →
run discipline — for Xahau networks only. A file is sliced into
~1 KB chunks; each chunk rides in the memo of one AccountSet
transaction carrying the network's **NetworkID** (21338 testnet /
21337 mainnet). Later, anyone can scan the account's transaction
history, sort the chunks, verify every hash, and rebuild the
original file byte for byte.

Two things make Xahau its own edition rather than a network flag:

- **Fees are priced by size.** A memo transaction's clearing fee
  grows with the memo (measured on testnet: 366 drops at 100 bytes,
  3,511 at the 1,015-byte max — vs XRPL's flat 10–12). The fee
  engine is size-aware first-class, and **xahau-mainnet's schedule
  is unmeasured**: the tool refuses to plan or run mainnet work
  until a one-transaction **probe** has measured the real fee.
  Full story: [docs/FEES.md](docs/FEES.md).
- **Full history from genesis.** The public mainnet node reports
  `complete_ledgers 1–27994664` — the history-depth caveat that
  memo inscription lives with elsewhere is much softer here.

## Status — Stage A: built and testnet-proven (2026-12-21)

| | Measured / verified |
|---|---|
| Usable payload per tx | 954 bytes (1,015 raw memo − 61-byte header) |
| Testnet fee schedule | `ceil(30 + 3.6 × memo bytes)` drops — bisected live, see [docs/FEES.md](docs/FEES.md) |
| Cost per MiB (testnet, base fees) | ≈ 4.1 XAH (1,100 chunks at the schedule's max-size price) |
| Networks | xahau-testnet (live-proven) · xahau-mainnet (**locked**: signed go-live + probe record required) |
| Tests | 76 passing, incl. adversarial executor tests against a fake in-process node and the probe gate chain |

Live proof on xahau-testnet, from the dedicated wallet
`rDT1P53SxdDZybg6D5rWH4ijpiXXLCdVcA` (faucet-funded; receipts in
[results-testnet/SUMMARY.json](results-testnet/SUMMARY.json)):

- **Full cycle:** the blog-kit post
  `examples/2026-12-21-hello-xahau.md` (704 B, 2 chunks) inscribed
  and fetched back **byte-identical** — 4,085 drops in actual fees.
  The run even survived a real mid-run service restart: a re-run
  returned `already_complete` from the ledger scan with zero new
  submissions.
- **Interrupt/resume drill:** a 5,000-byte file (7 chunks) stopped
  cleanly at 2/7 chunks, resumed by scan, completed — 20,745 drops
  total, fetched back **MATCH**.
- Every transaction carries NetworkID **21338** (verified on-ledger).

Mainnet has not been touched: no mainnet wallet exists, no probe
has run. The finale — probe → testnet rehearsal → mainnet
self-inscription → a Xahau Genesis Card — is staged in
[docs/INTERVIEW.md](docs/INTERVIEW.md), each stage on its own
authorization.

## Quick start

The write path is plan → approve → run. There is no direct-submit
command: the legacy `inscribe` command bypassed per-plan approval
and refuses, with a pointer here.

```bash
pip install xrpl-py cryptography

bin/inscribe-run wallet-create --network xahau-testnet   # seed shown ONCE
bin/inscribe-plan file.bin --network xahau-testnet       # prints the plan + its hash
bin/inscribe-approve <plan-hash>                         # record the human's approval
bin/inscribe-run run <plan-hash>                         # execute inside the approved bounds

python3 src/xahau_inscribe.py fetch rACCOUNT… rebuilt.bin \
    --network xahau-testnet \
    --inscription-id <sha256>:<manifest_sha256>          # trusted identifier required
python3 src/xahau_inscribe.py verify file.bin rebuilt.bin    # MATCH

python3 src/xahau_inscribe.py estimate file.bin          # testnet cost, size-aware
python3 src/xahau_inscribe.py chunk file.bin chunks/     # slice it locally (XMDL/2)
```

Mainnet, when its stage comes, adds two gates in front of the same
flow: a signed go-live (`inscribe-run live`, human-held policy key)
and the fee probe:

```bash
bin/inscribe-run probe-plan        # build the probe plan (spends nothing)
bin/inscribe-approve <probe-hash>  # the human approves the probe spend
bin/inscribe-run probe-run <probe-hash>   # ONE max-size memo tx; its
                                          # charged fee becomes the
                                          # mainnet schedule
```

## The model, plainly

This is the **simple edition** model (Mike's ruling, in
[docs/INTERVIEW.md](docs/INTERVIEW.md)): cooperative guardrails —
per-plan approval binding an exact fee band and worst-case total, a
cumulative spend ledger asserted before every signature, a
submission journal reconciled wallet-wide, policy caps the agent
cannot raise, and a dedicated wallet holding a small float as the
real blast-radius control. It is not a vault against the agent
itself, and it doesn't claim to be. [SECURITY.md](SECURITY.md) has
the details and the threat notes.

Encryption (`--encrypt`, scrypt → AES-256-GCM) is available as an
optional flag. Memos are public by default — never inscribe
secrets in plaintext.

## The one caveat to understand

Inscriptions live in **transaction history, not ledger state**.
The file is on the ledger forever, but only full-history nodes (or
indexers) can hand the old transactions back. Xahau mainnet's
public node currently reports full history from genesis; treat
that as a node property, verify coverage before trusting a scan
(the tool does), and publish manifest hashes off-ledger as trust
anchors.

## Blog kit

An account whose inscriptions are dated markdown files
(`YYYY-MM-DD-slug.md`) is a blog: no server, no database — the
account's history is the blog, and any reader that can scan it can
render it. [docs/BLOG.md](docs/BLOG.md) has the convention;
[web/blog-reader.html](web/blog-reader.html) is the standalone
reference reader adapted to the Xahau endpoints (reads need no
NetworkID — just the node). The Stage A proof post above is the
demo: point the reader at the testnet wallet.

## Docs

- [SKILL.md](SKILL.md) — the companion-skill contract
- [SPEC.md](SPEC.md) — the XMDL/2 chunk format (shared with the
  XRPL edition; XMDL/1 still decodable)
- [docs/INTERVIEW.md](docs/INTERVIEW.md) — the rulings this
  edition was built under, and the staged finale
- [docs/FEES.md](docs/FEES.md) — measured fees, verified node
  facts, and the probe gate
- [docs/BLOG.md](docs/BLOG.md) — the blog kit
- [SECURITY.md](SECURITY.md) — the model, wallet rules, threats
- [results-testnet/SUMMARY.json](results-testnet/SUMMARY.json) —
  Stage A live receipts

## Family — related projects

- **[xrpl-inscribe](https://github.com/terramike/xrpl-inscribe-skill)**
  — the sibling XRPL edition: same format, same discipline, flat
  fees, already self-inscribed on XRPL mainnet with its own
  Genesis Reconstruction Card. Each edition works without the
  other.
- **[XRPL Muse skill](https://github.com/terramike/xrpl-muse-skill)**
  — the core signing/policy skill of the workshop. It enforces a
  trading policy and rejects memos by design, which is exactly why
  inscription lives in these companion tools instead.
- **[qr-file-pack](https://github.com/terramike/qr-file-pack)** —
  the offline sibling: the same envelope idea carried on printed
  QR codes instead of a ledger.
- **[TrustLink](https://trust.terramike.com)** — the trust/identity
  rail from the same workshop.
