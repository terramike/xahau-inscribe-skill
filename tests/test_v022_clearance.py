"""Decisive regression tests for the SOL re-audit of v0.2.1
(FIX-SPEC-V022). Classes map to the re-audit's seven scenarios plus
the trust-anchor tests. The executor runs end-to-end against a fake
in-process ledger: real signing (offline), fake submission."""
import hashlib, json, os, sys, tempfile, unittest
import unittest.mock as mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

_TMP = tempfile.mkdtemp(prefix="inscribe-v022-")
os.environ["XAHAU_INSCRIBE_HOME"] = _TMP
os.environ["XAHAU_INSCRIBE_TEST_MODE"] = "1"
os.environ["XAHAU_INSCRIBE_PASSPHRASE"] = "v022-passphrase"

import inscribe_core as core
import xahau_inscribe as xi
import xrpl.transaction as xrpl_tx

class _Resp:
    def __init__(self, result, successful=True):
        self.result = result
        self._successful = successful
    def is_successful(self):
        return self._successful

class FakeClient:
    """A minimal in-memory XRPL-family node (v0.2.2 harness)."""
    def __init__(self, address):
        self.address = address
        self.sequence = 0
        self.balance = 100_000 * 1_000_000
        self.owner_count = 0
        self.history = []            # account_tx entries, ledger order
        self.outcomes = {}           # tx hash -> {"result","fee"}
        self.lines = []
        self.nfts = []
        self.lines_error = None      # AccountLines raises
        self.nfts_error = None       # AccountNFTs raises
        self.lines_missing = False   # AccountLines result lacks "lines"
        self.omit_reserves = False   # ServerInfo lacks reserve fields
        self.rpc_error_types = set() # request types answered with an error response
        self.complete_ledgers = "1-999999999"
        self.ledger_seq = 1000
        self.fee_threshold = 0
        self.queue_mode = False
        self.stuck = {}
        self.submit_calls = 0
        self.submitted_fees = []
        self.on_submit = None

    def request(self, req):
        name = type(req).__name__
        if name in self.rpc_error_types:
            return _Resp({"error": "actNotFound",
                          "error_message": "synthetic RPC error"},
                         successful=False)
        if name == "AccountInfo":
            return _Resp({"account_data": {
                "Balance": str(self.balance), "Sequence": self.sequence,
                "OwnerCount": self.owner_count}})
        if name == "ServerInfo":
            led = {"seq": self.ledger_seq}
            if not self.omit_reserves:
                led["reserve_base_xrp"] = 1.0
                led["reserve_inc_xrp"] = 0.2
            return _Resp({"info": {"validated_ledger": led,
                                   "complete_ledgers": self.complete_ledgers}})
        if name == "AccountTx":
            return _Resp({"transactions": list(self.history)})
        if name == "AccountLines":
            if self.lines_error:
                raise RuntimeError(self.lines_error)
            if self.lines_missing:
                return _Resp({"account": self.address})
            return _Resp({"lines": list(self.lines)})
        if name == "AccountNFTs":
            if self.nfts_error:
                raise RuntimeError(self.nfts_error)
            return _Resp({"account_nfts": list(self.nfts)})
        if name == "Tx":
            h = req.transaction
            if h in self.outcomes:
                o = self.outcomes[h]
                return _Resp({"validated": True,
                              "meta": {"TransactionResult": o["result"]},
                              "tx_json": {"Fee": str(o["fee"]), "hash": h}})
            return _Resp({"validated": False})
        raise AssertionError(f"unexpected request {name}")

def fake_submit(stx, client):
    client.submit_calls += 1
    fee = int(stx.fee)
    client.submitted_fees.append(fee)
    d = stx.to_dict()
    h = hashlib.sha256(json.dumps(d, sort_keys=True, default=str)
                       .encode()).hexdigest().upper()
    if fee < client.fee_threshold:
        if client.queue_mode:
            client.stuck[(stx.account, int(stx.sequence))] = h
            return _Resp({"engine_result": "terQUEUED",
                          "tx_json": {"hash": h}})
        return _Resp({"engine_result": "telINSUF_FEE_P",
                      "tx_json": {"hash": h}})
    client.outcomes[h] = {"result": "tesSUCCESS", "fee": fee}
    client.sequence = max(client.sequence, int(stx.sequence) + 1)
    client.balance -= fee
    memo = stx.memos[0]
    client.history.append({
        "validated": True, "meta": {"TransactionResult": "tesSUCCESS"},
        "ledger_index": 900 + client.submit_calls,
        "tx_json": {"Account": stx.account, "TransactionType": "AccountSet",
                    "Fee": str(fee), "Sequence": int(stx.sequence),
                    "hash": h,
                    "Memos": [{"Memo": {"MemoType": memo.memo_type.upper(),
                                        "MemoData": memo.memo_data.upper()}}]}})
    if client.on_submit:
        client.on_submit(client)
    return _Resp({"engine_result": "tesSUCCESS", "tx_json": {"hash": h}})

def history_entry(payload, account, fee="12", result="tesSUCCESS",
                  validated=True, seq=0):
    pseudo_hash = hashlib.sha256(
        payload + fee.encode() + str(seq).encode()).hexdigest().upper()
    return {"validated": validated,
            "meta": {"TransactionResult": result},
            "ledger_index": 500,
            "tx_json": {"Account": account, "TransactionType": "AccountSet",
                        "Fee": fee, "Sequence": seq, "hash": pseudo_hash,
                        "Memos": [{"Memo": {
                            "MemoType": xi.MEMO_TYPE.encode().hex().upper(),
                            "MemoData": payload.hex().upper()}}]}}

class ExecutorBase(unittest.TestCase):
    def setUp(self):
        os.environ["XAHAU_INSCRIBE_HOME"] = _TMP
        os.environ["XAHAU_INSCRIBE_TEST_MODE"] = "1"
        # per-test run-state isolation: the journal is wallet-wide
        # by design (H-04) and stale checkpoints migrate into it, so
        # a previous test's unresolved entry would correctly block
        # this test's plans — clear run state between tests
        runs = core._path("runs")
        if os.path.isdir(runs):
            for name in os.listdir(runs):
                os.remove(os.path.join(runs, name))
        if not os.path.exists(core.wallet_path("xahau-testnet")):
            self.wallet = core.create_wallet("xahau-testnet")
        else:
            self.wallet = core.load_wallet("xahau-testnet")
        self.addr = self.wallet.classic_address
        self.fake = FakeClient(self.addr)
        p1 = mock.patch.object(core, "client_for", lambda net: self.fake)
        p2 = mock.patch.object(xrpl_tx, "submit", fake_submit)
        self._patches = [p1, p2]
        for p in self._patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self._patches])

    def _tmpfile(self, data):
        fd, path = tempfile.mkstemp()
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def _plan(self, data, network="xahau-testnet", approve=True, **kw):
        path = self._tmpfile(data)
        policy = core.load_policy()
        env = core.build_plan(path, network, policy, created_ledger_seq=500,
                              **kw)
        if approve:
            core.record_approval(env["plan_hash"])
        return env, path

    def _write_ckpt(self, plan_hash, submitted, reconciled=None):
        ckpt = {"plan_hash": plan_hash, "submitted": submitted,
                "reconciled": reconciled or {}, "batches": []}
        p = core._path("runs", plan_hash + ".json")
        with open(p, "w") as f:
            json.dump(ckpt, f)
        return p

class TestH011CumulativeLedger(ExecutorBase):
    """SOL scenario 1 + 2: resume fee accounting (H-01.1)."""

    def _near_ceiling_setup(self, junk_fee):
        """A 5-chunk plan with `junk_fee` drops of historical spend
        already burned on its model_id by a FAILED validated tx
        (fees count, chunks don't land — the audit's accounting
        point) and chunk 1's tx stuck pending at its base fee.
        Returns (env, band)."""
        data = os.urandom(3000)
        env, _ = self._plan(data)
        plan = env["plan"]
        payloads, manifest = xi.build_chunks_v2(data, plan["file"])
        band = plan["fee_band"]
        self.fake.history.append(history_entry(
            payloads[2], self.addr, fee=str(junk_fee),
            result="tecINSUFFICIENT_FUNDS", seq=7))
        stuck_hash = "CD" * 32
        self._write_ckpt(env["plan_hash"], [
            {"hash": stuck_hash, "chunk": 1,
             "fee": band["per_chunk_base_fees"][1], "seq": 0,
             "lls": 10 ** 9}])
        return env, band

    def _wipe_runs(self):
        runs = core._path("runs")
        if os.path.isdir(runs):
            for name in os.listdir(runs):
                os.remove(os.path.join(runs, name))

    def test_H011_resume_bump_near_ceiling_halts_pre_signature(self):
        # junk spend + the stuck tx's obligation exactly consume the
        # plan's worst case. The stuck tx's fee-bump would take the
        # total over it — the v0.2.1 executor signed it (its counter
        # read 0); the cumulative ledger must refuse BEFORE any
        # signature. (A throwaway plan reads the band first, since
        # the junk fee is sized from the plan's worst case; run
        # state is wiped before the real setup.)
        probe_env, _ = self._plan(os.urandom(3000))
        band = probe_env["plan"]["fee_band"]
        junk = probe_env["plan"]["worst_case_total_drops"] \
            - band["per_chunk_base_fees"][1]
        self._wipe_runs()
        self.fake.history.clear()
        env, _band = self._near_ceiling_setup(junk)
        with mock.patch.object(core, "RECONCILE_GRACE_S", 0):
            with self.assertRaises(core.Halt) as cm:
                core.execute_plan(env["plan_hash"])
        self.assertIn("budget assertion", str(cm.exception))
        self.assertEqual(self.fake.submit_calls, 0)      # zero signatures
        self.assertEqual(self.fake.outcomes, {})

    def test_H011_resume_bump_within_budget_completes(self):
        # twin: modest junk spend; the stuck tx's bump fits inside
        # the worst case and the run completes; the receipt shows
        # ACTUAL fees: junk + bump + the remaining chunks at base.
        junk = 2000
        env, band = self._near_ceiling_setup(junk)
        plan = env["plan"]
        bases = band["per_chunk_base_fees"]
        bump = min(band["per_chunk_max_fees"][1],
                   max(2 * bases[1], bases[1] + 5))
        expected = junk + bump + bases[0] + bases[2] + bases[3] + bases[4]
        self.assertLessEqual(expected, plan["worst_case_total_drops"])
        with mock.patch.object(core, "RECONCILE_GRACE_S", 0):
            res = core.execute_plan(env["plan_hash"])
        self.assertEqual(res["status"], "complete")
        self.assertEqual(res["fees_spent_actual_drops"], expected)
        self.assertIn(bump, self.fake.submitted_fees)

    def _journal_with_entry(self, plan_hash, tx_hash, fee=12):
        journal = core.Journal("xahau-testnet")
        e = journal.add({"plan_hash": plan_hash, "chunk": 0, "seq": 0,
                         "fee": fee, "lls": 10 ** 9,
                         "ledger_seq_at_submit": 900,
                         "local_hash": None, "hash": tx_hash,
                         "supersedes": None})
        return journal, e

    def test_H011_validated_fee_moves_atomically(self):
        # SOL scenario 2: a tx that validates DURING reconciliation
        # must enter validated spend in the same step that removes
        # its obligation — committed must never dip (112 -> 112).
        h = "EE" * 32
        self.fake.outcomes[h] = {"result": "tesSUCCESS", "fee": 12}
        journal, e = self._journal_with_entry("atomic-plan-1", h)
        ledger = core.SpendLedger(1000)
        ledger.reset(100, {e["id"]: 12})
        self.assertEqual(ledger.committed, 112)
        plan = {"wallet": self.addr, "network": "xahau-testnet"}
        core._reconcile_journal(self.fake, journal, ledger, plan,
                                "atomic-plan-1", [], None, None,
                                wait=False, counted_hashes=set())
        self.assertEqual(ledger.validated, 112)
        self.assertEqual(ledger.obligated, {})
        self.assertEqual(ledger.committed, 112)
        self.assertEqual(journal.unresolved("atomic-plan-1"), [])

    def test_H011_scan_counted_fee_never_double_counted(self):
        # the same, but the fee was already inside the scan figure:
        # resolving the obligation must NOT add it a second time
        h = "EE" * 32
        self.fake.outcomes[h] = {"result": "tesSUCCESS", "fee": 12}
        journal, e = self._journal_with_entry("atomic-plan-2", h)
        ledger = core.SpendLedger(1000)
        ledger.reset(112, {e["id"]: 12})
        plan = {"wallet": self.addr, "network": "xahau-testnet"}
        core._reconcile_journal(self.fake, journal, ledger, plan,
                                "atomic-plan-2", [], None, None,
                                wait=False, counted_hashes={h})
        self.assertEqual(ledger.validated, 112)
        self.assertEqual(ledger.obligated, {})

class TestH04Journal(ExecutorBase):
    """SOL scenario 4: journal-before-submit (H-04)."""

    def test_H04_crash_after_submit_resolved_by_sequence_scan(self):
        # a tx was signed, journaled, and ACCEPTED by the network,
        # but the process died before the response hash was recorded
        # (journal hash is None; only the locally computed hash and
        # the sequence survive). The next run must resolve it by
        # sequence scan — not resubmit the chunk, not halt.
        data = os.urandom(3000)
        env, _ = self._plan(data)
        plan = env["plan"]
        payloads, _m = xi.build_chunks_v2(data, plan["file"])
        stx = core._build_chunk_tx(self.wallet, plan, payloads[0], 12,
                                   0, 10 ** 9)
        local_hash = core._local_tx_hash(stx)
        self.assertTrue(local_hash and len(local_hash) == 64)
        fake_submit(stx, self.fake)          # network accepted it
        journal = core.Journal("xahau-testnet")
        e = journal.add({"plan_hash": env["plan_hash"], "chunk": 0,
                         "seq": 0, "fee": 12, "lls": 10 ** 9,
                         "ledger_seq_at_submit": 900,
                         "local_hash": local_hash, "hash": None,
                         "supersedes": None})
        res = core.execute_plan(env["plan_hash"])
        self.assertEqual(res["status"], "complete")
        after = [x for x in core.Journal("xahau-testnet").entries
                 if x["id"] == e["id"]][0]
        self.assertEqual(after["state"], "reconciled")
        self.assertEqual(after["result"], "tesSUCCESS")
        # chunk 0 was NOT resubmitted: 1 (crashed) + 4 (rest) submits
        self.assertEqual(self.fake.submit_calls, 5)

    def test_H04_unresolvable_journal_entry_halts(self):
        # an entry that can neither validate, be proven consumed,
        # nor provably expire — and whose fee is already AT chunk
        # 0's band max, so no fee-bump remedy exists — blocks ALL
        # new signing
        data = os.urandom(3000)
        env, _ = self._plan(data)
        journal = core.Journal("xahau-testnet")
        journal.add({"plan_hash": env["plan_hash"], "chunk": 0,
                     "seq": 0,
                     "fee": env["plan"]["fee_band"]["per_chunk_max_fees"][0],
                     "lls": 10 ** 9,
                     "ledger_seq_at_submit": 900,
                     "local_hash": None, "hash": "FF" * 32,
                     "supersedes": None})
        with self.assertRaises(core.Halt) as cm:
            core.execute_plan(env["plan_hash"])
        self.assertIn("unresolved submission", str(cm.exception))
        self.assertEqual(self.fake.submit_calls, 0)

    def test_H04_other_plan_outstanding_blocks_new_plan(self):
        # wallet-wide reconciliation: another plan's unresolved
        # entry blocks this plan before its first signature
        data = os.urandom(100)
        env, _ = self._plan(data)
        journal = core.Journal("xahau-testnet")
        journal.add({"plan_hash": "f" * 64, "chunk": 0, "seq": 0,
                     "fee": 12, "lls": 10 ** 9,
                     "ledger_seq_at_submit": 900,
                     "local_hash": None, "hash": "AB" * 32,
                     "supersedes": None})
        with self.assertRaises(core.Halt) as cm:
            core.execute_plan(env["plan_hash"])
        self.assertIn("wallet-wide", str(cm.exception))
        self.assertEqual(self.fake.submit_calls, 0)

    def test_H04_created_ledger_seq_mandatory(self):
        path = self._tmpfile(b"data")
        policy = core.load_policy()
        with self.assertRaises(core.Halt):
            core.build_plan(path, "xahau-testnet", policy)
        env, _ = self._plan(b"data")
        plan = dict(env["plan"])
        plan["created_ledger_seq"] = None
        with self.assertRaises(core.Halt):
            core.validate_plan_schema(plan)

    def test_H04_journal_records_every_submission(self):
        data = os.urandom(100)
        env, _ = self._plan(data)
        res = core.execute_plan(env["plan_hash"])
        self.assertEqual(res["status"], "complete")
        entries = [e for e in core.Journal("xahau-testnet").entries
                   if e["plan_hash"] == env["plan_hash"]]
        self.assertEqual(len(entries), env["plan"]["total_chunks"])
        bases = env["plan"]["fee_band"]["per_chunk_base_fees"]
        for e in entries:
            self.assertEqual(e["state"], "reconciled")
            self.assertEqual(e["fee_actual"], bases[e["chunk"]])
            self.assertTrue(e["local_hash"]
                            and len(e["local_hash"]) == 64)
            self.assertTrue(e["hash"])   # response hash recorded

if __name__ == "__main__":
    unittest.main()
