# Design interview — Xahau edition

Rulings by Mike Mingucci, 2026-12-21, recorded as given. These are
the terms this edition was built under; later rulings amend this
file, they don't silently replace it.

## Ruling 1 — Its own repo

The Xahau edition is **its own repository**
(`terramike/xahau-inscribe-skill`), not a mode of the XRPL tool.
Forked from xrpl-inscribe's simple edition (v0.2.2-simple). The
two editions link to each other as siblings and share the XMDL
chunk format; neither depends on the other to run.

## Ruling 2 — Simple from the start

The release model is the **simple edition** model from day one:
cooperative guardrails, per-plan approval, a dedicated wallet
holding a small float as the real blast-radius control. No
hardened-edition detour — the XRPL lane's course correction
("we want a tool that simply and easily inscribes, we're not
selling it to the NSA") applies here in full. Carried over from
the simple edition because they are correctness, not hardening:
the SpendLedger (one cumulative expenditure figure per run,
asserted before every signature) and the submission journal
(journal-before-submit with wallet-wide reconciliation).

## Ruling 3 — The finale mirrors the XRPL release

Staged, each stage on its own authorization:

1. **Stage A (this build):** the tool, testnet-proven. No mainnet
   transactions of any kind.
2. **The probe:** one max-size memo transaction on xahau-mainnet
   measuring the actual fee charged — itself a per-plan-approved
   spend — from which the mainnet fee schedule derives.
3. **Rehearsal:** the exact release plans run end-to-end on
   xahau-testnet.
4. **Mainnet self-inscription:** the tool inscribes itself on
   xahau-mainnet (SKILL.md first, then the release bundle), each
   plan approved on its exact terms.
5. **A Xahau Genesis Reconstruction Card NFT**, mirroring the
   XRPL card: scan it, rebuild the tool from the ledger alone.

Nothing in an earlier stage authorizes a later one.

## Standing constraints (carried from the XRPL lane)

- Per-plan approval: the agent builds a plan (file, hash, chunks,
  fee band, worst-case total, network, wallet); the human approves
  the plan hash once; the agent executes inside those bounds or
  halts.
- Policy caps live in a policy file the agent can never raise;
  mainnet additionally requires a signed go-live under the
  human-held policy key.
- Dedicated wallets only, one per network, seeds in 0600 files,
  inscription funds only.
- Resume is by ledger scan: the ledger is the progress log; only
  missing chunks are resubmitted, under the original plan.
- Encryption (`--encrypt`) is an optional flag, off by default,
  not a headline. Memos are public; never inscribe secrets in
  plaintext.
- Fees are never priced from the fee RPC's `median_fee`.
