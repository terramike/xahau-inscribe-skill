# Xahau fees — measured, not quoted

Xahau prices memo transactions **by size**. This is the single
biggest difference from XRPL (where the sibling tool's full-size
memo transactions cleared at a flat 10 drops all day). Everything
in this file is either measured by us or labeled as an unverified
observation. Nothing is priced from the fee RPC's `median_fee`:
that statistic reads **5,000 drops on both Xahau networks** while
base fees read 10 — the same polluted median documented on XRPL
on 2026-11-25. Never price from it.

## Measured: xahau-testnet (2026-12-21)

Bisected live against the public testnet node — the smallest fee
at which an AccountSet actually clears, by memo size:

| Memo size | Clearing fee |
|---|---|
| 0 (no memo) | 12 drops |
| 100 bytes | 366 drops |
| 1,015 bytes (max) | 3,511 drops |

The schedule the planner uses:

```
base(memo_bytes) = ceil(30 + 3.6 × memo_bytes) drops
```

At the max memo size that is 3,684 drops per chunk, so one MiB of
payload (1,100 chunks) costs ≈ **4.1 XAH in base fees** at the
schedule's price (3.9 XAH at the measured 3,511-drop threshold). The fee
band a human approves is base × 2 at the top (see the band note in
`src/inscribe_core.py`: the multiplier exists so one full-price
validated failure plus its resubmission fits the approved worst
case).

Caveats, plainly: one public testnet node, running a dev build
(`2026.10.16-tmp-dev`). These are that node's measured thresholds,
not a protocol promise.

## Verified live: both nodes (2026-12-21, this build)

Read from `server_info` while building this edition:

| | xahau-testnet | xahau-mainnet |
|---|---|---|
| Endpoint | `https://xahau-test.net/` | `https://xahau.network/` |
| NetworkID | **21338** | **21337** |
| Build | `2026.10.16-tmp-dev` | `2026.12.7-release+4453` |
| complete_ledgers | 13293254–15130420 | **1–27994664** |
| fee RPC base_fee | 10 drops | 10 drops |
| fee RPC median_fee | 5,000 (polluted — ignore) | 5,000 (polluted — ignore) |

Mainnet's public node reports full history from genesis, which
removes the history-depth caveat that memo inscription lives with
on XRPL. A node's reported range is a node property, not a
protocol guarantee — the tool still checks coverage before
trusting a scan.

## xahau-mainnet: the probe was the gate — measured 2026-12-21

Mainnet's fee schedule was **unmeasured until release day**, and
until it was, this tool refused to plan or execute any
xahau-mainnet inscription — not as a policy preference but as a
code path: the planner resolves the mainnet schedule only from a
probe record (`~/.inscribe-xahau/probe-mainnet.json`), and there
was no record until the probe ran. **It ran** (2026-12-21,
approved plan `312d6147…`): tx
`BCA969F224E5684FD55132BE0357B77C9C1B3EC40B3C3750C839490CC706DC9D`
charged **3,684 drops** for the max-size memo — the first bid,
accepted as-is. Derived schedule: **3.7 drops/byte**, intercept
30 — the testnet schedule held on mainnet. The release
inscriptions then ran under it (combined actual 354,243 drops
vs a 471,862 worst case; `results-release/SUMMARY.json`).

The probe (`inscribe-run probe-plan` → approve → `probe-run`) is
itself a plan: one AccountSet carrying a max-size 1,015-byte
XMDL-shaped memo, first bid at the testnet schedule's max-size
price (3,684 drops), escalating inside its approved ceiling (the
policy per-tx cap, 5,000 drops by default) until the node accepts
it. The record stores the fee **actually charged** (read back from
the validated transaction), the fee-RPC snapshot for context, and
the derived schedule: slope = charged fee ÷ memo size, rounded up
to 0.1 drops/byte; intercept held at the testnet model's 30 drops.
A re-probe replaces the record — and invalidates plans built on
the old schedule, whose re-derived bands no longer match.

## The native alternative (noted, not used)

Xahau's PWALoader amendment stores a document as a ledger object
in account state instead of transaction history. It is a different
transport with a different shape (one document per account,
web-page oriented). This tool's bet is the same as the sibling's:
XMDL memos are the portable, history-based format that works the
same way everywhere on the protocol family. A head-to-head
PWALoader evaluation remains a roadmap item in the sibling repo's
notes (`docs/XAHAU.md` there).
