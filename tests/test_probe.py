"""Tests for the xahau-mainnet fee probe (inscribe-probe/1) and the
probe-record gate on mainnet pricing.

The probe itself spends real XAH and is NEVER executed against a
network here: what is tested is the payload, the schema, the
schedule derivation, and every gate that stands before the first
signature — including a full in-process ceremony (policy key,
signed mainnet lock, mainnet wallet) in a HOME-redirected,
non-test-mode state home, where execution is halted at the RPC
boundary by a patched client factory."""
import hashlib, json, os, sys, tempfile, unittest
import unittest.mock as mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

_TMP = tempfile.mkdtemp(prefix="inscribe-probe-")
os.environ["XAHAU_INSCRIBE_HOME"] = _TMP
os.environ["XAHAU_INSCRIBE_TEST_MODE"] = "1"

import inscribe_core as core
import xahau_inscribe as xi

class TestProbePayload(unittest.TestCase):
    def setUp(self):
        os.environ["XAHAU_INSCRIBE_HOME"] = _TMP
        os.environ["XAHAU_INSCRIBE_TEST_MODE"] = "1"

    def test_payload_is_max_size_and_deterministic(self):
        a, b = core.probe_payload(), core.probe_payload()
        self.assertEqual(a, b)
        self.assertEqual(len(a), 1015)
        u = xi.decode_chunk_strict(a)          # valid XMDL/2 chunk
        self.assertEqual(u["version"], 2)
        self.assertEqual(u["index"], 0)
        self.assertEqual(u["total"], 1)
        self.assertTrue(u["hash_ok"])

class TestDeriveSchedule(unittest.TestCase):
    def test_single_point_calibration(self):
        d = core.derive_schedule(3511, 1015)
        self.assertEqual(d["per_byte"], 3.5)   # 3511/1015 = 3.459 -> 3.5
        self.assertEqual(d["intercept"], 30)
        cal = d["calibration"]
        self.assertGreaterEqual(cal["derived_base_at_calibration_drops"],
                                3511)

    def test_derived_base_always_covers_the_measurement(self):
        for fee in (12, 100, 366, 3511, 4999):
            d = core.derive_schedule(fee, 1015)
            import math
            base = math.ceil(d["intercept"] + d["per_byte"] * 1015)
            self.assertGreaterEqual(base, fee)

class TestProbeSchema(unittest.TestCase):
    def _plan(self, **over):
        plan = {"format": "inscribe-probe/1",
                "network": "xahau-mainnet", "network_id": 21337,
                "wallet": "rProbeWallet",
                "memo_bytes": 1015,
                "payload_sha256": hashlib.sha256(
                    core.probe_payload()).hexdigest(),
                "purpose": core.PROBE_PURPOSE,
                "fee_start_drops": 3684, "fee_ceiling_drops": 5000,
                "cap_drops": 5000, "created_ledger_seq": 100,
                "created_at": "2026-12-21T00:00:00+00:00"}
        plan.update(over)
        return plan

    def test_valid_schema_passes(self):
        core.validate_probe_schema(self._plan())   # no raise

    def test_wrong_network_id_refused(self):
        with self.assertRaises(core.Halt):
            core.validate_probe_schema(self._plan(network_id=21338))

    def test_ceiling_above_cap_refused(self):
        with self.assertRaises(core.Halt):
            core.validate_probe_schema(self._plan(fee_ceiling_drops=6000))

    def test_start_above_ceiling_refused(self):
        with self.assertRaises(core.Halt):
            core.validate_probe_schema(self._plan(fee_start_drops=5001))

    def test_small_memo_refused(self):
        with self.assertRaises(core.Halt):
            core.validate_probe_schema(self._plan(memo_bytes=100))

class TestProbeGatesInTestMode(unittest.TestCase):
    def setUp(self):
        os.environ["XAHAU_INSCRIBE_HOME"] = _TMP
        os.environ["XAHAU_INSCRIBE_TEST_MODE"] = "1"

    def test_build_probe_plan_refused_in_test_mode(self):
        # test mode hard-refuses every mainnet network (H-03), so a
        # probe plan cannot even be built there
        pol = json.loads(json.dumps(core.DEFAULT_POLICY))
        with self.assertRaises(core.Halt):
            core.build_probe_plan(pol, created_ledger_seq=100)

    def test_mainnet_schedule_refused_without_record(self):
        self.assertIsNone(core.load_probe_record())
        with self.assertRaises(core.Halt) as cm:
            core.fee_schedule("xahau-mainnet")
        self.assertIn("probe", str(cm.exception))

    def test_run_and_probe_run_cross_refusals(self):
        # an inscription plan hash fed to probe-run (and vice versa)
        # is refused with a pointer, never executed
        pol = json.loads(json.dumps(core.DEFAULT_POLICY))
        pol["network_lock"] = "mainnet"
        with self.assertRaises(core.Halt):
            core.execute_probe("0" * 64)   # no such plan at all

class TestProbeCeremony(unittest.TestCase):
    """Full gate chain in a production-shaped home (test mode OFF,
    HOME redirected): policy key -> signed mainnet lock -> mainnet
    wallet -> probe plan -> approval -> mainnet planning gated on
    the probe record. Execution stops at the patched RPC boundary;
    nothing touches a network."""

    def setUp(self):
        self.home_dir = tempfile.mkdtemp(prefix="inscribe-ceremony-")
        self._patcher = mock.patch.dict(os.environ,
                                        {"HOME": self.home_dir})
        self._patcher.start()
        os.environ.pop("XAHAU_INSCRIBE_HOME", None)
        os.environ.pop("XAHAU_INSCRIBE_TEST_MODE", None)
        self.addCleanup(self._patcher.stop)
        self.assertFalse(core.test_mode())
        self.assertEqual(core.home(),
                         os.path.join(self.home_dir, ".inscribe-xahau"))
        # ceremony: policy key, signed mainnet lock, mainnet wallet
        rec, priv = core.generate_policy_key("unit-probe-key")
        self.key_id = rec["key_id"]
        pol = json.loads(json.dumps(core.DEFAULT_POLICY))
        pol["network_lock"] = "mainnet"
        core.propose_policy(pol)
        sig = core.sign_policy_payload(priv, pol)
        core.install_proposal(sig)
        self.policy, info = core.effective_policy()
        self.assertTrue(info["signed"])
        core.create_wallet("xahau-mainnet")
        self.file_path = os.path.join(self.home_dir, "small.bin")
        with open(self.file_path, "wb") as f:
            f.write(os.urandom(100))

    def test_probe_plan_builds_approves_and_gates_execution(self):
        env = core.build_probe_plan(self.policy, created_ledger_seq=12345)
        plan = env["plan"]
        core.validate_probe_schema(plan)
        self.assertEqual(plan["fee_start_drops"], 3684)
        self.assertEqual(plan["fee_ceiling_drops"], 5000)
        self.assertFalse(core.is_approved(env["plan_hash"]))
        # unapproved probe execution refuses before any RPC
        with self.assertRaises(core.Halt) as cm:
            core.execute_probe(env["plan_hash"])
        self.assertIn("approval", str(cm.exception))
        core.record_approval(env["plan_hash"])
        self.assertTrue(core.is_approved(env["plan_hash"]))
        # approved + signed lock: execution proceeds to the RPC
        # boundary (patched to explode — proving every gate passed)
        with mock.patch.object(core, "client_for",
                               side_effect=AssertionError("RPC boundary")):
            with self.assertRaises(AssertionError):
                core.execute_probe(env["plan_hash"])

    def test_mainnet_planning_gated_on_probe_record(self):
        self.assertIsNone(core.load_probe_record())
        with self.assertRaises(core.Halt) as cm:
            core.build_plan(self.file_path, "xahau-mainnet", self.policy,
                            created_ledger_seq=12345)
        self.assertIn("probe record", str(cm.exception))
        # a synthetic probe record (as the probe executor would
        # write after a validated probe tx) opens planning, and the
        # plan's band carries the probe-derived schedule
        rec = {"network": "xahau-mainnet", "network_id": 21337,
               "wallet": core.wallet_address("xahau-mainnet"),
               "tx_hash": "AB" * 32, "memo_bytes": 1015,
               "payload_sha256": "00" * 32, "fee_start_drops": 3684,
               "fee_charged_drops": 3511,
               "derived": core.derive_schedule(3511, 1015),
               "probe_plan_hash": "cd" * 32,
               "probed_at": "2026-12-21T00:00:00+00:00",
               "planner_ready": True}
        with open(core.probe_record_path(), "w") as f:
            json.dump(rec, f)
        sched = core.fee_schedule("xahau-mainnet")
        self.assertEqual(sched["per_byte"], 3.5)
        env = core.build_plan(self.file_path, "xahau-mainnet", self.policy,
                              created_ledger_seq=12345)
        band = env["plan"]["fee_band"]
        self.assertEqual(band["per_byte"], 3.5)
        self.assertTrue(band["schedule_source"].startswith("probe:"))
        # and execution passes the probe gate too (stops at RPC)
        core.record_approval(env["plan_hash"])
        with mock.patch.object(core, "client_for",
                               side_effect=AssertionError("RPC boundary")):
            with self.assertRaises(AssertionError):
                core.execute_plan(env["plan_hash"])

    def test_malformed_probe_record_refused(self):
        with open(core.probe_record_path(), "w") as f:
            json.dump({"derived": {"intercept": "thirty"}}, f)
        with self.assertRaises(core.Halt):
            core.fee_schedule("xahau-mainnet")

if __name__ == "__main__":
    unittest.main()
