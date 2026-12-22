# Getting Started

## Install

```bash
git clone https://github.com/terramike/xahau-inscribe-skill
cd xahau-inscribe-skill
pip install xrpl-py cryptography
```

No build step. The write path is three programs in `bin/` over a
shared core (`src/inscribe_core.py`); the read-only CLI is
`src/xahau_inscribe.py`. State home is `~/.inscribe-xahau/`
(separate from the XRPL edition's `~/.inscribe/`).

## The write path: plan → approve → run

There is deliberately **no direct-submit command**. Every
inscription is a plan that a human approves by hash before
anything is signed. (The legacy `inscribe` command bypassed
per-plan approval and refuses, with a pointer to this flow.)

### 1. Create a wallet (once per network)

```bash
bin/inscribe-run wallet-create --network xahau-testnet
```

Creates a dedicated, single-purpose inscription wallet
(`~/.inscribe-xahau/wallet-<network>.json`, mode 0600). **The
seed is shown exactly once** — back it up then. Use a separate
wallet per network; never point the tool at a wallet that holds
anything else. Fund it with a small float sized for the job —
that float is the blast-radius control. (At release, the
maintainer ruled the mainnet inscription account is the *same*
account as the XRPL edition's — one wallet, both networks,
funded with 55 XAH.)

### 2. Build a plan

```bash
bin/inscribe-plan file.bin --network xahau-testnet
```

The plan binds the file's hash, the exact ordered chunk
payloads, a **fee band** (per-tx base + max, worst-case total —
on Xahau the band is derived from the size-aware schedule), the
network, and the wallet. It prints in full with its canonical
SHA-256 **plan hash**. Planning never touches the seed. Every
transaction the executor later signs carries the network's
NetworkID (21338 testnet / 21337 mainnet).

### 3. Approve the plan

```bash
bin/inscribe-approve <plan-hash>
```

Records the human's approval of that exact hash. Any deviation —
different file, more chunks, higher fee, different network or
wallet — is a different plan and needs a fresh approval.

### 4. Run

```bash
bin/inscribe-run run <plan-hash>
```

The executor signs and submits inside the approved bounds only:
budget is enforced *before* every signature, fees escalate only
within the band, and every transaction is reconciled by hash
with actual-fee accounting. Interrupted? Run the same command
again — **resume is by ledger scan**: only chunks missing from
the account's validated history are resubmitted, under the
original plan.

### Mainnet: two extra gates

Mainnet sits behind two independent gates in front of the same
flow. Both were passed at release, in order:

1. **Signed go-live.** The network lock lives in a policy
   envelope that takes effect only with a valid Ed25519
   signature from the human-held policy key. An unsigned policy
   can never authorize mainnet. (Release record: installed under
   `mike-policy-1`; the private key exists only in the
   maintainer's custody.)
2. **The fee probe.** The planner resolves mainnet's fee
   schedule only from a probe record written by the probe
   executor after a validated probe transaction — no record, no
   schedule, no mainnet plans. The probe is itself an approved
   plan: one max-size (1,015-byte) memo AccountSet. At release
   it charged **3,684 drops** (tx `BCA969F2…`), deriving
   **3.7 drops/byte** — the testnet schedule held on mainnet.
   A re-probe invalidates plans built on the old schedule.

```bash
bin/inscribe-run probe-plan            # build the probe plan (spends nothing)
bin/inscribe-approve <probe-hash>      # the human approves the probe spend
bin/inscribe-run probe-run <probe-hash>   # ONE max-size memo tx
```

Read [Security Model](Security-Model) before going live.

## The read path

Fetching needs a **trusted inscription identifier** — an
account scan alone never identifies an inscription. Reads need
no NetworkID; just the node.

```bash
python3 src/xahau_inscribe.py fetch rACCOUNT… rebuilt.bin \
    --network xahau-mainnet \
    --inscription-id <sha256>:<manifest_sha256>
python3 src/xahau_inscribe.py verify file.bin rebuilt.bin   # MATCH
```

Fetch is read-only and works on mainnet too. Chunks count only
from the origin account's own validated, successful AccountSet
transactions — foreign-account memos are ignored.

## Handy extras

```bash
python3 src/xahau_inscribe.py estimate file.bin   # tx count + size-aware fees — no writes
python3 src/xahau_inscribe.py chunk file.bin chunks/   # slice locally (XMDL/2) without inscribing
bin/inscribe-plan post.md --encrypt               # optional: scrypt + AES-256-GCM (off by default)
```

Encryption hides content, not existence: even encrypted, the
public manifest reveals the filename, the approximate size, and
the plaintext SHA-256. Never inscribe secrets in plaintext —
memos are public forever.

Next: [XMDL Format](XMDL-Format) · [Blog Kit](Blog-Kit)
