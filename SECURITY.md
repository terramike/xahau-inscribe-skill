# Security

## The shipped model (simple edition, from the start)

Stated plainly, per `docs/INTERVIEW.md`: the security model is
**cooperative**. The agent is trusted; the guardrails (per-plan
approval, fee band, policy caps, network lock) keep it honest and
bounded — they are not a vault against the agent itself. The real
blast-radius control is the dedicated inscription wallet holding a
small float: fund it for the job, top up per plan.

This edition was built simple from the start (Mike's ruling after
the XRPL lane's course correction): there is no hardened-edition
detour here. What was carried over from the sibling is
*correctness* machinery — the cumulative SpendLedger and the
submission journal — plus the signed-policy layer below, which
authorized mainnet at release: the go-live was installed as a
policy signed by the maintainer's human-held key
(`mike-policy-1`, the same key as the XRPL edition's release);
the private key exists only in the maintainer's custody.

## Mainnet's two locks

xahau-mainnet is behind **two independent gates**, and both are
code paths, not conventions:

1. **Signed go-live.** The network lock lives in a policy envelope
   that takes effect only with a valid Ed25519 signature from the
   human-held policy key (see below). An unsigned policy can never
   authorize mainnet. *At release (2026-12-21) the signed go-live
   was installed under `mike-policy-1` and the mainnet wallet —
   the shared inscription account
   `rMRAQq9hF5SizzQnTgf1TGHtCeppcZTX6i` — was funded by the
   maintainer; both locks were passed on the record, in order.*
2. **The probe record.** The planner and the executor resolve
   mainnet's fee schedule only from
   `~/.inscribe-xahau/probe-mainnet.json`, written by the probe
   executor after a validated probe transaction. No record → the
   schedule does not exist → planning and execution refuse. Drill
   fee overrides cannot bypass this: the gate is checked before
   the band is computed, on both paths. A re-probe invalidates
   plans built on the old schedule (their re-derived bands no
   longer match the approved ones).

The probe itself is a plan (`inscribe-probe/1`): built, approved
by hash, and executed under the same gates as any inscription —
signed lock, wallet purity, balance/reserve check,
journal-before-submit, escalation only inside its approved
ceiling. It spends at most the ceiling and only ever the fee
actually charged for its single transaction.

## The signed-policy layer: human-held key

The policy boundary, inherited from the sibling's v0.2.1
clearance build:

- **Policy key.** An Ed25519 keypair is generated once
  (`inscribe-run policy-keygen`); the **public** key is installed
  in `~/.inscribe-xahau/policy_key.json`, and the **private key is
  shown once and never stored on the agent machine** — it belongs
  in the human's password manager / on paper. The human signs
  with the offline helper (`tools/policy_sign.py`). Whoever holds
  that key is the only party who can authorize policy changes or
  go-live.
- **Signed policy.** `~/.inscribe-xahau/policy.json` is an
  envelope `{policy, signature, key_id}`. The executor verifies
  the signature on load and before every batch. An altered policy
  with an old signature is **refused outright**. An *unsigned*
  policy can never authorize mainnet, and when a policy key is
  installed its caps are clamped to the built-in defaults
  (unsigned can only tighten). The agent may *propose* policy
  changes (`policy-propose`); a proposal has no effect until the
  human signs it and it is installed
  (`policy-install --signature …`).
- **Go-live.** `inscribe-run live` emits the authorization
  proposal (lock → mainnet); only the human's signature installs
  it. Going live unlocks the network only: every mainnet
  inscription still needs its own per-plan approval, must fit the
  signed caps, and (here) needs the probe record.
  `inscribe-run read-only` relocks to testnet instantly (the safe
  direction needs no signature — an unsigned testnet policy can
  never authorize anything).
- **State-directory override.** `XAHAU_INSCRIBE_HOME` is honored
  only with `XAHAU_INSCRIBE_TEST_MODE=1` (isolated test
  environments), and test mode **hard-refuses all mainnet networks
  and non-test policy keys** — even under a validly signed mainnet
  lock.

Per-plan approval remains the cooperative assertion model:
`inscribe-approve` records the hash the human approved; the
human's word in chat is the approval. The policy key is the
technically enforced boundary; plan approval is the human one.

## Fees: the band is the approval

Plans state a per-tx fee **band** (base + max, from the measured
size-aware schedule) and a **worst-case total**; approving the
plan hash approves that worst case. The executor asserts *before
every signature* that the fee is within its band max and that
validated spent + obligated + this fee ≤ the worst-case total.
Escalation inside the band — on `telINSUF_FEE_P`, or by fee-bump
replacement when the node queues an under-priced transaction —
never exceeds the band; needing more halts the run for a fresh
plan. Fees are reconciled per transaction by hash, and resume
accounting uses **actual** validated fees (including failed and
duplicate transactions).

Fees are **never** priced from the fee RPC's `median_fee` — it
reads 5,000 drops on both Xahau networks while base fees read 10,
a polluted statistic (documented 2026-11-25, re-verified
2026-12-21). Measurements and the schedule derivation are in
`docs/FEES.md`.

Two executor adaptations this edition made to flat-fee
assumptions (rationale at the code sites and in SKILL.md): the
band multiplier is 2× so a full-price validated failure plus its
resubmission fits the approved worst case; and definitively
rejected (`telINSUF_FEE_P`) attempts — local rejections that can
never be charged — are released from the spend ledger rather than
carried as phantom pressure. The pre-signature assertion itself
is unchanged.

## Provenance

Resume and fetch accept a chunk only from a transaction that
originates from the inscription account, is an AccountSet, is
validated, and succeeded — and resume additionally requires the
chunk bytes to equal the approved plan's payload for that index.
A forged memo on an incoming payment from a foreign account is
invisible to both. Fetch requires a trusted inscription
identifier; an account scan alone never identifies an
inscription.

## Wallet rules

- **Dedicated, per-network wallets.** One seed per network
  (`wallet-xahau-testnet.json`, `wallet-xahau-mainnet.json`) —
  separate testnet/mainnet seeds close the cross-network replay
  exposure. An inscription wallet is single-purpose: it inscribes
  and holds nothing of value.
- Wallet files are JSON with a seed, must be mode **0600** (the
  tooling refuses otherwise), live in `~/.inscribe-xahau/`, and
  are never committed.
- **Seeds are displayed exactly once** — at `wallet-create`, for
  the operator's own backup — and never again: not logged (the
  audit log carries hashes/totals only), not committed, not pasted
  into chat, not present in any report. Only addresses and
  transaction hashes appear in reports.
- **Purity is enforced:** before a run, the executor scans the
  wallet's trustlines (paginated, fail-closed on RPC error) and
  NFT holdings. Any nonzero IOU balance or held NFT refuses a
  mainnet run and is reported on testnet runs.
- Every signed transaction carries the network's **NetworkID**
  (21338 / 21337, verified from live `server_info`); a transaction
  without it is not valid on Xahau, and the executor builds them
  in by construction.

## What inscription does and does not protect

- **Integrity: strong.** Every chunk carries its own SHA-256 and
  the manifest carries the whole file's; XMDL/2 additionally binds
  the canonical manifest hash into the inscription identity.
  Reassembly fails loudly on any corruption or missing chunk.
- **Confidentiality: none by default.** Memos are public. Anything
  inscribed is world-readable forever.
- **Encryption (`--encrypt`) hides content, not existence or
  identity.** Even with `--encrypt`, the public manifest
  permanently reveals the **filename, the approximate file size,
  and the plaintext SHA-256** — which identifies known or
  guessable files without decrypting anything. Ciphertext on a
  public ledger is also a permanent bet on that encryption.
  Inscribe accordingly. (The XMDL encryption AAD tag is shared
  with the XRPL edition on purpose: the format is one format
  across both editions.)
- **Availability: node-dependent.** Data lives in transaction
  history. Full-history nodes serve it; limited-history nodes
  return `lgrNotFound` for old ledgers. Xahau mainnet's public
  node currently reports full history from genesis — a node
  property, not a protocol guarantee. Resume refuses to trust a
  scan when the node's `complete_ledgers` cannot cover the
  inscription window.
- **Cost honesty:** testnet fee figures are measured (bisected
  live, 2026-12-21; schedule re-validated in the Stage A proof —
  full-size chunks charged exactly the schedule base). Xahau
  **mainnet** fee behavior is unverified until the probe runs;
  nothing in this repo quotes a mainnet fee.

## Relationship to the core XRPL Muse skill

This companion never calls the core skill's signer, and the
core's policy (which rejects memos by design) is untouched. No
core files are modified by anything in this repo, so the core's
HOL Guard parity is unaffected.
