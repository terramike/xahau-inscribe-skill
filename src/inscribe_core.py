"""inscribe_core — shared core for the Xahau edition's autopilot
programs (inscribe-plan / inscribe-approve / inscribe-run).

xahau-inscribe 0.1.0 — forked from xrpl-inscribe 0.2.2-simple
(the simple edition; see docs/INTERVIEW.md for the rulings this
edition was built under). Xahau networks only; every signed
transaction carries the network's NetworkID. Carried over from the
simple edition, unchanged in shape:
  - fee-BAND plans (inscribe-plan/2): per-tx base + max, worst-case
    total; approval binds the worst case; the cumulative budget is
    enforced BEFORE every signature (H-01)
  - plans commit to the exact ordered memo payloads (chunk hashes);
    strict plan schema validation at execution
  - provenance: resume/fetch accept chunks only from the inscription
    wallet's own validated tesSUCCESS AccountSet txs, compared
    byte-for-byte against the approved payloads (H-02)
  - signed policy + signed go-live authorization under a human-held
    Ed25519 policy key; XAHAU_INSCRIBE_HOME honored only in test
    mode, which hard-refuses mainnet (H-03)
  - one wallet per network; per-tx reconciliation by hash with
    actual-fee accounting; executor lock; per-batch policy/balance/
    reserve rechecks; live reserve math
  - SpendLedger (H-01.1) + journal-before-submit (H-04): the two
    correctness fixes the simple edition cherry-picked
  - encryption: plaintext hash verified before re-encryption,
    manifest metadata bound as GCM AAD, KDF params validated
  - wallet purity with paginated trustlines, fail-closed RPC,
    NFT check

Xahau-specific:
  - fees are SIZE-AWARE on every network (docs/FEES.md). The
    testnet schedule is the measured one; the MAINNET schedule is
    derived from a probe record (~/.inscribe-xahau/probe-mainnet.json)
    written by the probe executor — planning or running a mainnet
    plan without a probe record is refused, never guessed.
  - the probe (inscribe-probe/1) is itself a plan: built, approved,
    and executed under the same gates as any inscription plan. It
    spends real XAH (one max-size memo tx, escalating inside its
    approved ceiling) and records the fee actually charged.

State home: ~/.inscribe-xahau/ — the XAHAU_INSCRIBE_HOME override
exists ONLY for isolated test environments
(XAHAU_INSCRIBE_TEST_MODE=1) and test mode hard-refuses all
mainnet networks and non-test policy keys.
"""
import hashlib, json, math, os, sys, threading, time, uuid
from datetime import datetime, timezone
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from xahau_inscribe import (build_chunks_v2, unpack_chunk, collect_chunks,
                           validated_fees_for_model, validate_manifest,
                           canonical_json, manifest_sha256, inscription_id,
                           tx_parts, CHUNK_DATA, HEADER_LEN, pack_chunk,
                           MAX_MEMODATA_RAW)

# ------------------------------------------------------------------ state
def test_mode():
    return os.environ.get("XAHAU_INSCRIBE_TEST_MODE") == "1"

def home():
    h = os.environ.get("XAHAU_INSCRIBE_HOME")
    if h:
        if not test_mode():
            raise Halt("XAHAU_INSCRIBE_HOME override is honored only with "
                       "XAHAU_INSCRIBE_TEST_MODE=1 (isolated test "
                       "environments only — audit H-03)")
        return h
    return os.path.join(os.path.expanduser("~"), ".inscribe-xahau")

def _path(*parts):
    p = os.path.join(home(), *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p

def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

DEFAULT_POLICY = {"max_file_bytes": 26214400,
                  "fee_cap_drops": {"xahau": 5000},
                  "plan_total_cap": {"XAH": "100"},
                  "network_lock": "testnet"}

# NetworkIDs verified from live server_info on both nodes,
# 2026-12-21: testnet 21338 (build 2026.10.16-tmp-dev,
# complete_ledgers 13293254-15130420 at check time), mainnet 21337
# (build 2026.12.7-release+4453, complete_ledgers 1-27994664 —
# full history from genesis). See docs/FEES.md.
NETWORKS = {
    "xahau-testnet":  {"url": "https://xahau-test.net/",
                       "network_id": 21338, "family": "xahau", "asset": "XAH",
                       "mainnet": False, "faucet": "https://xahau-test.net/accounts"},
    "xahau-mainnet":  {"url": "https://xahau.network/",
                       "network_id": 21337, "family": "xahau", "asset": "XAH",
                       "mainnet": True, "faucet": None},
}
BATCH_SIZE = 50
WORKERS = 16
MAX_ROUNDS = 4
LEDGER_WINDOW = 200          # LastLedgerSequence = current + this
RECONCILE_TIMEOUT_S = 150

class Halt(Exception):
    """Any condition that must stop a run/plan cleanly."""

# ------------------------------------------------------------------ audit
def audit(event, **fields):
    rec = {"ts": _now(), "event": event}
    rec.update(fields)
    with open(_path("audit.log"), "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")

# ------------------------------------------------------------- policy key
def policy_key_path():
    return _path("policy_key.json")

def load_policy_key():
    """The installed policy PUBLIC key record, or None. Test-mode homes
    may only carry test keys; production homes refuse test keys (H-03)."""
    p = policy_key_path()
    if not os.path.exists(p):
        return None
    rec = json.load(open(p))
    kid = rec.get("key_id", "")
    if test_mode() and not kid.startswith("test-"):
        raise Halt(f"policy key '{kid}' is not a test key — test mode "
                   f"refuses production policy keys")
    if not test_mode() and kid.startswith("test-"):
        raise Halt(f"policy key '{kid}' is a TEST key — refused outside "
                   f"test mode")
    return rec

def generate_policy_key(key_id):
    """Generate an Ed25519 policy keypair. Returns (public_record,
    private_key_hex). The private key is shown ONCE by the caller and
    never stored on this machine."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey)
    from cryptography.hazmat.primitives import serialization
    if os.path.exists(policy_key_path()):
        raise Halt("a policy key is already installed in this home — refusing to overwrite")
    if test_mode() and not key_id.startswith("test-"):
        raise Halt("test mode policy keys must use a 'test-' key_id")
    if not test_mode() and key_id.startswith("test-"):
        raise Halt("test keys are refused outside test mode")
    sk = Ed25519PrivateKey.generate()
    pub = sk.public_key().public_bytes(serialization.Encoding.Raw,
                                       serialization.PublicFormat.Raw)
    rec = {"key_id": key_id, "alg": "ed25519", "public_key_hex": pub.hex(),
           "installed_at": _now()}
    with open(policy_key_path(), "w") as f:
        json.dump(rec, f, indent=2)
    priv = sk.private_bytes(serialization.Encoding.Raw,
                            serialization.PrivateFormat.Raw,
                            serialization.NoEncryption())
    audit("policy_key_installed", key_id=key_id)
    return rec, priv.hex()

def _ed25519_verify(pub_hex, msg, sig_hex):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey)
    from cryptography.exceptions import InvalidSignature
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(
            bytes.fromhex(sig_hex), msg)
        return True
    except (InvalidSignature, ValueError):
        return False

def sign_policy_payload(private_key_hex, policy):
    """Sign a policy dict's canonical form. Used by tests/drills with
    throwaway keys; Mike signs with the offline helper (tools/)."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey)
    sk = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_key_hex))
    return sk.sign(canonical_json(policy)).hex()

# ------------------------------------------------------------------ policy
def _policy_path():
    return _path("policy.json")

def load_policy_envelope():
    """Raw on-disk policy envelope. Accepts the legacy v0.2 plain-dict
    file (treated as an unsigned policy)."""
    p = _policy_path()
    if not os.path.exists(p):
        save_policy_envelope(json.loads(json.dumps(DEFAULT_POLICY)))
        return {"policy": json.loads(json.dumps(DEFAULT_POLICY)),
                "signature": None, "key_id": None}
    raw = json.load(open(p))
    if "policy" in raw:      # envelope form
        return {"policy": raw["policy"], "signature": raw.get("signature"),
                "key_id": raw.get("key_id")}
    return {"policy": raw, "signature": None, "key_id": None}  # legacy v0.2

def save_policy_envelope(policy, signature=None, key_id=None):
    p = _policy_path()
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"policy": policy, "signature": signature,
                   "key_id": key_id}, f, indent=2, sort_keys=True)
    os.replace(tmp, p)

def _clamp_caps(policy):
    """An UNSIGNED policy under an installed policy key can only tighten
    caps relative to the built-in defaults — never loosen them."""
    pol = json.loads(json.dumps(policy))
    d = DEFAULT_POLICY
    pol["max_file_bytes"] = min(int(pol["max_file_bytes"]), d["max_file_bytes"])
    for fam in d["fee_cap_drops"]:
        pol["fee_cap_drops"][fam] = min(int(pol["fee_cap_drops"][fam]),
                                        d["fee_cap_drops"][fam])
    for asset in d["plan_total_cap"]:
        if Decimal(str(pol["plan_total_cap"][asset])) > Decimal(d["plan_total_cap"][asset]):
            pol["plan_total_cap"][asset] = d["plan_total_cap"][asset]
    return pol

def effective_policy():
    """Load policy and enforce the trust boundary (H-03). Returns
    (policy_dict, info). Rules:
      - a signature, when present, must verify against the installed
        policy key — invalid signature = refuse everything;
      - network_lock == 'mainnet' is honored ONLY under a valid
        signature from the installed key;
      - unsigned policy + installed key: caps clamped to defaults;
      - unsigned policy + no key: legacy mode (testnet only)."""
    env = load_policy_envelope()
    policy = env["policy"]
    key = load_policy_key()
    if env["signature"]:
        if key is None:
            if policy.get("network_lock") == "mainnet":
                raise Halt("policy carries a signature and a mainnet lock, "
                           "but no policy key is installed to verify it — refusing")
            return policy, {"signed": False, "unverifiable_signature": True}
        if env["key_id"] != key["key_id"]:
            raise Halt(f"policy was signed by key '{env['key_id']}' but the "
                       f"installed policy key is '{key['key_id']}' — refusing")
        if not _ed25519_verify(key["public_key_hex"], canonical_json(policy),
                                env["signature"]):
            raise Halt("POLICY SIGNATURE INVALID — the policy file was "
                       "altered after signing; refusing everything")
        return policy, {"signed": True, "key_id": key["key_id"]}
    # unsigned policy
    if policy.get("network_lock") == "mainnet":
        raise Halt("policy claims a mainnet lock WITHOUT a policy-key "
                   "signature — mainnet authorization requires Mike's "
                   "signature (H-03); refusing")
    if key is not None:
        return _clamp_caps(policy), {"signed": False, "clamped": True}
    return policy, {"signed": False, "legacy": True}

def load_policy():
    return effective_policy()[0]

def propose_policy(new_policy):
    """Write a pending policy proposal (agent may propose; only Mike's
    signature makes it effective). Returns (proposal_path, hash)."""
    pp = _path("policy.proposal.json")
    with open(pp, "w") as f:
        json.dump({"policy": new_policy}, f, indent=2, sort_keys=True)
    h = hashlib.sha256(canonical_json(new_policy)).hexdigest()
    audit("policy_proposed", proposal_hash=h,
          network_lock=new_policy.get("network_lock"))
    return pp, h

def install_proposal(signature_hex):
    """Verify Mike's signature over the pending proposal and install it
    as the policy. This is the ONLY path that can make a mainnet lock
    or raised caps effective."""
    key = load_policy_key()
    if key is None:
        raise Halt("no policy key installed — a signed policy cannot be "
                   "verified; run the policy-key ceremony first")
    pp = _path("policy.proposal.json")
    if not os.path.exists(pp):
        raise Halt("no pending policy proposal — run policy-propose / live first")
    new_policy = json.load(open(pp))["policy"]
    if not _ed25519_verify(key["public_key_hex"], canonical_json(new_policy),
                            signature_hex):
        raise Halt("signature does not verify against the installed policy "
                   "key for this proposal — NOT installed")
    save_policy_envelope(new_policy, signature=signature_hex,
                         key_id=key["key_id"])
    os.remove(pp)
    audit("policy_installed", key_id=key["key_id"],
          network_lock=new_policy.get("network_lock"))
    return new_policy

def relock():
    """Instant relock to testnet (safe direction — no signature needed;
    an unsigned testnet policy can never authorize mainnet)."""
    env = load_policy_envelope()
    policy = env["policy"]
    policy["network_lock"] = "testnet"
    save_policy_envelope(policy)   # signature dropped: lock is testnet
    audit("network_read_only")
    return policy

def check_network_allowed(network, policy):
    if network not in NETWORKS:
        raise Halt(f"unknown network: {network}")
    if test_mode() and NETWORKS[network]["mainnet"]:
        raise Halt(f"TEST MODE: mainnet network {network} is hard-refused")
    if NETWORKS[network]["mainnet"] and policy.get("network_lock") != "mainnet":
        raise Halt(f"network {network} is MAINNET and the network lock is "
                   f"'{policy.get('network_lock')}' — a signed go-live "
                   f"authorization is required before mainnet work")

# ------------------------------------------------------------------ wallet
def wallet_path(network):
    return _path(f"wallet-{network}.json")

def wallet_address(network):
    p = wallet_path(network)
    if not os.path.exists(p):
        raise Halt(f"no wallet for {network} — run "
                   f"`inscribe-run wallet-create --network {network}` first")
    return json.load(open(p))["address"]

def create_wallet(network):
    if test_mode() and NETWORKS[network]["mainnet"]:
        raise Halt("TEST MODE: mainnet wallet creation is refused")
    p = wallet_path(network)
    if os.path.exists(p):
        raise Halt(f"wallet for {network} already exists at {p} — refusing to overwrite")
    from xrpl.wallet import Wallet
    w = Wallet.create()
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"address": w.classic_address, "seed": w.seed,
                   "network": network, "created_at": _now(),
                   "purpose": "xahau-inscribe dedicated wallet"}, f)
    os.chmod(p, 0o600)
    audit("wallet_created", network=network, address=w.classic_address)
    return w

def load_wallet(network):
    p = wallet_path(network)
    if not os.path.exists(p):
        raise Halt(f"no wallet for {network} — run "
                   f"`inscribe-run wallet-create --network {network}` first")
    mode = oct(os.stat(p).st_mode)[-3:]
    if mode != "600":
        raise Halt(f"wallet file mode is {mode}, must be 600 — refusing to load seed")
    from xrpl.wallet import Wallet
    d = json.load(open(p))
    w = Wallet.from_seed(d["seed"])
    if w.classic_address != d["address"]:
        raise Halt("wallet seed does not derive the stored address — refusing")
    return w

# ------------------------------------------------------------------ fees
# Xahau fees are SIZE-AWARE (docs/FEES.md): the clearing fee for a
# memo transaction grows with the memo size. The schedule model is
#     base(memo_bytes) = ceil(intercept + per_byte x memo_bytes)
# with the band max at base x 1.25, bounded by the policy per-tx cap.
# The fee RPC's median_fee is NEVER used (5000 on both networks — a
# polluted statistic, documented 2026-11-25 and re-verified
# 2026-12-21).
#
# Schedule parameters come from MEASUREMENT, per network:
#   xahau-testnet: intercept 30, per_byte 3.6 — bisected live on the
#     public testnet node 2026-12-21 (thresholds: 12 drops no memo,
#     366 @ 100 B, 3,511 @ 1,015 B).
#   xahau-mainnet: derived from the probe record written by the
#     probe executor (probe-mainnet.json in the state home). No
#     record -> no schedule -> planning and execution REFUSE.
#
# Band max = base x 2 (this edition; the sibling's Xahau band used
# 1.25x). The multiplier is not headroom for greed: it is the
# minimum that keeps resume-by-scan meaningful under size-aware
# fees — one full-price VALIDATED FAILURE (tec: fee charged, chunk
# not landed) plus the resubmission at base must fit inside the
# approved worst case, exactly what the XRPL edition's 4x band
# absorbed at flat fees. At 1.25x a single tec failure bricks the
# plan (burned fee + resubmission > chunk max, and the cumulative
# ledger correctly refuses to sign).
TESTNET_SCHEDULE = {"intercept": 30, "per_byte": 3.6,
                    "source": "measured-xahau-testnet-2026-12-21"}

def probe_record_path():
    return _path("probe-mainnet.json")

def load_probe_record():
    """The xahau-mainnet probe record, or None. Written ONLY by the
    probe executor after a validated probe transaction."""
    p = probe_record_path()
    if not os.path.exists(p):
        return None
    return json.load(open(p))

def fee_schedule(network):
    """Resolve the measured fee schedule for a network. Mainnet
    resolves ONLY from the probe record — this is the single gate
    that keeps unmeasured mainnet pricing out of every plan and
    every run (the planner calls it via fee_band_compute; the
    executor re-derives the band through the same path)."""
    if network == "xahau-testnet":
        return dict(TESTNET_SCHEDULE)
    if network == "xahau-mainnet":
        rec = load_probe_record()
        if rec is None:
            raise Halt("xahau-mainnet has no probe record "
                       "(probe-mainnet.json) — its fee schedule is "
                       "unmeasured, and this tool does not guess fees. "
                       "Run the probe first: inscribe-run probe-plan, "
                       "approve the probe plan hash, inscribe-run "
                       "probe-run <hash>")
        d = rec.get("derived") or {}
        if not _is_int(d.get("intercept")) \
                or not isinstance(d.get("per_byte"), (int, float)):
            raise Halt("probe record exists but its derived schedule is "
                       "malformed — refusing to price mainnet work")
        return {"intercept": int(d["intercept"]),
                "per_byte": float(d["per_byte"]),
                "source": f"probe:{rec.get('tx_hash', '?')[:16]}…"}
    raise Halt(f"unknown network: {network}")

def fee_band_compute(network, cap_drops, memo_lengths,
                     base_override=None, max_override=None):
    """The fee band for a set of memo payloads (fee-band ruling
    carried from the simple edition): per-tx base from the measured
    size-aware schedule, band max = base x 2 (see the edition note
    above), both bounded by the policy per-tx cap; approval binds
    the worst-case total and the budget is enforced BEFORE every
    signature. Overrides exist for drills and are recorded verbatim
    in the plan."""
    sched = None
    if base_override is None:
        sched = fee_schedule(network)   # mainnet: probe gate lives here
    bases = []
    for ln in memo_lengths:
        if base_override is not None:
            b = int(base_override)
        else:
            b = math.ceil(sched["intercept"] + sched["per_byte"] * ln)
        if b > cap_drops:
            raise Halt(f"fee schedule requires {b} drops for a {ln}-byte memo "
                       f"but the policy cap is {cap_drops} drops — refusing "
                       f"rather than guessing")
        bases.append(b)
    maxes = []
    for b in bases:
        if max_override is not None:
            m = int(max_override)
        else:
            m = min(cap_drops, math.ceil(b * 2))
        if m > cap_drops:
            raise Halt(f"band max {m} drops exceeds the policy fee cap "
                       f"{cap_drops} drops")
        maxes.append(m)
    return {"model": "size-aware",
            "base_drops": None,
            "per_byte": None if sched is None else sched["per_byte"],
            "intercept_drops": None if sched is None else sched["intercept"],
            "schedule_source": "override" if sched is None else sched["source"],
            "base_override": base_override, "max_override": max_override,
            "cap_drops": int(cap_drops),
            "per_chunk_base_fees": bases, "per_chunk_max_fees": maxes,
            "band_max_drops": max(maxes) if maxes else 0,
            "worst_case_total_drops": sum(maxes)}

def fee_band_for(network, policy, memo_lengths, **kw):
    fam = NETWORKS[network]["family"]
    return fee_band_compute(network, int(policy["fee_cap_drops"][fam]),
                            memo_lengths, **kw)

# ------------------------------------------------------------------ encryption
SCRYPT = {"n": 2 ** 17, "r": 8, "p": 1, "dklen": 32}
ACCEPTED_KDF = {"name": "scrypt", "n": SCRYPT["n"], "r": SCRYPT["r"],
                "p": SCRYPT["p"], "dklen": SCRYPT["dklen"]}

def _derive_key(passphrase, salt, kdf=SCRYPT):
    return hashlib.scrypt(passphrase.encode(), salt=salt,
                          n=kdf["n"], r=kdf["r"], p=kdf["p"],
                          dklen=kdf["dklen"], maxmem=1024 * 1024 * 1024)

def _enc_aad(fmt, enc):
    """Canonical associated data binding the manifest's encryption
    metadata into the GCM tag (audit §4.2)."""
    return canonical_json({"aad": "xrpl-inscribe-enc/1", "format": fmt,
                           "kdf": enc["kdf"], "salt": enc["salt"],
                           "nonce": enc["nonce"],
                           "plaintext_sha256": enc["plaintext_sha256"]})

def encrypt_inscription(blob, passphrase, salt=None, nonce=None):
    """Encrypt a whole file for an XMDL/2 inscription. Returns
    (ciphertext, enc_info-for-manifest). Deterministic when salt and
    nonce are supplied (executor re-derivation) — callers MUST have
    verified the plaintext hash first (audit §4.1)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt = salt or os.urandom(16)
    nonce = nonce or os.urandom(12)
    enc = {"encrypted": True, "kdf": dict(ACCEPTED_KDF),
           "salt": salt.hex(), "nonce": nonce.hex(),
           "plaintext_sha256": hashlib.sha256(blob).hexdigest()}
    ct = AESGCM(_derive_key(passphrase, salt)).encrypt(
        nonce, blob, _enc_aad("XMDL/2", enc))
    return ct, enc

def decrypt_inscription(ct, manifest, passphrase):
    """Decrypt an inscription blob using its manifest. Validates the
    declared KDF parameters against the accepted set BEFORE deriving
    (audit §4.2), authenticates manifest metadata via AAD (XMDL/2),
    and verifies the plaintext hash. XMDL/1 inscriptions (v0.2) used
    no AAD and remain decryptable."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    kdf = manifest.get("kdf")
    if kdf != ACCEPTED_KDF:
        raise Halt(f"manifest declares KDF parameters outside the accepted "
                   f"set ({kdf!r}) — refusing to derive a key")
    salt = bytes.fromhex(manifest["salt"]); nonce = bytes.fromhex(manifest["nonce"])
    if len(salt) != 16 or len(nonce) != 12:
        raise Halt("manifest salt/nonce have unexpected lengths — refusing")
    fmt = manifest.get("format")
    aad = None if fmt == "XMDL/1" else _enc_aad(fmt, manifest)
    key = _derive_key(passphrase, salt, kdf)
    blob = AESGCM(key).decrypt(nonce, ct, aad)  # raises on wrong passphrase/tamper
    if hashlib.sha256(blob).hexdigest() != manifest["plaintext_sha256"]:
        raise Halt("decrypted plaintext hash does not match manifest plaintext_sha256")
    return blob

def get_passphrase():
    pw = os.environ.get("XAHAU_INSCRIBE_PASSPHRASE")
    if pw:
        return pw
    import getpass
    return getpass.getpass("Inscription passphrase: ")

# ------------------------------------------------------------------ plans
def canonical(obj):
    return canonical_json(obj)

def plan_hash(plan):
    return hashlib.sha256(canonical_json(plan)).hexdigest()

def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)

def validate_plan_schema(plan):
    """Strict schema validation of an inscribe-plan/2 (audit §2):
    exact field types, integer-denominated fees, internal consistency
    of the fee band and payload binding."""
    def bad(msg):
        raise Halt(f"plan schema invalid: {msg}")
    if not isinstance(plan, dict):
        bad("plan is not an object")
    if plan.get("format") != "inscribe-plan/2":
        bad(f"format is {plan.get('format')!r}, expected 'inscribe-plan/2' "
            f"(legacy v0.2 plans must be rebuilt)")
    for k in ("file", "file_path", "network", "wallet", "created_at"):
        if not isinstance(plan.get(k), str) or not plan[k]:
            bad(f"{k} must be a non-empty string")
    if plan["network"] not in NETWORKS:
        bad(f"unknown network {plan['network']!r}")
    for k in ("file_sha256", "plaintext_sha256", "manifest_sha256"):
        v = plan.get(k)
        if not isinstance(v, str) or len(v) != 64:
            bad(f"{k} must be 64 hex chars")
        try:
            bytes.fromhex(v)
        except ValueError:
            bad(f"{k} is not hex")
    if plan.get("inscription_id") != f"{plan['file_sha256']}:{plan['manifest_sha256']}":
        bad("inscription_id does not match file_sha256:manifest_sha256")
    for k in ("size_bytes", "inscribed_size_bytes", "total_chunks"):
        if not _is_int(plan.get(k)) or plan[k] < 0:
            bad(f"{k} must be a non-negative integer")
    if plan["total_chunks"] < 1:
        bad("total_chunks must be >= 1")
    if plan["chunk_data_bytes"] != CHUNK_DATA:
        bad("chunk_data_bytes mismatch")
    if not isinstance(plan.get("encrypted"), bool):
        bad("encrypted must be a boolean")
    if plan["encrypted"] and not isinstance(plan.get("enc"), dict):
        bad("encrypted plan must carry enc metadata")
    if not plan["encrypted"] and plan.get("enc") is not None:
        bad("unencrypted plan must have enc = null")
    if not isinstance(plan.get("description", ""), str):
        bad("description must be a string")
    ch = plan.get("chunk_hashes")
    if not isinstance(ch, list) or len(ch) != plan["total_chunks"]:
        bad("chunk_hashes must list exactly total_chunks payload hashes")
    for x in ch:
        if not isinstance(x, str) or len(x) != 64:
            bad("chunk_hashes entries must be 64 hex chars")
    band = plan.get("fee_band")
    if not isinstance(band, dict):
        bad("fee_band missing")
    for k in ("per_chunk_base_fees", "per_chunk_max_fees"):
        v = band.get(k)
        if not isinstance(v, list) or len(v) != plan["total_chunks"]:
            bad(f"fee_band.{k} must list exactly total_chunks integers")
        if any(not _is_int(x) or x < 0 for x in v):
            bad(f"fee_band.{k} must be non-negative integers (drops)")
    if not _is_int(band.get("band_max_drops")) \
            or band["band_max_drops"] != max(band["per_chunk_max_fees"]):
        bad("fee_band.band_max_drops inconsistent with per_chunk_max_fees")
    if not _is_int(band.get("cap_drops")) or band["cap_drops"] < band["band_max_drops"]:
        bad("fee_band.cap_drops inconsistent")
    if any(m > band["cap_drops"] for m in band["per_chunk_max_fees"]):
        bad("a per-chunk band max exceeds fee_band.cap_drops")
    if not _is_int(plan.get("worst_case_total_drops")) \
            or plan["worst_case_total_drops"] != sum(band["per_chunk_max_fees"]):
        bad("worst_case_total_drops != sum(per_chunk_max_fees)")
    if not _is_int(plan.get("created_ledger_seq")):
        bad("created_ledger_seq must be an integer (H-04: the planner "
            "records the ledger sequence at plan creation — history "
            "coverage checks and journal expiry proofs depend on it; "
            "plans without it are refused)")
    return plan

def prepare_blob(file_bytes, encrypt, passphrase=None):
    """Return (blob_to_inscribe, manifest_extra, plaintext_sha256)."""
    pt_hash = hashlib.sha256(file_bytes).hexdigest()
    if encrypt:
        if not passphrase:
            raise Halt("--encrypt requires a passphrase (XAHAU_INSCRIBE_PASSPHRASE or prompt)")
        ct, info = encrypt_inscription(file_bytes, passphrase)
        return ct, info, pt_hash
    return file_bytes, {}, pt_hash

def build_plan(file_path, network, policy, encrypt=False, passphrase=None,
               description="", fee_base_override=None, fee_max_override=None,
               created_ledger_seq=None):
    if created_ledger_seq is None:
        raise Halt("plans must record created_ledger_seq — the planner "
                   "reads the current validated ledger sequence from the "
                   "network at plan time (H-04); refusing to plan blind")
    check_network_allowed(network, policy)
    # xahau-mainnet pricing gate: the schedule resolves ONLY from
    # the probe record (fee_schedule raises without one). Checked
    # explicitly here — not only inside fee_band_compute — so the
    # drill fee overrides cannot walk around it: no probe record,
    # no mainnet plan, whatever the overrides say.
    if NETWORKS[network]["mainnet"]:
        fee_schedule(network)
    file_path = os.path.abspath(file_path)
    if not os.path.exists(file_path):
        raise Halt(f"file not found: {file_path}")
    raw = open(file_path, "rb").read()          # read ONCE; enforce on these bytes
    size = len(raw)
    if size > int(policy["max_file_bytes"]):
        raise Halt(f"file is {size} bytes, policy max_file_bytes is "
                   f"{policy['max_file_bytes']} — plan refused")
    addr = wallet_address(network)
    blob, extra, pt_hash = prepare_blob(raw, encrypt, passphrase)
    payloads, manifest = build_chunks_v2(blob, os.path.basename(file_path),
                                         description, extra=extra)
    band = fee_band_for(network, policy, [len(p) for p in payloads],
                        base_override=fee_base_override,
                        max_override=fee_max_override)
    asset = NETWORKS[network]["asset"]
    plan_cap_drops = int(Decimal(str(policy["plan_total_cap"][asset])) * 1_000_000)
    if band["band_max_drops"] > int(policy["fee_cap_drops"][NETWORKS[network]["family"]]):
        raise Halt("band max exceeds the policy per-tx fee cap — plan refused")
    if band["worst_case_total_drops"] > plan_cap_drops:
        raise Halt(f"plan worst-case total {band['worst_case_total_drops']} drops "
                   f"exceeds policy plan_total_cap {policy['plan_total_cap'][asset]} "
                   f"{asset} ({plan_cap_drops} drops) — plan refused")
    plan = {"format": "inscribe-plan/2",
            "file": os.path.basename(file_path), "file_path": file_path,
            "file_sha256": manifest["sha256"],
            "plaintext_sha256": pt_hash,
            "size_bytes": size,
            "inscribed_size_bytes": len(blob),
            "encrypted": bool(encrypt),
            "enc": extra if encrypt else None,
            "description": description,
            "network": network, "wallet": addr,
            "chunk_data_bytes": CHUNK_DATA, "total_chunks": len(payloads),
            "chunk_hashes": [hashlib.sha256(p).hexdigest() for p in payloads],
            "manifest_sha256": manifest["manifest_sha256"],
            "inscription_id": inscription_id(manifest),
            "fee_band": band,
            "worst_case_total_drops": band["worst_case_total_drops"],
            "created_ledger_seq": created_ledger_seq,
            "created_at": _now()}
    validate_plan_schema(plan)
    h = plan_hash(plan)
    env = {"plan": plan, "plan_hash": h}
    with open(_path("plans", h + ".json"), "w") as f:
        json.dump(env, f, indent=2)
    audit("plan_created", plan_hash=h, network=network,
          total_chunks=len(payloads),
          worst_case_total_drops=band["worst_case_total_drops"],
          file_sha256=plan["file_sha256"])
    return env

def load_plan(h):
    p = _path("plans", h + ".json")
    if not os.path.exists(p):
        raise Halt(f"no such plan: {h}")
    env = json.load(open(p))
    if plan_hash(env["plan"]) != env["plan_hash"] or env["plan_hash"] != h:
        raise Halt("plan envelope hash mismatch — plan file was modified; refusing")
    return env

def load_plan_checked(h):
    env = load_plan(h)
    fmt = env["plan"].get("format")
    if fmt == "inscribe-probe/1":
        validate_probe_schema(env["plan"])
    else:
        validate_plan_schema(env["plan"])
    return env

# ------------------------------------------------------------------ approvals
def _approvals_file():
    return _path("approvals.json")

def record_approval(h):
    load_plan_checked(h)  # must exist, verify, and be schema-valid
    p = _approvals_file()
    approvals = json.load(open(p)) if os.path.exists(p) else {}
    approvals[h] = {"approved_at": _now(),
                    "note": "recorded by inscribe-approve; the approval itself is the human's word in chat"}
    with open(p, "w") as f:
        json.dump(approvals, f, indent=2)
    audit("plan_approved", plan_hash=h)
    return approvals[h]

def is_approved(h):
    p = _approvals_file()
    if not os.path.exists(p):
        return False
    return h in json.load(open(p))

# ------------------------------------------------------------------ ledger IO
def client_for(network):
    for k in ("NO_PROXY", "no_proxy"):  # httpx chokes on bracketed IPv6 in NO_PROXY
        if k in os.environ:
            os.environ[k] = "localhost,127.0.0.1"
    from xrpl.clients import JsonRpcClient
    return JsonRpcClient(NETWORKS[network]["url"])

def _rpc(c, req, what):
    """Fail-closed RPC: any transport/RPC error becomes a Halt."""
    try:
        return c.request(req).result
    except Halt:
        raise
    except Exception as e:
        raise Halt(f"RPC failed during {what}: {type(e).__name__}: {str(e)[:160]}")

def scan_history(c, address):
    from xrpl.models.requests import AccountTx
    txs, marker = [], None
    while True:
        req = AccountTx(account=address, ledger_index_min=-1, ledger_index_max=-1,
                        limit=200, forward=True, **({"marker": marker} if marker else {}))
        r = _rpc(c, req, "account_tx scan")
        txs += r["transactions"]; marker = r.get("marker")
        if not marker:
            break
    return txs

def server_info(c):
    from xrpl.models.requests import ServerInfo
    return _rpc(c, ServerInfo(), "server_info")["info"]

def complete_ledgers_range(c):
    raw = server_info(c).get("complete_ledgers", "")
    try:
        lo, hi = raw.split("-")
        return int(lo), int(hi)
    except Exception:
        raise Halt(f"node did not report a parseable complete_ledgers range ({raw!r})")

def check_history_coverage(c, floor_ledger):
    """Resume/fetch refuse when the node cannot prove its validated
    history covers the inscription window (audit §6)."""
    if floor_ledger is None:
        return
    lo, hi = complete_ledgers_range(c)
    if lo > floor_ledger:
        raise Halt(f"node's complete_ledgers starts at {lo}, after the "
                   f"plan's creation ledger {floor_ledger} — history may be "
                   f"truncated; refusing to trust this scan")

def _account_info(c, addr):
    from xrpl.models.requests import AccountInfo
    return _rpc(c, AccountInfo(account=addr, ledger_index="validated"),
                "account_info")["account_data"]

def reserve_drops(c, addr):
    """Live reserve requirement: (base + owner_reserve x OwnerCount),
    read from the network at run time (audit §3)."""
    info = server_info(c)
    led = info["validated_ledger"]
    base = led.get("reserve_base_xrp", led.get("reserve_base_xahau"))
    inc = led.get("reserve_inc_xrp", led.get("reserve_inc_xahau"))
    if base is None or inc is None:
        base, inc = Decimal("1"), Decimal("0.2")   # documented fallback
    owner_count = int(_account_info(c, addr).get("OwnerCount", 0))
    drops = (Decimal(str(base)) + Decimal(str(inc)) * owner_count) * 1_000_000
    return int(drops)

def check_wallet_purity(c, addr, mainnet):
    """Dedicated-wallet purity (audit §5b): paginated trustline scan and
    NFT check, fail-closed on RPC error. Any nonzero IOU balance or held
    NFT refuses MAINNET runs and is reported on testnet runs."""
    from xrpl.models.requests import AccountLines, AccountNFTs
    lines, marker = [], None
    while True:
        req = AccountLines(account=addr, limit=200,
                           **({"marker": marker} if marker else {}))
        r = _rpc(c, req, "account_lines (purity)")
        lines += r.get("lines", []); marker = r.get("marker")
        if not marker:
            break
    nonzero = [l for l in lines if Decimal(str(l["balance"])) != 0]
    nfts, marker, nft_err = [], None, None
    while True:
        req = AccountNFTs(account=addr, limit=100,
                          **({"marker": marker} if marker else {}))
        try:
            r = c.request(req).result
        except Exception as e:
            nft_err = f"{type(e).__name__}: {str(e)[:120]}"
            break
        nfts += r.get("account_nfts", []); marker = r.get("marker")
        if not marker:
            break
    if nft_err and mainnet:
        raise Halt(f"NFT purity check failed on mainnet (fail-closed): {nft_err}")
    report = {"trustlines_total": len(lines),
              "nonzero_trustlines": len(nonzero),
              "nfts_held": len(nfts),
              "nft_check_error": nft_err}
    if mainnet and (nonzero or nfts):
        raise Halt(f"wallet is not pure: {len(nonzero)} nonzero trustline(s), "
                   f"{len(nfts)} NFT(s) — inscription wallets hold native "
                   f"funds only; refusing mainnet run")
    if nonzero or nfts:
        print(f"purity note: wallet holds {len(nonzero)} nonzero trustline(s) "
              f"and {len(nfts)} NFT(s) (reported; testnet run continues)")
    return report

def reconcile_tx(c, tx_hash, lls_hint=None):
    """Reconcile ONE submitted tx by hash against its final validated
    outcome (audit §3). Returns {"state": validated|pending|expired,
    "result": str|None, "fee_drops": int}."""
    from xrpl.models.requests import Tx
    try:
        r = c.request(Tx(transaction=tx_hash)).result
    except Exception:
        r = None
    if r and r.get("validated"):
        meta = r.get("meta") or {}
        txj = r.get("tx_json") or r.get("tx") or {}
        return {"state": "validated",
                "result": meta.get("TransactionResult"),
                "fee_drops": int(txj.get("Fee", "0"))}
    if lls_hint is not None:
        from xrpl.models.requests import ServerInfo
        try:
            seq = c.request(ServerInfo()).result["info"]["validated_ledger"]["seq"]
        except Exception:
            seq = None
        if seq is not None and seq > lls_hint + 5:
            return {"state": "expired", "result": None, "fee_drops": 0}
    return {"state": "pending", "result": None, "fee_drops": 0}

# ------------------------------------------------------------- executor lock
class ExecutorLock:
    """Exclusive executor lock per network (audit §3): one run at a
    time per wallet+network; stale locks (dead pid) are reclaimed."""
    def __init__(self, network, plan_hash_):
        self.network = network
        self.plan_hash = plan_hash_
        self.path = _path("locks", f"{network}.lock")
        self.acquired = False

    def acquire(self):
        rec = {"pid": os.getpid(), "plan_hash": self.plan_hash,
               "network": self.network, "acquired_at": _now()}
        for _attempt in range(2):
            try:
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    json.dump(rec, f)
                self.acquired = True
                return
            except FileExistsError:
                try:
                    old = json.load(open(self.path))
                    pid = int(old["pid"])
                    os.kill(pid, 0)     # raises if the pid is dead
                    raise Halt(f"an executor is already running for "
                               f"{self.network} (pid {pid}, plan "
                               f"{old.get('plan_hash', '?')[:16]}…) — refusing "
                               f"concurrent execution")
                except (ProcessLookupError, PermissionError):
                    os.remove(self.path)   # stale lock — reclaim
                except Halt:
                    raise
                except Exception:
                    raise Halt(f"unreadable executor lock at {self.path} — refusing")
        raise Halt("could not acquire the executor lock")

    def release(self):
        if self.acquired and os.path.exists(self.path):
            try:
                if json.load(open(self.path)).get("pid") == os.getpid():
                    os.remove(self.path)
            except Exception:
                pass
        self.acquired = False

# ------------------------------------------------------------------ executor
class SpendLedger:
    """H-01.1 (SOL re-audit): ONE cumulative expenditure figure for a
    run — actual validated fees (from ledger meta / history scans)
    PLUS the fees obligated by unresolved submissions. It is
    established BEFORE any signature in a run (history scan and
    outstanding reconciliation first, signing second) and updated
    atomically at every reconciliation: a transaction leaving the
    in-flight set adds its actual fee to validated spend in the same
    step, and a rescan resets the figure from ground truth in one
    assignment. No path signs while the figure is stale or partial;
    if it cannot be established, the run halts with zero signatures.
    """
    def __init__(self, worst_case_total_drops):
        self.worst = int(worst_case_total_drops)
        self.validated = 0
        self.obligated = {}          # tx hash -> fee drops

    @property
    def committed(self):
        return self.validated + sum(self.obligated.values())

    def assert_can_sign(self, fee, chunk=None, extra=0):
        """The pre-signature budget assertion (H-01): committed +
        extra (fees signed earlier in the current batch) + this fee
        must fit the approved worst-case total."""
        if self.committed + extra + int(fee) > self.worst:
            raise Halt(f"budget assertion failed BEFORE signing chunk "
                       f"{chunk}: committed {self.committed + extra} + fee "
                       f"{fee} > approved worst-case total {self.worst} — "
                       f"halting before signature; a fee increase beyond "
                       f"the approved band requires a fresh plan")

    def obligate(self, tx_hash, fee):
        if tx_hash is not None:
            self.obligated[tx_hash] = int(fee)

    def release(self, tx_hash):
        self.obligated.pop(tx_hash, None)

    def note_validated(self, tx_hash, fee, already_counted=False):
        """Move a resolved tx out of the obligated set and into
        validated spend, atomically. already_counted=True when the
        fee is already inside `validated` (it came from the history
        scan that established the figure) — then only the obligation
        is dropped, never double-counted."""
        self.obligated.pop(tx_hash, None)
        if not already_counted:
            self.validated += int(fee)

    def supersede(self, old_hash, new_hash, new_fee):
        self.obligated.pop(old_hash, None)
        self.obligate(new_hash, new_fee)

    def reset(self, validated, obligated):
        """Atomic refresh from a fresh history scan + checkpoint:
        validated spend and the outstanding obligation set are
        replaced together, so a just-validated tx is never counted
        in neither (the v0.2.1 H-01.1 double-window) nor both."""
        self.validated = int(validated)
        self.obligated = dict(obligated)

def _entry_hash(entry):
    tx = entry.get("tx_json") or entry.get("tx") or {}
    return tx.get("hash") or entry.get("hash")

def _local_tx_hash(stx):
    """The tx hash rippled will assign, computed locally from the
    signed blob (SHA-512-half of TXN-prefix || binary encoding).
    Verified against live testnet node responses in the v0.2.2
    drills. Returns None if local encoding is unavailable — the
    journal still records sequence/fee/LastLedgerSequence and
    resolution falls back to the sequence scan."""
    try:
        from xrpl.asyncio.transaction.main import _prepare_transaction
        from xrpl.core import binarycodec
        blob = binarycodec.encode(_prepare_transaction(stx))
        return hashlib.sha512(b"TXN\x00" + bytes.fromhex(blob)) \
            .hexdigest()[:64].upper()
    except Exception:
        return None

def _now():
    return datetime.now(timezone.utc).isoformat()

class Journal:
    """H-04: the wallet-wide submission journal
    (runs/journal-<network>.json). EVERY submission is persisted
    BEFORE it is sent — plan hash, chunk, sequence, locally computed
    tx hash, fee, LastLedgerSequence, ledger sequence at submit — so
    a crash between network acceptance and the submit response
    leaves a durable record. No plan may sign anything while the
    journal holds an unresolved entry for the wallet: the entry must
    validate, be proven consumed, or be proven expired WITH history
    coverage of the submission window (a failed lookup alone is
    never proof of expiry)."""

    def __init__(self, network):
        self.network = network
        self.path = _path("runs", f"journal-{network}.json")
        self.entries = []
        self._lock = threading.Lock()
        if os.path.exists(self.path):
            with open(self.path) as f:
                self.entries = json.load(f).get("entries", [])

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"network": self.network, "entries": self.entries},
                      f, indent=2)
        os.replace(tmp, self.path)

    def add(self, entry):
        with self._lock:
            entry = dict(entry)
            entry.setdefault("id", uuid.uuid4().hex[:16])
            entry.setdefault("state", "outstanding")
            entry.setdefault("result", None)
            entry.setdefault("fee_actual", None)
            entry.setdefault("created_at", _now())
            self.entries.append(entry)
            self.save()
            return entry

    def mark(self, entry, **kw):
        with self._lock:
            entry.update(kw)
            self.save()
            return entry

    def unresolved(self, plan_hash=None):
        return [e for e in self.entries
                if e.get("state") == "outstanding"
                and (plan_hash is None or e.get("plan_hash") == plan_hash)]

    def migrate_ckpts(self):
        """Import unresolved submissions recorded by pre-journal
        checkpoints (v0.2.1 and earlier runs/*.json files), so an
        old crash window is honoured by the same gate."""
        runs = os.path.dirname(self.path)
        known = {e.get("hash") for e in self.entries if e.get("hash")}
        imported = 0
        for name in sorted(os.listdir(runs)):
            if name.startswith("journal-") or not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(runs, name)) as f:
                    ck = json.load(f)
            except Exception:
                continue
            reconciled = ck.get("reconciled", {})
            for s in ck.get("submitted", []):
                h = s.get("hash")
                if not h or h in reconciled or h in known:
                    continue
                self.add({"plan_hash": ck.get("plan_hash")
                          or name[:-len(".json")],
                          "chunk": s.get("chunk"), "seq": s.get("seq"),
                          "fee": int(s.get("fee", 0)), "lls": s.get("lls"),
                          "ledger_seq_at_submit": None,
                          "local_hash": None, "hash": h,
                          "supersedes": None, "migrated_from_ckpt": True})
                known.add(h)
                imported += 1
        return imported

def _history_maps(entries):
    """Index a validated history scan by tx hash and by sequence."""
    by_hash, by_seq = {}, {}
    for e in entries:
        tx, meta, validated = tx_parts(e)
        if not validated:
            continue
        h = _entry_hash(e)
        if h:
            by_hash[h] = (tx, meta)
        if tx.get("Sequence") is not None:
            by_seq.setdefault(int(tx["Sequence"]), (tx, meta, h))
    return by_hash, by_seq

def _resolve_entry(c, entry, by_hash, by_seq, acct_seq, cur_seq, cov_lo):
    """Resolve one journal entry against network ground truth.
    Returns (state, fee_drops, result, found_hash) with state in
    {validated, consumed, expired, pending}. Expiry requires BOTH
    cur_seq > LastLedgerSequence + 5 AND the node's complete-ledger
    coverage starting at or before the ledger sequence recorded at
    submission — a failed lookup is NEVER expiry (H-04)."""
    for h in (entry.get("hash"), entry.get("local_hash")):
        if h:
            out = reconcile_tx(c, h)
            if out["state"] == "validated":
                return ("validated", out["fee_drops"], out["result"], h)
    seq = entry.get("seq")
    if seq is not None and seq in by_seq:
        tx, meta, hh = by_seq[seq]
        if hh is not None and entry.get("hash") and entry["hash"] != hh:
            return ("consumed", 0, "sequence_consumed", None)
        if hh is None and entry.get("hash"):
            pass    # occupant's hash unknown: cannot confirm it is
                    # ours — stay pending rather than guess
        else:
            return ("validated", int(tx.get("Fee", "0")),
                    meta.get("TransactionResult"), hh)
    if seq is not None and acct_seq is not None and seq < acct_seq:
        return ("consumed", 0, "sequence_consumed", None)
    lls = entry.get("lls")
    base = entry.get("ledger_seq_at_submit")
    if lls is not None and cur_seq is not None and cur_seq > lls + 5 \
            and base is not None and cov_lo is not None \
            and cov_lo <= base:
        return ("expired", 0, "expired_unvalidated", None)
    return ("pending", 0, None, None)

def _network_picture(c, address):
    """Best-effort fresh (acct_seq, cur_seq, coverage_low). Missing
    pieces stay None, which makes resolution CONSERVATIVE (no expiry
    proof, no consumption proof) — never the reverse."""
    try:
        acct_seq = int(_account_info(c, address)["Sequence"])
    except Exception:
        acct_seq = None
    try:
        cur_seq = server_info(c)["validated_ledger"]["seq"]
    except Exception:
        cur_seq = None
    try:
        cov_lo, _ = complete_ledgers_range(c)
    except Halt:
        cov_lo = None
    return acct_seq, cur_seq, cov_lo

def _build_chunk_tx(wallet, plan, payload, fee, seq, lls):
    from xrpl.models.transactions import AccountSet, Memo
    from xrpl.transaction import sign
    from xrpl.utils import str_to_hex
    net = NETWORKS[plan["network"]]
    kw = {"account": plan["wallet"], "sequence": seq, "fee": str(fee),
          "last_ledger_sequence": lls,
          "memos": [Memo(memo_type=str_to_hex("M1"),
                         memo_data=payload.hex().upper())]}
    if net["network_id"]:
        kw["network_id"] = net["network_id"]
    return sign(AccountSet(**kw), wallet)

def _journal_submit_tx(c, journal, plan_hash, ci, stx, fee, seq, lls,
                       cur_seq, supersedes=None):
    """Journal-before-submit (H-04): the entry — with the locally
    computed tx hash — is persisted BEFORE the signed tx leaves the
    machine; the node's response hash is recorded when it returns.
    Returns (entry, engine_result)."""
    from xrpl.transaction import submit
    entry = journal.add({"plan_hash": plan_hash, "chunk": ci,
                         "seq": seq, "fee": int(fee), "lls": lls,
                         "ledger_seq_at_submit": cur_seq,
                         "local_hash": _local_tx_hash(stx),
                         "hash": None, "supersedes": supersedes})
    r = submit(stx, c).result
    eng = r.get("engine_result")
    resp_hash = (r.get("tx_json") or {}).get("hash")
    if resp_hash:
        journal.mark(entry, hash=resp_hash)
    return entry, eng

def _try_escalate(c, journal, ledger, plan, plan_hash, payloads, band,
                  wallet, entry):
    """Fee-bump replacement for a stuck journal entry: a new tx,
    same sequence, higher fee, journaled before submission (H-04).
    Runs FRESH policy / network / balance / reserve checks first —
    a bump is a new authorization decision, not a continuation —
    and the cumulative-ledger budget assertion runs before the
    signature. Returns the replacement entry, or None when the band
    max is already reached (the caller then keeps waiting / halts
    at its deadline)."""
    ci = entry["chunk"]
    cap_i = band["per_chunk_max_fees"][ci]
    if entry["fee"] >= cap_i:
        return None
    policy, _pi = effective_policy()
    check_network_allowed(plan["network"], policy)
    fam = NETWORKS[plan["network"]]["family"]
    if band["band_max_drops"] > int(policy["fee_cap_drops"][fam]):
        raise Halt("policy per-tx fee cap no longer covers the plan's "
                   "band max — refusing to fee-bump")
    info = _account_info(c, plan["wallet"])
    balance = int(info["Balance"])
    reserve = reserve_drops(c, plan["wallet"])
    fee = int(entry["fee"])
    while True:
        fee2 = min(cap_i, max(fee * 2, fee + 5))
        if fee2 <= fee:
            return None
        ledger.assert_can_sign(fee2, chunk=ci, extra=-int(entry["fee"]))
        if balance - reserve < fee2:
            raise Halt("balance minus live reserve cannot cover a "
                       "fee-bump — refusing to sign")
        cur = server_info(c)["validated_ledger"]["seq"]
        lls2 = cur + LEDGER_WINDOW
        stx = _build_chunk_tx(wallet, plan, payloads[ci], fee2,
                              entry["seq"], lls2)
        new_entry, eng = _journal_submit_tx(
            c, journal, plan_hash, ci, stx, fee2, entry["seq"], lls2,
            cur, supersedes=entry["id"])
        if eng == "telINSUF_FEE_P":
            journal.mark(new_entry, state="reconciled",
                         result="telINSUF_FEE_P", fee_actual=0)
            fee = fee2
            continue
        if eng in ("tesSUCCESS", "terQUEUED", "terPRE_SEQ"):
            journal.mark(entry, state="reconciled",
                         result="superseded_by_fee_bump", fee_actual=0)
            ledger.supersede(entry["id"], new_entry["id"], fee2)
            audit("fee_bump_replacement", plan_hash=plan_hash, chunk=ci,
                  old_fee=int(entry["fee"]), new_fee=fee2)
            return new_entry
        journal.mark(new_entry, state="reconciled",
                     result=f"submit_failed:{eng}", fee_actual=0)
        return None

def _reconcile_journal(c, journal, ledger, plan, plan_hash, payloads,
                       band, wallet, wait, counted_hashes=()):
    """Resolve THIS plan's outstanding journal entries against
    ground truth, fee-bumping stuck ones (subject to fresh checks).
    Raises Halt if any stay unresolved past the deadline — the run
    never signs past an unresolved submission (H-04)."""
    deadline = time.time() + (RECONCILE_TIMEOUT_S if wait else 6)
    grace = RECONCILE_GRACE_S if wait else 0
    first_seen, bumped = {}, set()
    while True:
        pending = journal.unresolved(plan_hash)
        if not pending:
            return
        entries = scan_history(c, plan["wallet"])
        by_hash, by_seq = _history_maps(entries)
        acct_seq, cur_seq, cov_lo = _network_picture(c, plan["wallet"])
        acted = False
        for e in pending:
            state, fee, result, found = _resolve_entry(
                c, e, by_hash, by_seq, acct_seq, cur_seq, cov_lo)
            if state == "validated":
                journal.mark(e, state="reconciled", result=result,
                             fee_actual=fee,
                             hash=found or e.get("hash"))
                ledger.note_validated(
                    e["id"], fee,
                    already_counted=(found in counted_hashes
                                     or e.get("hash") in counted_hashes))
                acted = True
                continue
            if state in ("consumed", "expired"):
                journal.mark(e, state="reconciled", result=result,
                             fee_actual=0)
                ledger.release(e["id"])
                acted = True
                continue
            first_seen.setdefault(e["id"], time.time())
            if band is not None and e["id"] not in bumped \
                    and time.time() - first_seen[e["id"]] >= grace:
                bumped.add(e["id"])
                if _try_escalate(c, journal, ledger, plan, plan_hash,
                                 payloads, band, wallet, e) is not None:
                    acted = True
        if acted:
            continue
        if time.time() > deadline:
            e = pending[0]
            raise Halt(
                f"unresolved submission {e.get('hash') or e['id']} "
                f"(chunk {e['chunk']}, plan {plan_hash[:16]}…) blocks "
                f"new signing until it validates, is proven consumed, "
                f"or provably expires — re-run to reconcile")
        time.sleep(2)

def _reconcile_wallet_wide(c, journal, except_plan, address):
    """H-04: before ANY plan opens, outstanding journal entries
    from OTHER plans on this wallet must resolve (one pass, no
    escalation — another plan's stuck tx is resolved by re-running
    that plan). Anything still pending halts the new plan before
    its first signature."""
    others = [e for e in journal.unresolved()
              if e.get("plan_hash") != except_plan]
    if not others:
        return
    entries = scan_history(c, address)
    by_hash, by_seq = _history_maps(entries)
    acct_seq, cur_seq, cov_lo = _network_picture(c, address)
    still = []
    for e in others:
        state, fee, result, found = _resolve_entry(
            c, e, by_hash, by_seq, acct_seq, cur_seq, cov_lo)
        if state == "pending":
            still.append(e)
        else:
            journal.mark(e, state="reconciled", result=result,
                         fee_actual=fee if state == "validated" else 0,
                         hash=found or e.get("hash"))
    if still:
        e = still[0]
        raise Halt(
            f"outstanding submission from plan "
            f"{str(e.get('plan_hash'))[:16]}… (chunk {e['chunk']}, "
            f"seq {e['seq']}) on this wallet is unresolved — it "
            f"blocks opening plan {except_plan[:16]}… until it "
            f"validates or provably expires (H-04 wallet-wide "
            f"reconciliation)")
    audit("wallet_wide_reconciled", plan_hash=except_plan,
          resolved=len(others))

def _save_ckpt(path, ckpt):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(ckpt, f, indent=2)
    os.replace(tmp, path)

def _analyze(entries, plan, payloads):
    """(landed_indices, spent_actual_drops) from a history scan.
    A chunk counts as landed ONLY on byte-exact equality with the
    approved plan's payload for that index, from a provenance-valid
    tx (H-02). spent_actual counts the real fees of every validated
    tx from this wallet carrying the plan's model_id — successes,
    failures, and duplicates alike (§3)."""
    model_id = bytes.fromhex(plan["file_sha256"])[:16]
    by_model = collect_chunks(entries, plan["wallet"])
    slot = by_model.get(model_id.hex()) or {"manifest": None, "manifests": [],
                                            "chunks": {}, "conflicts": []}
    landed = set()
    # chunk 0 counts only if a collected manifest matches the approved
    # plan's manifest payload byte-for-byte (a sibling XMDL/1 manifest
    # for the same content does NOT satisfy an XMDL/2 plan, or v.v.)
    if any(canonical_json(m) == payloads[0][HEADER_LEN:]
           for m in slot.get("manifests", [])):
        landed.add(0)
    for idx, data in slot["chunks"].items():
        if 0 < idx < len(payloads) and data == payloads[idx][HEADER_LEN:]:
            landed.add(idx)
    spent = validated_fees_for_model(entries, plan["wallet"], model_id)
    return landed, spent, slot.get("conflicts", [])

def execute_plan(h, max_batches=None, batch_size=None):
    """Run (or resume) an approved plan. Returns a result dict.
    max_batches: stop cleanly after N reconciled batches (drills)."""
    env = load_plan_checked(h)
    plan = env["plan"]
    if plan.get("format") == "inscribe-probe/1":
        raise Halt("this hash is a PROBE plan — execute it with "
                   "inscribe-run probe-run, not run")
    # xahau-mainnet executor gate: the schedule resolves ONLY from
    # the probe record — checked explicitly here (fee overrides in a
    # plan would otherwise skip schedule resolution during the band
    # re-derivation below). No probe record, no execution; and a
    # re-probe that changes the schedule makes the re-derived band
    # differ from the approved one (halt, fresh plan).
    if NETWORKS[plan["network"]]["mainnet"]:
        fee_schedule(plan["network"])
    if not is_approved(h):
        raise Halt(f"plan {h} has no recorded approval — inscribe-approve it first")
    policy, pinfo = effective_policy()
    check_network_allowed(plan["network"], policy)
    # --- re-derive everything from the actual file bytes (audit §2)
    if not os.path.exists(plan["file_path"]):
        raise Halt(f"plan file is gone: {plan['file_path']}")
    raw = open(plan["file_path"], "rb").read()      # read ONCE
    if len(raw) != plan["size_bytes"]:
        raise Halt(f"file size changed since planning ({len(raw)} != "
                   f"{plan['size_bytes']}) — new plan required")
    if len(raw) > int(policy["max_file_bytes"]):
        raise Halt("file exceeds the current policy max_file_bytes")
    passphrase = None
    if plan["encrypted"]:
        # §4.1: verify the plaintext hash BEFORE any re-encryption
        if hashlib.sha256(raw).hexdigest() != plan["plaintext_sha256"]:
            raise Halt("plaintext changed under the plan's existing "
                       "salt/nonce — re-encryption would reuse a GCM "
                       "key/nonce pair on different plaintext; build a "
                       "NEW plan (fresh salt/nonce) instead")
        passphrase = get_passphrase()
        blob, _info = encrypt_inscription(
            raw, passphrase, salt=bytes.fromhex(plan["enc"]["salt"]),
            nonce=bytes.fromhex(plan["enc"]["nonce"]))
    else:
        if hashlib.sha256(raw).hexdigest() != plan["file_sha256"]:
            raise Halt("file hash no longer matches the approved plan — new plan required")
        blob = raw
    payloads, manifest = build_chunks_v2(blob, plan["file"],
                                         plan.get("description", ""),
                                         extra=plan["enc"] or {})
    if manifest["sha256"] != plan["file_sha256"] \
            or manifest["manifest_sha256"] != plan["manifest_sha256"] \
            or len(payloads) != plan["total_chunks"]:
        raise Halt("rebuilt inscription does not match the approved plan")
    payload_hashes = [hashlib.sha256(p).hexdigest() for p in payloads]
    if payload_hashes != plan["chunk_hashes"]:
        raise Halt("rebuilt chunk payloads differ from the approved plan's "
                   "payload binding — new plan required")
    band = fee_band_compute(plan["network"], plan["fee_band"]["cap_drops"],
                            [len(p) for p in payloads],
                            base_override=plan["fee_band"]["base_override"],
                            max_override=plan["fee_band"]["max_override"])
    if band["per_chunk_base_fees"] != plan["fee_band"]["per_chunk_base_fees"] \
            or band["per_chunk_max_fees"] != plan["fee_band"]["per_chunk_max_fees"]:
        raise Halt("re-derived fee band differs from the approved plan — new plan required")
    # pre-flight: the band must at least cover its own base fees, checked
    # before ANY signature (a below-requirement band halts with zero
    # submissions — FIX-SPEC band drill)
    for i, (b, m) in enumerate(zip(band["per_chunk_base_fees"],
                                   band["per_chunk_max_fees"])):
        if b > m:
            raise Halt(f"fee band for chunk {i} is unusable: base {b} drops "
                       f"> band max {m} drops — halting pre-signature; "
                       f"a fresh plan with an adequate band is required")
    # --- policy re-check against the CURRENT (verified) policy
    fam = NETWORKS[plan["network"]]["family"]
    if band["band_max_drops"] > int(policy["fee_cap_drops"][fam]):
        raise Halt("plan band max exceeds the current policy per-tx fee cap")
    asset = NETWORKS[plan["network"]]["asset"]
    if plan["worst_case_total_drops"] > int(Decimal(str(policy["plan_total_cap"][asset])) * 1_000_000):
        raise Halt("plan worst-case total exceeds the current policy plan_total_cap")
    # --- wallet
    wallet = load_wallet(plan["network"])
    if wallet.classic_address != plan["wallet"]:
        raise Halt("loaded wallet does not match the plan's wallet")
    net = NETWORKS[plan["network"]]
    c = client_for(plan["network"])
    lock = ExecutorLock(plan["network"], h)
    lock.acquire()
    ckpt_path = _path("runs", h + ".json")
    ckpt = {"plan_hash": h, "submitted": [], "reconciled": {}, "batches": []}
    if os.path.exists(ckpt_path):
        ckpt = json.load(open(ckpt_path))
    # H-04: the wallet-wide submission journal is opened (and any
    # pre-journal checkpoints migrated into it) before anything is
    # signed. H-01.1: ONE cumulative SpendLedger per run — validated
    # spend plus journal obligations; a fee-bump REPLACES the stuck
    # entry's obligation inside it, never a zeroed counter.
    ledger = SpendLedger(plan["worst_case_total_drops"])
    journal = Journal(plan["network"])
    journal.migrate_ckpts()

    def _outstanding():
        return {e["id"]: int(e["fee"]) for e in journal.unresolved(h)}

    try:
        purity = check_wallet_purity(c, plan["wallet"], net["mainnet"])
        # H-01.1: establish the cumulative expenditure figure BEFORE
        # any signature in this run — history scan first (validated
        # spend), outstanding reconciliation second, signing last.
        # The v0.2.1 order (reconcile/escalate against a zeroed
        # counter, scan afterwards) is exactly the defect SOL found.
        entries = scan_history(c, plan["wallet"])
        check_history_coverage(c, plan["created_ledger_seq"])
        landed, spent_actual, conflicts = _analyze(entries, plan, payloads)
        scan_hashes = {_entry_hash(e) for e in entries}
        # H-04: resolve this plan's journal entries against THIS
        # scan first (their validated fees are already inside
        # spent_actual — never counted twice), then the wallet-wide
        # gate: no OTHER plan's unresolved entry may stand when this
        # plan opens.
        by_hash, by_seq = _history_maps(entries)
        acct_seq, cur_seq, cov_lo = _network_picture(c, plan["wallet"])
        for e in journal.unresolved(h):
            state, fee, result, found = _resolve_entry(
                c, e, by_hash, by_seq, acct_seq, cur_seq, cov_lo)
            if state != "pending":
                journal.mark(e, state="reconciled", result=result,
                             fee_actual=fee if state == "validated" else 0,
                             hash=found or e.get("hash"))
        ledger.reset(spent_actual, _outstanding())
        _reconcile_wallet_wide(c, journal, h, plan["wallet"])
        _reconcile_journal(c, journal, ledger, plan, h, payloads, band,
                           wallet, wait=False,
                           counted_hashes=scan_hashes)
        # reconciliation may have landed chunks (fee-bump replacements):
        # rescan and reset the figure from ground truth, atomically
        entries = scan_history(c, plan["wallet"])
        landed, spent_actual, conflicts = _analyze(entries, plan, payloads)
        scan_hashes = {_entry_hash(e) for e in entries}
        ledger.reset(spent_actual, _outstanding())
        if conflicts:
            audit("chunk_conflicts_ignored", plan_hash=h, indices=conflicts[:20])
        missing = [i for i in range(plan["total_chunks"]) if i not in landed]
        resumed = 0 < len(landed) < plan["total_chunks"]
        audit("run_resumed" if resumed else "run_started", plan_hash=h,
              chunks_landed=len(landed), chunks_remaining=len(missing),
              fees_spent_actual_drops=spent_actual)
        print(f"plan {h[:16]}… network={plan['network']} landed={len(landed)} "
              f"remaining={len(missing)} fees_spent_actual={spent_actual} drops")
        if not missing:
            audit("run_complete", plan_hash=h, total_chunks=plan["total_chunks"],
                  total_fee_drops=spent_actual, note="already fully on-ledger")
            return {"plan_hash": h, "status": "already_complete",
                    "chunks_total": plan["total_chunks"],
                    "chunks_landed": len(landed),
                    "total_fee_drops": spent_actual,
                    "fees_spent_actual_drops": spent_actual,
                    "purity": purity,
                    "first_tx": None, "last_tx": None}
        batches_done = 0
        rounds = 0
        while missing:
            if max_batches is not None and batches_done >= max_batches:
                audit("run_interrupted", plan_hash=h, reason="max_batches_reached",
                      chunks_landed=plan["total_chunks"] - len(missing))
                _save_ckpt(ckpt_path, ckpt)
                return {"plan_hash": h, "status": "interrupted",
                        "chunks_total": plan["total_chunks"],
                        "chunks_landed": plan["total_chunks"] - len(missing),
                        "total_fee_drops": spent_actual,
                        "fees_spent_actual_drops": spent_actual,
                        "first_tx": ckpt["batches"][0]["tx_hashes"][0] if ckpt["batches"] else None,
                        "last_tx": ckpt["batches"][-1]["tx_hashes"][-1] if ckpt["batches"] else None}
            # ---- per-batch re-verification (audit §3): policy signature,
            # lock state, balance and live reserves are re-read before
            # EVERY batch; a mid-run relock or policy change stops the
            # run at this batch boundary.
            policy, _pi = effective_policy()
            check_network_allowed(plan["network"], policy)
            if band["band_max_drops"] > int(policy["fee_cap_drops"][fam]):
                raise Halt("policy per-tx fee cap changed mid-run below the "
                           "plan's band max — halting at batch boundary")
            # H-04: the mid-run rechecks also cover the plan TOTAL
            # cap and the max file size, not only the per-tx cap
            if plan["worst_case_total_drops"] > int(
                    Decimal(str(policy["plan_total_cap"][asset])) * 1_000_000):
                raise Halt("policy plan_total_cap changed mid-run below "
                           "the plan's worst-case total — halting at "
                           "batch boundary")
            if plan["size_bytes"] > int(policy["max_file_bytes"]):
                raise Halt("policy max_file_bytes changed mid-run below "
                           "the plan's file size — halting at batch "
                           "boundary")
            info = _account_info(c, plan["wallet"])
            balance = int(info["Balance"])
            reserve = reserve_drops(c, plan["wallet"])
            remaining_worst = sum(band["per_chunk_max_fees"][i] for i in missing)
            if balance - reserve < remaining_worst:
                raise Halt(f"balance {balance} − live reserve {reserve} cannot "
                           f"cover the remaining worst-case fees "
                           f"{remaining_worst} — fund the wallet")
            batch = missing[:(batch_size or BATCH_SIZE)]
            seq0 = int(info["Sequence"])
            cur_seq = server_info(c)["validated_ledger"]["seq"]
            lls = cur_seq + LEDGER_WINDOW
            results = _submit_batch(c, wallet, plan, h, batch, payloads,
                                    band, seq0, lls, ledger, journal,
                                    cur_seq)
            _save_ckpt(ckpt_path, ckpt)
            _reconcile_journal(c, journal, ledger, plan, h, payloads,
                               band, wallet, wait=True,
                               counted_hashes=scan_hashes)
            batches_done += 1
            rounds += 1
            entries = scan_history(c, plan["wallet"])
            new_landed, spent_actual, _cf = _analyze(entries, plan, payloads)
            scan_hashes = {_entry_hash(e) for e in entries}
            ledger.reset(spent_actual, _outstanding())
            progress = len(new_landed) - len(landed)
            landed = new_landed
            missing = [i for i in range(plan["total_chunks"]) if i not in landed]
            ckpt["batches"].append(
                {"chunks": batch,
                 "tx_hashes": [r["hash"] for r in results if r.get("hash")],
                 "at": _now()})
            _save_ckpt(ckpt_path, ckpt)
            audit("batch_reconciled", plan_hash=h, count=len(batch),
                  progress=progress, fees_spent_actual_drops=spent_actual)
            print(f"batch reconciled: {len(batch)} submitted, {progress} newly "
                  f"landed, spent_actual={spent_actual} (landed "
                  f"{len(landed)}/{plan['total_chunks']})")
            if progress <= 0 and missing:
                raise Halt("batch made no progress — halting; resume re-scans "
                           "and retries what is actually missing")
        audit("run_complete", plan_hash=h, total_chunks=plan["total_chunks"],
              total_fee_drops=spent_actual)
        return {"plan_hash": h, "status": "complete",
                "chunks_total": plan["total_chunks"],
                "chunks_landed": len(landed),
                "total_fee_drops": spent_actual,
                "fees_spent_actual_drops": spent_actual,
                "purity": purity,
                "first_tx": ckpt["batches"][0]["tx_hashes"][0] if ckpt["batches"] else None,
                "last_tx": ckpt["batches"][-1]["tx_hashes"][-1] if ckpt["batches"] else None}
    finally:
        lock.release()

RECONCILE_GRACE_S = 30     # poll a pending tx this long before escalating

def _submit_batch(c, wallet, plan, plan_hash, batch, payloads, band,
                  seq0, lls, ledger, journal, cur_seq):
    """Sign a batch with contiguous sequences, submit in parallel.

    H-01/H-01.1: before EVERY signature, the SpendLedger asserts the
    tx fee is within its band max AND committed (validated +
    obligated) + fees signed earlier in this batch + this fee <= the
    approved worst-case total.

    H-04: every signed tx is journaled (locally computed hash,
    sequence, fee, LastLedgerSequence) BEFORE any submission leaves
    the machine; a crash after this point leaves a record the next
    run must resolve before signing. On telINSUF_FEE_P, escalate
    that tx within its band (doubling, journaled the same way);
    needing more than the band max halts the run — a fee increase
    beyond the band requires a fresh plan."""
    from xrpl.transaction import submit

    # ---- sign sequentially in the main thread; the ledger asserts
    # the budget per signature. `batch_signed` tracks everything
    # signed so far in this batch (conservative: a signed tx counts
    # against the budget even if submission later fails locally);
    # the ledger itself is refreshed from ground truth after the
    # batch reconciles.
    signed = []          # (chunk_index, fee, signed_tx)
    batch_signed = 0
    for k, ci in enumerate(batch):
        fee = band["per_chunk_base_fees"][ci]
        cap_i = band["per_chunk_max_fees"][ci]
        if fee > cap_i:
            raise Halt(f"chunk {ci}: base fee {fee} exceeds its band max {cap_i}")
        ledger.assert_can_sign(fee, chunk=ci, extra=batch_signed)
        signed.append((ci, fee, _build_chunk_tx(wallet, plan,
                                                 payloads[ci], fee,
                                                 seq0 + k, lls)))
        batch_signed += fee
    # ---- journal EVERY signed tx before ANY submission (H-04).
    # From here the ledger's obligation set carries the batch's fees
    # exactly once, so the signing-loop accumulator is retired.
    # Xahau edition note: definitively REJECTED attempts
    # (telINSUF_FEE_P — a local rejection; the tx never entered the
    # ledger and can never be charged) are released from the ledger
    # and are NOT carried as extra phantom pressure on escalation
    # asserts. The sibling XRPL edition tracked them as pressure;
    # at XRPL's flat 12-drop scale that was free, but under Xahau's
    # size-aware fees with a 1.25x band it made in-band escalation
    # of a fully rejected batch mathematically impossible (phantom
    # rejected sum + replacement fees > worst case, although the
    # ACTUAL total fits). The H-01 guarantee is unchanged: before
    # every signature, validated + obligated (live submissions
    # only) + this fee <= the approved worst-case total.
    entries = []
    for k, (ci, fee, stx) in enumerate(signed):
        entries.append(journal.add({
            "plan_hash": plan_hash, "chunk": ci, "seq": seq0 + k,
            "fee": fee, "lls": lls, "ledger_seq_at_submit": cur_seq,
            "local_hash": _local_tx_hash(stx), "hash": None,
            "supersedes": None}))
        ledger.obligate(entries[-1]["id"], fee)
    batch_signed = 0
    # ---- submit in parallel
    results = [None] * len(batch)
    def work(k):
        ci, fee, stx = signed[k]
        entry = entries[k]
        r = submit(stx, c).result
        eng = r.get("engine_result")
        tx_hash = r.get("tx_json", {}).get("hash")
        if tx_hash:
            journal.mark(entry, hash=tx_hash)
        if eng == "telINSUF_FEE_P":
            journal.mark(entry, state="reconciled",
                         result="telINSUF_FEE_P", fee_actual=0)
            ledger.release(entry["id"])
            results[k] = {"chunk": ci, "fee": fee, "engine_result": eng,
                          "hash": None, "needs_escalation": True,
                          "entry": entry}
        elif eng in ("tesSUCCESS", "terQUEUED", "terPRE_SEQ"):
            results[k] = {"chunk": ci, "fee": fee, "engine_result": eng,
                          "hash": tx_hash, "entry": entry}
        else:
            journal.mark(entry, state="reconciled",
                         result=f"submit_failed:{eng}", fee_actual=0)
            ledger.release(entry["id"])
            results[k] = {"chunk": ci, "fee": fee, "engine_result": eng,
                          "hash": None, "submit_failed": True,
                          "entry": entry}
    sem = threading.Semaphore(WORKERS)
    def guarded(k):
        with sem:
            try:
                work(k)
            except Exception as e:
                results[k] = {"chunk": batch[k], "fee": signed[k][1],
                              "engine_result": f"EXCEPTION:{str(e)[:100]}",
                              "hash": None, "submit_failed": True,
                              "entry": entries[k]}
    threads = [threading.Thread(target=guarded, args=(k,))
               for k in range(len(batch))]
    for t in threads: t.start()
    for t in threads: t.join()
    # ---- escalate telINSUF_FEE_P within the band, sequentially.
    # Rejected attempts were released from the ledger above (never
    # charged — see the edition note at the journaling step), so the
    # budget assertion runs against live obligations only.
    seq_by_chunk = {ci: seq0 + k for k, ci in enumerate(batch)}
    for k, r in enumerate(results):
        if not r.get("needs_escalation"):
            continue
        ci = r["chunk"]
        cap_i = band["per_chunk_max_fees"][ci]
        fee = r["fee"]
        while True:
            fee2 = min(cap_i, fee * 2 if fee > 0 else 1)
            if fee2 <= fee:
                raise Halt(f"chunk {ci}: the network requires more than the "
                           f"band max {cap_i} drops (base {band['per_chunk_base_fees'][ci]} "
                           f"already rejected) — a fee increase beyond the "
                           f"approved band requires a fresh plan")
            ledger.assert_can_sign(fee2, chunk=ci)
            stx = _build_chunk_tx(wallet, plan, payloads[ci], fee2,
                                  seq_by_chunk[ci], lls)
            entry2, eng2 = _journal_submit_tx(
                c, journal, plan_hash, ci, stx, fee2,
                seq_by_chunk[ci], lls, cur_seq)
            ledger.obligate(entry2["id"], fee2)
            if eng2 == "telINSUF_FEE_P":
                journal.mark(entry2, state="reconciled",
                             result="telINSUF_FEE_P", fee_actual=0)
                ledger.release(entry2["id"])
                fee = fee2
                continue
            if eng2 in ("tesSUCCESS", "terQUEUED", "terPRE_SEQ"):
                results[k] = {"chunk": ci, "fee": fee2,
                              "engine_result": eng2,
                              "hash": entry2.get("hash"),
                              "escalated": True, "entry": entry2}
                break
            journal.mark(entry2, state="reconciled",
                         result=f"submit_failed:{eng2}", fee_actual=0)
            ledger.release(entry2["id"])
            results[k] = {"chunk": ci, "fee": fee2, "engine_result": eng2,
                          "hash": None, "submit_failed": True,
                          "entry": entry2}
            break
    return results

# ------------------------------------------------------------------ fetch
def parse_identifier(identifier):
    """Normalize a trusted inscription identifier (H-02):
    32-hex model id, 64-hex content sha256, or
    '<sha256>:<manifest_sha256>'."""
    identifier = identifier.strip().lower()
    if ":" in identifier:
        sha, man = identifier.split(":", 1)
        if len(sha) != 64 or len(man) != 64:
            raise Halt("inscription id must be <64-hex sha256>:<64-hex manifest_sha256>")
        return {"model_id": bytes.fromhex(sha)[:16], "sha256": sha,
                "manifest_sha256": man}
    if len(identifier) == 64:
        return {"model_id": bytes.fromhex(identifier)[:16],
                "sha256": identifier, "manifest_sha256": None}
    if len(identifier) == 32:
        return {"model_id": bytes.fromhex(identifier), "sha256": None,
                "manifest_sha256": None}
    raise Halt("identifier must be a 32-hex model id, a 64-hex sha256, or "
               "an inscription id <sha256>:<manifest_sha256>")

def fetch_inscription(network, account, identifier, outfile,
                      passphrase=None, max_file_bytes=26214400):
    """Reassemble an inscription from the origin account's history with
    provenance checks (H-02) and strict XMDL validation (§6). The
    reconstruction is verified against the trusted identifier; an
    account scan alone is never sufficient evidence."""
    from xahau_inscribe import join_chunks, select_manifest
    ident = parse_identifier(identifier)
    c = client_for(network)
    entries = scan_history(c, account)
    by_model = collect_chunks(entries, account)
    slot = by_model.get(ident["model_id"].hex())
    if slot is None or not slot.get("manifests"):
        raise Halt("no provenance-valid XMDL manifest from that account for "
                   "that identifier (foreign-account memos are ignored)")
    manifest = select_manifest(slot, sha256=ident["sha256"],
                               manifest_sha256=ident["manifest_sha256"])
    if manifest is None:
        raise Halt("no manifest in that account's history matches the "
                   "trusted identifier")
    validate_manifest(manifest, max_file_bytes=max_file_bytes)
    if ident["sha256"] and manifest["sha256"] != ident["sha256"]:
        raise Halt("manifest content hash does not match the trusted identifier")
    if ident["manifest_sha256"] \
            and manifest.get("manifest_sha256") != ident["manifest_sha256"]:
        raise Halt("manifest_sha256 does not match the trusted inscription id")
    blob = join_chunks(slot["chunks"], manifest)
    out = blob
    if manifest.get("encrypted"):
        if passphrase is None:
            passphrase = get_passphrase()
        out = decrypt_inscription(blob, manifest, passphrase)
    with open(outfile, "wb") as f:
        f.write(out)
    return {"account": account, "network": network,
            "inscription_id": manifest.get("manifest_sha256") and
                f"{manifest['sha256']}:{manifest['manifest_sha256']}",
            "filename": manifest["filename"],
            "size_bytes": len(out), "sha256": manifest["sha256"],
            "chunks_scanned_txs": len(entries),
            "conflicts_ignored": slot.get("conflicts", []),
            "outfile": outfile}

# ------------------------------------------------------------------ probe
# The xahau-mainnet fee probe. Mainnet's size-aware fee schedule is
# unmeasured until ONE max-size memo transaction has actually cleared
# on mainnet and its charged fee has been read back from the ledger.
# The probe is a plan like any other (inscribe-probe/1): built by
# inscribe-run probe-plan, approved by hash via inscribe-approve,
# executed by inscribe-run probe-run. It spends real XAH — exactly
# one AccountSet carrying a 1,015-byte XMDL-shaped memo, escalating
# inside its approved ceiling if the node rejects the fee as
# insufficient — and writes probe-mainnet.json, from which
# fee_schedule() derives the mainnet planner parameters.
PROBE_NETWORK = "xahau-mainnet"
PROBE_MEMO_BYTES = MAX_MEMODATA_RAW          # 1015: the max-size memo
PROBE_PURPOSE = ("xahau-inscribe fee probe: one max-size (1015-byte) "
                 "memo AccountSet; measures the actual fee charged "
                 "on xahau-mainnet")

def probe_payload():
    """The deterministic probe MemoData: a valid XMDL/2-shaped chunk
    (index 0 of 1) padded to exactly 1,015 bytes. The model_id and
    filler derive from fixed purpose strings, so every probe run —
    by anyone — submits byte-identical payloads, and probe
    transactions are recognizable in account history."""
    model_id = hashlib.sha256(b"xahau-inscribe-probe/1").digest()[:16]
    seed = hashlib.sha256(b"xahau-inscribe-probe-payload").digest()
    filler = (seed * (CHUNK_DATA // len(seed) + 1))[:CHUNK_DATA]
    payload = pack_chunk(0, 1, model_id, filler, version=2)
    assert len(payload) == PROBE_MEMO_BYTES
    return payload

def validate_probe_schema(plan):
    """Strict schema validation of an inscribe-probe/1 plan."""
    def bad(msg):
        raise Halt(f"probe plan schema invalid: {msg}")
    if not isinstance(plan, dict):
        bad("plan is not an object")
    if plan.get("format") != "inscribe-probe/1":
        bad(f"format is {plan.get('format')!r}, expected 'inscribe-probe/1'")
    if plan.get("network") != PROBE_NETWORK:
        bad(f"network must be {PROBE_NETWORK}")
    if plan.get("network_id") != NETWORKS[PROBE_NETWORK]["network_id"]:
        bad("network_id does not match the mainnet NetworkID")
    if not isinstance(plan.get("wallet"), str) or not plan["wallet"]:
        bad("wallet must be a non-empty string")
    if plan.get("memo_bytes") != PROBE_MEMO_BYTES:
        bad(f"memo_bytes must be {PROBE_MEMO_BYTES} (a max-size memo)")
    v = plan.get("payload_sha256")
    if not isinstance(v, str) or len(v) != 64:
        bad("payload_sha256 must be 64 hex chars")
    try:
        bytes.fromhex(v)
    except ValueError:
        bad("payload_sha256 is not hex")
    for k in ("fee_start_drops", "fee_ceiling_drops", "cap_drops"):
        if not _is_int(plan.get(k)) or plan[k] <= 0:
            bad(f"{k} must be a positive integer (drops)")
    if plan["fee_start_drops"] > plan["fee_ceiling_drops"]:
        bad("fee_start_drops exceeds fee_ceiling_drops")
    if plan["fee_ceiling_drops"] > plan["cap_drops"]:
        bad("fee_ceiling_drops exceeds cap_drops")
    if not _is_int(plan.get("created_ledger_seq")):
        bad("created_ledger_seq must be an integer")
    return plan

def build_probe_plan(policy, created_ledger_seq):
    """Build the probe mini-plan. Spends nothing; the plan commits to
    the exact probe payload hash, the starting fee (the measured
    TESTNET schedule's price for a max-size memo — a first bid, not
    a mainnet claim) and the ceiling (the policy per-tx cap, which
    the human's approval binds)."""
    if created_ledger_seq is None:
        raise Halt("probe plans must record created_ledger_seq — the "
                   "planner reads the current validated ledger sequence "
                   "at plan time; refusing to plan blind")
    check_network_allowed(PROBE_NETWORK, policy)
    addr = wallet_address(PROBE_NETWORK)
    cap = int(policy["fee_cap_drops"]["xahau"])
    start = math.ceil(TESTNET_SCHEDULE["intercept"]
                      + TESTNET_SCHEDULE["per_byte"] * PROBE_MEMO_BYTES)
    if start > cap:
        raise Halt(f"probe starting fee {start} drops (the testnet "
                   f"schedule's max-size price) exceeds the policy "
                   f"per-tx cap {cap} drops — the probe cannot even "
                   f"make its first bid under this policy")
    plan_cap_drops = int(Decimal(str(policy["plan_total_cap"]["XAH"])) * 1_000_000)
    if cap > plan_cap_drops:
        raise Halt("policy per-tx fee cap exceeds the plan_total_cap — "
                   "policy is internally inconsistent; refusing")
    payload = probe_payload()
    plan = {"format": "inscribe-probe/1",
            "network": PROBE_NETWORK,
            "network_id": NETWORKS[PROBE_NETWORK]["network_id"],
            "wallet": addr,
            "memo_bytes": PROBE_MEMO_BYTES,
            "payload_sha256": hashlib.sha256(payload).hexdigest(),
            "purpose": PROBE_PURPOSE,
            "fee_start_drops": start,
            "fee_start_source": ("xahau-testnet measured schedule at "
                                 f"{PROBE_MEMO_BYTES} B — a first bid; "
                                 "escalation finds the real threshold"),
            "fee_ceiling_drops": cap,
            "cap_drops": cap,
            "created_ledger_seq": created_ledger_seq,
            "created_at": _now()}
    validate_probe_schema(plan)
    h = plan_hash(plan)
    env = {"plan": plan, "plan_hash": h}
    with open(_path("plans", h + ".json"), "w") as f:
        json.dump(env, f, indent=2)
    audit("probe_plan_created", plan_hash=h, wallet=addr,
          fee_start_drops=start, fee_ceiling_drops=cap)
    return env

def derive_schedule(fee_charged_drops, memo_bytes):
    """Derive the mainnet schedule from ONE max-size measurement.

    Single-point calibration: the slope is the charged fee spread
    over the memo size, rounded UP to 0.1 drops/byte so the derived
    schedule never under-prices the measured point; the intercept is
    held at the testnet model's 30 drops. The derived base fee at
    the calibrated size therefore always covers the fee actually
    charged (slope x size >= charged, plus the intercept)."""
    per_byte = math.ceil((fee_charged_drops / memo_bytes) * 10) / 10
    derived = {"intercept": TESTNET_SCHEDULE["intercept"],
               "per_byte": per_byte}
    base_at_point = math.ceil(derived["intercept"]
                              + per_byte * memo_bytes)
    assert base_at_point >= fee_charged_drops
    return {"intercept": derived["intercept"], "per_byte": per_byte,
            "calibration": {"memo_bytes": memo_bytes,
                            "fee_charged_drops": int(fee_charged_drops),
                            "derived_base_at_calibration_drops": base_at_point,
                            "method": "single-point slope, rounded up to "
                                      "0.1 drops/byte; intercept held at "
                                      "the testnet model's 30 drops"}}

def _fee_rpc_snapshot(c):
    """The node's fee RPC values at probe time — recorded as
    supporting data only. The schedule derives from the fee ACTUALLY
    CHARGED, never from these figures (median_fee is the known
    polluted statistic)."""
    try:
        from xrpl.models.requests import Fee
        r = _rpc(c, Fee(), "fee snapshot")
        return {"drops": r.get("drops"), "levels": r.get("levels"),
                "note": "observed values only; median_fee is NOT used "
                        "for pricing (polluted statistic)"}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:120]}"}

def _probe_landed_entry(journal, h):
    for e in journal.entries:
        if e.get("plan_hash") == h and e.get("state") == "reconciled" \
                and e.get("result") == "tesSUCCESS" \
                and e.get("fee_actual") is not None:
            return e
    return None

def _write_probe_record(plan, h, entry, fee_snapshot, policy):
    charged = int(entry["fee_actual"])
    derived = derive_schedule(charged, plan["memo_bytes"])
    cap = int(policy["fee_cap_drops"]["xahau"])
    base_1015 = math.ceil(derived["intercept"]
                          + derived["per_byte"] * PROBE_MEMO_BYTES)
    rec = {"network": PROBE_NETWORK,
           "network_id": NETWORKS[PROBE_NETWORK]["network_id"],
           "wallet": plan["wallet"],
           "tx_hash": entry.get("hash"),
           "memo_bytes": plan["memo_bytes"],
           "payload_sha256": plan["payload_sha256"],
           "fee_start_drops": plan["fee_start_drops"],
           "fee_charged_drops": charged,
           "fee_rpc_at_probe": fee_snapshot,
           "derived": derived,
           "probe_plan_hash": h,
           "probed_at": _now(),
           "planner_ready": base_1015 <= cap,
           "planner_note": (f"derived base fee at {PROBE_MEMO_BYTES} B is "
                            f"{base_1015} drops vs policy per-tx cap {cap} "
                            "drops — " +
                            ("planning is open" if base_1015 <= cap else
                             "planning still REFUSES: the measured fee "
                             "exceeds the policy cap; raising the cap "
                             "needs a signed policy change"))}
    p = probe_record_path()
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f, indent=2, sort_keys=True)
    os.replace(tmp, p)
    audit("probe_recorded", plan_hash=h, tx_hash=rec["tx_hash"],
          fee_charged_drops=charged, per_byte=derived["per_byte"],
          planner_ready=rec["planner_ready"])
    return rec

def execute_probe(h):
    """Execute an approved probe plan: ONE max-size memo AccountSet
    on xahau-mainnet, journaled before submission (H-04), escalating
    inside the approved ceiling on telINSUF_FEE_P, reconciled to
    validation, then the probe record is written from the fee
    ACTUALLY charged. Spends real XAH — approval + signed mainnet
    lock + wallet purity + balance/reserve checks all gate it,
    exactly like an inscription run."""
    env = load_plan_checked(h)
    plan = env["plan"]
    if plan.get("format") != "inscribe-probe/1":
        raise Halt("this hash is an inscription plan — execute it with "
                   "inscribe-run run, not probe-run")
    if not is_approved(h):
        raise Halt(f"probe plan {h} has no recorded approval — "
                   f"inscribe-approve it first")
    policy, _pinfo = effective_policy()
    check_network_allowed(PROBE_NETWORK, policy)
    payload = probe_payload()
    if hashlib.sha256(payload).hexdigest() != plan["payload_sha256"]:
        raise Halt("rebuilt probe payload does not match the approved "
                   "probe plan — new probe plan required")
    wallet = load_wallet(PROBE_NETWORK)
    if wallet.classic_address != plan["wallet"]:
        raise Halt("loaded wallet does not match the probe plan's wallet")
    c = client_for(PROBE_NETWORK)
    lock = ExecutorLock(PROBE_NETWORK, h)
    lock.acquire()
    try:
        check_wallet_purity(c, plan["wallet"], mainnet=True)
        journal = Journal(PROBE_NETWORK)
        journal.migrate_ckpts()
        ledger = SpendLedger(plan["fee_ceiling_drops"])
        _reconcile_wallet_wide(c, journal, h, plan["wallet"])
        # a previous probe-run may have landed the probe tx and died
        # before writing the record: resolve, don't resubmit.
        if journal.unresolved(h):
            _reconcile_journal(c, journal, ledger, plan, h, [payload],
                               None, wallet, wait=True)
        landed = _probe_landed_entry(journal, h)
        if landed is not None:
            rec = _write_probe_record(plan, h, landed,
                                      _fee_rpc_snapshot(c), policy)
            rec["note"] = ("probe transaction had already validated in "
                           "an earlier probe-run; record written from "
                           "its journal entry without resubmitting")
            return rec
        info = _account_info(c, plan["wallet"])
        balance = int(info["Balance"])
        reserve = reserve_drops(c, plan["wallet"])
        if balance - reserve < plan["fee_ceiling_drops"]:
            raise Halt(f"balance {balance} − live reserve {reserve} cannot "
                       f"cover the probe's approved ceiling "
                       f"{plan['fee_ceiling_drops']} drops — fund the "
                       f"wallet (the probe spends at most the ceiling, "
                       f"and only on the fee actually charged)")
        seq = int(info["Sequence"])
        cur = server_info(c)["validated_ledger"]["seq"]
        lls = cur + LEDGER_WINDOW
        fee = plan["fee_start_drops"]
        while True:
            ledger.assert_can_sign(fee, chunk=0)
            stx = _build_chunk_tx(wallet, plan, payload, fee, seq, lls)
            entry, eng = _journal_submit_tx(c, journal, h, 0, stx, fee,
                                            seq, lls, cur)
            ledger.obligate(entry["id"], fee)
            if eng == "telINSUF_FEE_P":
                journal.mark(entry, state="reconciled",
                             result="telINSUF_FEE_P", fee_actual=0)
                ledger.release(entry["id"])
                fee2 = min(plan["fee_ceiling_drops"],
                           max(fee * 2, fee + 5))
                if fee2 <= fee:
                    raise Halt(f"the node requires more than the probe's "
                               f"approved ceiling "
                               f"{plan['fee_ceiling_drops']} drops for a "
                               f"{PROBE_MEMO_BYTES}-byte memo — probe "
                               f"halted, NO record written; the finding "
                               f"belongs to the human (a higher ceiling "
                               f"needs a signed policy change)")
                audit("probe_fee_escalated", plan_hash=h, from_fee=fee,
                      to_fee=fee2)
                fee = fee2
                continue
            if eng in ("tesSUCCESS", "terQUEUED", "terPRE_SEQ"):
                break
            journal.mark(entry, state="reconciled",
                         result=f"submit_failed:{eng}", fee_actual=0)
            ledger.release(entry["id"])
            raise Halt(f"probe submission failed at the node: {eng} — "
                       f"no record written")
        _reconcile_journal(c, journal, ledger, plan, h, [payload],
                           None, wallet, wait=True)
        landed = _probe_landed_entry(journal, h)
        if landed is None:
            raise Halt("probe transaction did not validate as "
                       "tesSUCCESS — no record written; inspect the "
                       "journal and the account history")
        return _write_probe_record(plan, h, landed,
                                   _fee_rpc_snapshot(c), policy)
    finally:
        lock.release()
