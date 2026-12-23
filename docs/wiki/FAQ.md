# FAQ

## What does it cost?

On Xahau, fees are priced by memo size. The measured schedule
(bisected on testnet, confirmed on mainnet by the probe) is
`ceil(30 + 3.6 × memo bytes)` drops: a full-size 1,015-byte
chunk clears at **3,684 drops**, so one MiB of payload (1,100
chunks) costs ≈ **4.1 XAH** in base fees. Small files cost far
less than the max-size rate suggests — the 704-byte demo blog
post (2 chunks) cost 4,085 drops total.

The worked example is the tool's own release: the probe (3,684
drops) plus 96 inscription chunks (SKILL.md + the full release
bundle) cost **357,927 drops combined actual**, against a
471,862-drop combined worst case for the two plans.

On XRPL, for comparison: flat 12 drops per chunk in the
sibling's release runs — 0.011 XRP per MiB. Same format,
different fee physics; that's why this edition exists.

## How fast is it?

The release inscriptions ran at batch size 8 with a fee-bump
grace window: 96 chunks in two runs of a few minutes each. This
is an archival medium, not a transfer protocol — inscribe
things that are small and meant to be permanent.

## Why memos in transaction history? Why not ledger state?

Because history is the part of the ledger that is append-only,
public, and portable across every XRPL-family network — and
because an AccountSet memo moves no value and needs no
trustline, no issued asset, and no counterparty. The honest
trade: state is cheaper to read back, but inscriptions in
history depend on **full-history nodes** (or indexers) to serve
old transactions. Xahau mainnet's public node reports full
history from genesis (`complete_ledgers 1–27994664` at build
time), which softens that caveat here — as a node property,
not a guarantee.

Xahau's own state-based alternative is the PWALoader
amendment: one document per account stored as a ledger object,
priced per byte. For small single documents it may be the
better transport; for multi-chunk files, XMDL memos are the
portable format. A head-to-head evaluation is a roadmap item
in the sibling repo.

## Doesn't this spam the ledger / weigh down history?

It writes into history, and history is permanent — so the
question is fair. Validators don't store history: a normal
server keeps only recent ledgers and validates from current
state. The weight lands on **full-history operators**, who
keep every transaction ever made, forever, replicated across
each of them. (On XRPL that store is ~44 TB growing
~400–500 GB a month; Xahau's history is younger, but kept
the same way.)

This edition's own footprint is 96 transactions and ~88 KB.
Small, not free. Where Xahau helps: its fees are
**size-aware** — measured on mainnet at ~3.7 drops per memo
byte (the fee probe paid 3,684 drops for a max-size memo) —
so this edition pays roughly in proportion to the history it
writes. At ~1,100 transactions per MiB, bulk inscription at
mass scale would still be a real load on any network — so
this tool is for artifacts worth permanence, submitted in
small paced batches, and anything large belongs behind a
hash on-ledger with the content on IPFS or ordinary storage.
The full statement is the README's **Ledger citizenship**
section. (This entry was added 2026-12-22, after a veteran
XRP developer raised the concern directly — a fair point,
taken seriously.)

## Which networks work?

- **Xahau testnet** — fully proven: full cycles, interrupt/
  resume drills, the blog-kit proof post (NetworkID 21338).
- **Xahau mainnet** — live (NetworkID 21337): the signed
  go-live and the fee probe were completed on the record, and
  the tool's self-inscriptions are the receipts.
- **XRPL testnet + mainnet** — the sibling edition,
  [xrpl-inscribe](https://github.com/terramike/xrpl-inscribe-skill),
  live under the same model.

## Why is the Genesis Card a URIToken, not an NFT?

Because on Xahau it couldn't be an XLS-20 NFToken:
`NFTokenMint` is **amendment-disabled** on the network — the
attempt returned `temDISABLED`, was never applied, and charged
no fee. The card was minted as a **URIToken** instead
(`49018FED…`), Xahau's native unique-token primitive: one
unique, issuer-bound token whose URI carries the
reconstruction metadata. Differences to know: URITokens have
no taxon (identity is issuer + URI; a duplicate mint fails
with `tecDUPLICATE`), and transfer happens through sell
offers; flag 1 keeps this one burnable by the issuer, as the
XRPL card is. Full record: `nft/RECEIPT.md` in the repo.

## Is it private? Can I inscribe secrets?

No, and don't. Memos are public and permanent. `--encrypt`
(scrypt → AES-256-GCM) hides content, but the manifest still
reveals the filename, the approximate size, and the plaintext
SHA-256 — enough to identify known files. Ciphertext on a
public ledger is also a permanent bet on that encryption.

## Who checked this? Is it audited?

This edition shipped under the cooperative model from the
start (see [Security Model](Security-Model)). The external
auditor's HOLDs on the sibling edition's *hardened* claims
stand on the record in that repo; the correctness machinery
those fix rounds produced is what this edition runs. No
auditor has cleared this edition, and nothing here claims
otherwise.

## Can someone forge chunks and corrupt a file?

They can publish memos; they can't make a reader accept them.
Rebuilds accept chunks only from the origin account's own
validated, successful AccountSet transactions, verify every
chunk's SHA-256, and require the rebuilt file to match the
manifest's whole-file hash and exact size. A forged chunk
fails verification and the file simply doesn't rebuild —
loudly, never silently. (Proven live on the sibling with a
poisoning drill; the code path is shared.)

## What if a run is interrupted?

Run the same command again. Progress lives on the ledger:
resume-by-scan counts what's already validated under the
original plan and submits only the missing chunks, with
spending tracked cumulatively so the approved worst case
still binds. The Stage A testnet drill stopped at 2/7 chunks
and resumed to a byte-identical completion; a real mid-run
service restart was also recovered with zero new submissions.

## Where are the files, really?

In the transaction history of the inscribing account, spread
across one AccountSet transaction per chunk. The
[inscriptions feed](https://terramike.com/inscribe/) lists
every inscription from both editions with the identifiers
needed to rebuild them, and the Genesis Reconstruction Card
(this edition's URIToken, held by the inscription account)
carries the instructions on-ledger — start there if you want
the full worked example.
