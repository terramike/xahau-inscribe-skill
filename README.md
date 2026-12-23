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
  engine is size-aware first-class, and the tool refused to plan
  or run mainnet work until a one-transaction **probe** measured
  the real mainnet fee. It has: on 2026-12-21 the probe's max-size
  memo cleared on xahau-mainnet at **3,684 drops** (tx
  `BCA969F2…`) — the testnet schedule, 3.7 drops/byte, held on
  mainnet. Full story: [docs/FEES.md](docs/FEES.md).
- **Full history from genesis.** The public mainnet node reports
  `complete_ledgers 1–27994664` — the history-depth caveat that
  memo inscription lives with elsewhere is much softer here.

## Status — released: v0.1.0, self-inscribed on xahau-mainnet (2026-12-21)

| | Measured / verified |
|---|---|
| Usable payload per tx | 954 bytes (1,015 raw memo − 61-byte header) |
| Fee schedule (both networks) | `ceil(30 + 3.6 × memo bytes)` drops — bisected live on testnet, confirmed on mainnet by the probe (3,684 drops at the 1,015-byte max) |
| Cost per MiB (base fees) | ≈ 4.1 XAH (1,100 chunks at the schedule's max-size price) |
| Networks | xahau-testnet (live-proven) · xahau-mainnet (**live**: signed go-live installed, probe record in place, self-inscription complete) |
| Tests | 76 passing, incl. adversarial executor tests against a fake in-process node and the probe gate chain |

### The self-inscription (mainnet receipts)

This tool's first mainnet act was to inscribe itself, from the
dedicated wallet
[`rMRAQq9hF5SizzQnTgf1TGHtCeppcZTX6i`](https://explorer.xahau.network/rMRAQq9hF5SizzQnTgf1TGHtCeppcZTX6i)
— the same account that holds the XRPL edition's inscriptions
(Mike's ruling: one inscription wallet, both networks). Full
receipts: [results-release/SUMMARY.json](results-release/SUMMARY.json).

- **The probe** — one max-size (1,015-byte) memo AccountSet,
  tx `BCA969F224E5684FD55132BE0357B77C9C1B3EC40B3C3750C839490CC706DC9D`,
  charged **3,684 drops**; derived schedule **3.7 drops/byte**.
  Mainnet planning opened on that measurement, not on a guess.
- **SKILL.md** (9,970 bytes, 12 chunks) — inscription
  `83dbcff5531414cf1e8505e7106b15c7f32a433c513fd4069301239d9782c078:7e4499e6ca63b562f40a1a6ff9a75177a2064578d3c75b68614f1800da0323c8`,
  worst case 56,256 drops, txs `861A6906…` → `BE8F7A9D…`.
  Fetched back **byte-identical**.
- **Release bundle** `xahau-inscribe-0.1.0.tar.gz` (78,550 bytes,
  84 chunks) — inscription
  `81aa03de517fc19084a92a3b40adf3fa701f2b6923f5d8bd56110f50d3fbe310:e84ce3f23047a7be74be344a3cfff179791edcdacb2596b3f51d241cd7bf2319`,
  worst case 415,606 drops, txs `5E4CB8C4…` → `7B435CDD…`.
  Fetched back **byte-identical**.
- **Totals:** combined actual fees **354,243 drops** against a
  471,862-drop combined worst case; wallet balance after
  54.642073 XAH. Both plans were rehearsed end-to-end on testnet
  (byte-identical) before the mainnet plans were approved.

### The Genesis Reconstruction Card — a URIToken

One token, held by the inscription account, carrying the
instructions to rebuild this tool from the ledger alone:

- **URITokenID:** `49018FEDA7A59A853650CF44CAE0226C9D55805D22A437F5F26020024A2E65EE`
  · **Mint tx:** `5606E3426597695A14C0CA1AC17E68C8357D2B5A622CC872282B252927852C73`

Why a URIToken and not an XLS-20 NFToken like the XRPL edition's
card: `NFTokenMint` is **amendment-disabled on Xahau** — the
attempt returned `temDISABLED`, was never applied, and charged
nothing. The card was minted as a URIToken instead, Xahau's
native unique-token primitive: same job, the network's own tool
for it. Its QR rides the Pinata IPFS gateway, with fallback
gateways named in the metadata (a lesson from the XRPL card's
first field report). Full record: [nft/RECEIPT.md](nft/RECEIPT.md).

### Testnet proof (Stage A, still on record)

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

The finale that followed — probe → testnet rehearsal → mainnet
self-inscription → the Genesis Card — ran the same day, each
stage on its own authorization; the rulings are in
[docs/INTERVIEW.md](docs/INTERVIEW.md) and the receipts above.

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

Mainnet adds two gates in front of the same flow — both were
passed at release (signed go-live installed under the maintainer's
human-held policy key; the probe record is in the release
receipts) — a signed go-live (`inscribe-run live`, human-held
policy key) and the fee probe:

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
- [results-release/SUMMARY.json](results-release/SUMMARY.json) —
  the mainnet self-inscription receipts (probe, both plans, fees)
- [nft/RECEIPT.md](nft/RECEIPT.md) — the Genesis Reconstruction
  Card (URIToken) mint record

## Ledger citizenship

Inscription writes into **transaction history**, and history
is permanent. Validators don't carry that cost — a normal
server keeps only recent ledgers and validates from current
state. The cost lands on **full-history operators**: the
people and organizations who keep every transaction ever
made. (On XRPL that store is ~44 TB today, growing roughly
400–500 GB a month per xrpl.org's full-history documentation;
Xahau's history is far younger, but it is kept the same way,
by the same kind of operator — the public mainnet node
reports full history from genesis.) Every inscribed byte is
kept forever, replicated across every one of those
operators. That is the real price of permanence.

This edition's own footprint, from the release receipts:
**96 transactions, ~88 KB total** (SKILL.md at 9,970 B + the
release bundle at 78,550 B). Small — but small is not free,
and we don't claim otherwise.

Where this edition stands better than most: Xahau's fees are
**size-aware**. Measured on mainnet, the network charges
~3.7 drops per memo byte — the fee probe (tx
`BCA969F2…`) paid 3,684 drops for a max-size 1,015-byte
memo. So unlike a flat-fee chain, this edition pays roughly
in proportion to the history it writes. That doesn't make
the weight zero; it makes it priced.

And the scale caveat, plainly: at ~1,100 transactions per
MiB, bulk inscription at mass scale would be a real load on
any network. This tool is for artifacts that deserve
permanence — skill files, texts, receipts, small models —
not a storage layer.

So the rules, which this tool follows and asks its users to:

1. **Inscribe only what deserves permanence.** If a file just
   needs to exist somewhere, ordinary storage is cheaper for
   everyone.
2. **For anything large, put the hash on-ledger and the
   content elsewhere.** A SHA-256 in a memo proves a file
   forever at ~1 KB; the bytes can live on IPFS or ordinary
   storage. (The Genesis Card does exactly this for its
   image.)
3. **Submit in small, paced batches.** The executor's default
   is batches of 8 — never a firehose.
4. **The 25 MB cap is a ceiling, not a target.**

*Added 2026-12-22, after a veteran XRP developer raised the
history-weight concern with us directly. He was partly right,
and the part he was right about is the part written above.*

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
- **[Inscriptions feed](https://terramike.com/inscribe/)** —
  every inscription from both editions, published as an
  [RSS feed](https://terramike.com/inscribe/feed.xml) plus a
  [JSON twin](https://terramike.com/inscribe/inscriptions.json):
  the full map an agent needs to rebuild each file from the
  ledger alone. This edition's two mainnet inscriptions are
  entries in it.
