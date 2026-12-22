# Security Model

## The Simple Edition model, from the start

This edition (v0.1.0) runs a **cooperative** security model —
and unlike the XRPL edition, it was built that way from day
one, on the maintainer's ruling after the sibling lane's course
correction. There is no hardened-edition detour here. The agent
is trusted; the guardrails keep it honest and bounded — they
are not a vault against the agent itself. Full text:
`SECURITY.md` in the repo.

The guardrails:

- **Per-plan approval.** Every inscription is a plan binding
  the file hash, chunk payloads, fee band, network, and wallet.
  A human approves the plan's hash once; the executor runs
  inside those bounds or halts.
- **Fee band.** A plan states a per-tx max and a worst-case
  total, derived from the measured size-aware schedule;
  approval binds the worst case. Budget is enforced *before*
  every signature, with a single cumulative expenditure ledger
  (the SpendLedger carried over from the sibling) — an approved
  plan cannot be overspent, including across resumes.
- **Journal-before-submit.** Every submission is journaled and
  reconciled wallet-wide, closing the crash-window
  double-submit class.
- **Dedicated wallet, small float.** The real blast-radius
  control. The inscription wallet is single-purpose and holds
  inscription funds only. (Release record: the maintainer
  funded the shared inscription account with 55 XAH; the whole
  release — probe plus both inscriptions — spent 357,927 drops
  of it.)

## Mainnet's two locks

xahau-mainnet sits behind **two independent gates**, both code
paths, not conventions:

1. **Signed go-live.** The network lock lives in a policy
   envelope that takes effect only with a valid Ed25519
   signature from the human-held policy key. An unsigned policy
   can never authorize mainnet. At release the go-live was
   installed under `mike-policy-1` — the same key as the XRPL
   edition's release; the private key exists only in the
   maintainer's custody, and every agent-side copy was deleted
   and verified gone after install.
2. **The probe record.** The planner and executor resolve
   mainnet's fee schedule only from
   `~/.inscribe-xahau/probe-mainnet.json`, written by the probe
   executor after a validated probe transaction. No record →
   the schedule does not exist → planning and execution refuse.
   The probe itself was an approved plan (one max-size memo tx,
   3,684 drops charged). A re-probe invalidates plans built on
   the old schedule.

Policy caps (max file size, per-tx fee cap, per-plan totals)
live in the same signed envelope; an unsigned policy can only
ever tighten toward testnet-shaped limits, never authorize
mainnet.

## The audit question, honestly

The XRPL edition's hardened claims were audited by an external
auditor (SOL) and returned HOLD twice; those audits stand on
the record in the sibling repo (`docs/audits/` there) and this
edition does not relitigate them. What this edition carried
over from that process is the *correctness* machinery the fix
rounds produced — fee-band architecture, provenance-bound
resume/fetch (foreign-account memos never count), the
cumulative spend ledger, and journal-before-submit — under the
cooperative model the maintainer chose for both editions. SOL
advises; the maintainer decides; the record shows both.

## Wallet rules (summary)

- One seed per network, in a 0600 file in
  `~/.inscribe-xahau/`; separate testnet/mainnet seeds.
- Seeds are displayed exactly once, at creation, for the
  operator's backup — never logged, never committed, never in a
  report.
- Wallet purity is checked before runs: an inscription wallet
  that holds IOUs or NFTs refuses mainnet runs.
- Never point this tool at a wallet that matters.

## What inscription does and does not protect

- **Integrity: strong.** Per-chunk SHA-256 in every header,
  the whole-file hash in the manifest, and (XMDL/2) the
  manifest hash bound into the inscription identity.
  Reassembly fails loudly on any corruption or missing chunk.
- **Confidentiality: none by default.** Memos are public;
  anything inscribed is world-readable forever. `--encrypt`
  hides content, not existence or identity — the manifest
  still reveals filename, approximate size, and the plaintext
  SHA-256.
- **Availability: node-dependent.** Data lives in transaction
  history; full-history nodes serve it, limited-history nodes
  cannot. Xahau mainnet's public node reports full history
  from genesis today — a node property, verified before
  trusting a scan, not a protocol promise.
