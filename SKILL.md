# xahau-inscribe

> The Xahau edition of xrpl-inscribe — simple edition model from the start (Mike's rulings: `docs/INTERVIEW.md`). Same XMDL format, same plan → approve → run discipline, Xahau networks only, size-aware fees, and a measured-fee probe standing in front of mainnet. — companion skill

Cut a file into memo-sized chunks, inscribe them on Xahau one
transaction at a time — every transaction carrying the network's
NetworkID — and reassemble the file from transaction history
alone, verified by hashes at every step.

**Version:** 0.1.0 · **Status:** released 2026-12-21 —
**testnet-proven** (receipts in `results-testnet/SUMMARY.json`)
and **self-inscribed on xahau-mainnet** (receipts in
`results-release/SUMMARY.json`): the signed go-live was installed
under the maintainer's human-held policy key, the fee **probe**
measured mainnet's schedule (3,684 drops at the 1,015-byte max),
and both release plans ran and fetched back byte-identical.
**Sibling:** [xrpl-inscribe](https://github.com/terramike/xrpl-inscribe-skill)
(the XRPL edition; each works without the other)
**Companion to:** XRPL Muse skill (core stays frozen — see below)

## What it does

- `estimate` — tx count and total fees for a file on xahau-testnet,
  from the measured size-aware schedule. No network writes.
  (Mainnet estimates price from the probe record's measured
  schedule; before the probe ran they were refused outright.)
- `chunk` — slice a file into XMDL/2 chunk payloads + manifest, locally.
- `fetch` — scan an account's history and rebuild the file. Requires
  a **trusted inscription identifier** (`--model-id` or
  `--inscription-id <sha256>:<manifest_sha256>`); chunks count only
  from the origin account's own validated, successful AccountSet
  transactions (foreign-account memos are ignored). Read-only;
  works on mainnet too.
- `verify` — compare two files by hash (e.g. original vs reassembled).
- **Blog kit** — an account whose inscriptions are dated markdown
  files (`YYYY-MM-DD-slug.md`) is a blog; convention in
  `docs/BLOG.md`, standalone reference reader in
  `web/blog-reader.html` (Xahau endpoints; displays only posts
  whose SHA-256 verifies). The Stage A proof post lives on the
  testnet account.
- `inscribe` — **refused**, as in the sibling: the direct-submit
  command bypasses per-plan approval and policy checks; it points
  at plan → approve → run.

```bash
python3 src/xahau_inscribe.py estimate model.npz
python3 src/xahau_inscribe.py chunk model.npz chunks/
python3 src/xahau_inscribe.py fetch rACCOUNT… rebuilt.npz \
    --network xahau-testnet --inscription-id <sha256>:<manifest_sha256>
python3 src/xahau_inscribe.py verify model.npz rebuilt.npz
```

## Autopilot

Three programs over a shared core (`src/inscribe_core.py`), forked
from the sibling's simple edition. The guardrails are
**cooperative** — they keep the agent honest and bounded; the real
blast-radius control is the dedicated wallet's small float.

- `inscribe-plan <file> [--network N] [--encrypt]` — builds an
  **inscribe-plan/2**: file hash, the exact ordered chunk payloads
  (their hashes are in the plan), a **fee band** (per-tx base + max
  from the measured size-aware schedule, worst-case total), totals
  — printed in full with its canonical SHA-256 **plan hash**. Never
  sees the seed.
- `inscribe-approve <plan-hash>` — records the human's approval of
  that exact hash (the approval itself is the human's word in
  chat). The plan must pass strict schema validation to be
  approvable. Approves probe plans too (same hash discipline).
- `inscribe-run wallet-create | status | policy-keygen |
  policy-propose | policy-install | live | read-only |
  probe-plan | probe-run | run | resume` — the executor:
  - **per-network wallets** (`~/.inscribe-xahau/wallet-<network>.json`,
    0600, seed shown once at creation; separate seeds per network);
  - **signed policy**: caps and the network lock take effect only
    with a valid Ed25519 signature from the human-held policy key
    (`tools/policy_sign.py` is the offline signing helper). A
    tampered policy is refused; an unsigned policy can never
    authorize mainnet and, under an installed key, can only tighten
    caps. `live` emits a go-live proposal; only the human's
    signature installs it. `read-only` relocks instantly.
    (No policy key is installed in this edition's home yet — the
    ceremony belongs to the mainnet stage.)
  - **the probe**: `probe-plan` builds an **inscribe-probe/1**
    plan — one max-size (1,015-byte) memo transaction, first bid
    at the testnet schedule's max-size price, ceiling at the
    policy per-tx cap. `probe-run` executes it after approval and
    writes `~/.inscribe-xahau/probe-mainnet.json` from the fee
    **actually charged**. Until that record exists, mainnet
    planning and execution refuse — in code, not by convention:
    the schedule resolves only from the record, and drill fee
    overrides cannot walk around the gate.
  - **budget enforced before every signature**: a tx is signed
    only if its fee is within its band max and validated +
    obligated spend + this fee ≤ the approved worst-case total
    (one cumulative SpendLedger per run, established from a
    history scan before the first signature). Under-priced txs
    escalate within the band — by immediate resubmission on
    `telINSUF_FEE_P`, or by fee-bump replacement when the node
    queues them instead;
  - **journal-before-submit**: every signed transaction is
    journaled (locally computed hash, sequence, fee) before it
    leaves the machine; unresolved entries from *any* plan on the
    wallet block new signing until they resolve against the
    ledger;
  - **per-transaction reconciliation by hash** with actual-fee
    accounting (failed and duplicate txs count); an executor lock
    serializes runs; policy signature, lock, balance and **live
    reserves** are re-checked before every batch;
  - **resume-by-scan** against provenance-valid, byte-exact chunks
    only (the ledger is the progress log), with a history-coverage
    check against the node's `complete_ledgers`;
  - **wallet purity**: paginated trustline scan + NFT check,
    fail-closed — anything held refuses mainnet runs;
  - optional `--encrypt` (scrypt + AES-256-GCM with manifest AAD,
    off by default) — see SECURITY.md for what encryption does
    *not* hide;
  - append-only audit log of hashes and totals.

```bash
bin/inscribe-run wallet-create --network xahau-testnet
bin/inscribe-plan model.npz --network xahau-testnet
bin/inscribe-approve <plan-hash>
bin/inscribe-run run <plan-hash>     # resume is the same command
```

## Two edition adaptations worth knowing

Forking the XRPL executor onto size-aware fees surfaced two places
where flat-fee assumptions broke; both are documented at the code
site and in the test suite:

- **Band multiplier 2×, not 1.25×.** A chunk's band max must absorb
  one full-price validated failure (fee charged, chunk not landed)
  plus the resubmission at base. At 1.25× a single tec failure
  bricks the plan; at XRPL's flat fees the sibling's 4× absorbed
  it without anyone noticing the assumption.
- **Rejected attempts are not phantom spend.** A `telINSUF_FEE_P`
  rejection is local and can never be charged; carrying those fees
  as extra budget pressure (free at 12-drop scale) made in-band
  escalation of a fully rejected batch mathematically impossible
  at Xahau fee scale. The pre-signature assertion itself —
  validated + obligated + this fee ≤ worst case — is unchanged.

## Why this is a companion, not a core feature

The XRPL Muse skill's signer enforces a *trading* policy: it rejects
memo-bearing transactions and transaction types outside its
allowlist by design, and signing never leaves that gate.
Inscription is the opposite shape — hundreds of memo transactions
from a dedicated, single-purpose wallet. Bolting it onto the core
would break the core's safety model, so it lives here as a
separate skill, per the standing rule that new features default
to separate companions that share the core's surface, not its
signer.

The honest consequence, stated plainly: **this companion signs
with its own wallet files.** That is only acceptable because the
wallets are dedicated, per-network, and hold nothing else. Never
point it at a wallet that matters.

## Measured foundations (2026-12-21)

- Memo ceiling 1,015 raw MemoData bytes (MemoType `M1`, no
  format), confirmed on Xahau testnet in the sibling's spike;
  954 data bytes per chunk after the 61-byte header.
- Xahau testnet clearing fees bisected live: 12 drops no memo,
  366 at 100 B, 3,511 at 1,015 B → schedule
  `ceil(30 + 3.6 × bytes)`; ≈ 4.1 XAH per MiB at schedule prices.
- Live Stage A proof (this repo): full plan → approve → run →
  fetch cycle MATCH; interrupt/resume drill MATCH; the run
  survived a real mid-run service restart via resume-by-scan.
  Receipts: `results-testnet/SUMMARY.json`.
- Node facts verified from live `server_info`: testnet NetworkID
  21338 (dev build), mainnet NetworkID 21337,
  `complete_ledgers 1–27994664`. Details: `docs/FEES.md`.
- Fee-queue behavior: an under-priced tx may be *queued* by the
  node rather than rejected — the executor replaces it at the
  same sequence with a higher in-band fee.

## HOL Guard

This companion adds **no** subcommands to the core XRPL Muse skill,
so the core's HOL Guard parity is untouched. If a future version
adds any core-skill surface, the parity check and companion HOL
update ship the same day, per the standing gate.

## Roadmap — the staged finale (`docs/INTERVIEW.md`)

1. **Probe** (built; runs only on its own authorization): measure
   the xahau-mainnet fee with one max-size memo transaction.
2. **Rehearsal:** the exact release plans, end-to-end on testnet.
3. **Mainnet self-inscription:** SKILL.md first, then the release
   bundle — each plan approved on its exact terms.
4. **Xahau Genesis Reconstruction Card** NFT.
5. PWALoader transport evaluation (state-based alternative) —
   shared roadmap item with the sibling.
