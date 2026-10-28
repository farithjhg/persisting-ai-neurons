"""Pilot replay: a design partner's answered transcripts through the trust core in report-back shadow mode, with a
proof report and an honest verdict. Offline: no network, no model calls, nothing written outside the output folder."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:  # `examples` lives at the repository root, which is not on the path when run from tests/
    sys.path.insert(0, ROOT)

from examples.pilot import inputs, report  # noqa: E402
from examples.pilot import replay as replay_module  # noqa: E402
from examples.pilot.replay import Replay  # noqa: E402

T0 = 1_700_000_000
DAY = 86400

CATALOGUE = {
    "keys": {
        "refund.method": {"fields": ["category"], "risk": "medium", "grants": True, "connector": "orders",
                          "patterns": ["how will i be refunded"]},
        "returns.window": {"fields": ["category"], "risk": "medium", "connector": "orders",
                           "patterns": ["what is the return window"]},
        "shipping.days": {"fields": ["country"], "risk": "low", "patterns": ["how long does delivery take"]},
    },
    "sources": {
        "refund.method": [{"conditions": {"category": "sale"}, "value": "store_credit", "at": T0},
                          {"conditions": {"category": "standard"}, "value": "original_payment", "at": T0}],
        "returns.window": [{"conditions": {"category": "standard"}, "value": 30, "at": T0}],
    },
}
REFUND, WINDOW, SHIPPING = "how will i be refunded", "what is the return window", "how long does delivery take"


def rec(n, at, question, context, answer, subject=None, **extra):
    row = {"id": f"rec-{n:04d}", "at": at, "subject": subject or f"subject-alpha-{n:03d}", "question": question,
           "context": context, "model_answer": answer}
    row.update(extra)
    return row


class Files:
    """Catalogue and transcripts written to a temporary folder, removed afterwards."""

    def __init__(self, test, catalogue=None, rows=(), raw=None):
        self.dir = tempfile.mkdtemp(prefix="pilot-test-")
        test.addCleanup(shutil.rmtree, self.dir, True)
        self.catalogue = os.path.join(self.dir, "catalogue.json")
        self.transcripts = os.path.join(self.dir, "transcripts.jsonl")
        with open(self.catalogue, "w", encoding="utf-8") as handle:
            json.dump(CATALOGUE if catalogue is None else catalogue, handle)
        with open(self.transcripts, "w", encoding="utf-8") as handle:
            handle.write(raw if raw is not None else "".join(json.dumps(row) + "\n" for row in rows))


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = replay_module.main(list(argv))
    return code, out.getvalue() + err.getvalue()


def claims(brain):
    return [node.props for node_id, node in brain.graph.nodes.items() if node_id.startswith("trust:claim:")]


class CheckTest(unittest.TestCase):
    """AC1: validation with line-numbered, content-free errors and no side effects."""

    def test_valid_inputs_are_counted(self):
        rows = [rec(1, T0 + 10, REFUND, {"category": "sale"}, "store_credit", outcome="accept", truth="store_credit"),
                rec(2, T0 + 20, WINDOW, {"category": "standard"}, 30),
                rec(3, T0 + 30, SHIPPING, {"country": "ES"}, 2, outcome="reject")]
        files = Files(self, rows=rows)
        catalogue = inputs.read_catalogue(files.catalogue)
        records = inputs.read_transcripts(files.transcripts)
        counts = inputs.summary(catalogue, records)
        self.assertEqual((counts["records"], counts["keys"], counts["labelled"], counts["outcomes"]), (3, 3, 1, 2))

    def test_a_line_that_is_not_json_is_named_without_its_content(self):
        good = json.dumps(rec(1, T0, REFUND, {"category": "sale"}, "store_credit"))
        files = Files(self, raw=good + "\nnot json SECRET-CONTENT-4411\n")
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_transcripts(files.transcripts)
        text = "\n".join(caught.exception.problems)
        self.assertIn("line 2", text)
        self.assertNotIn("SECRET-CONTENT-4411", text)

    def test_an_invalid_field_is_named_by_line_and_field_without_its_value(self):
        rows = [rec(1, T0, REFUND, {"category": "sale"}, "store_credit"),
                rec(2, "SECRET-TIME-9902", REFUND, {"category": "sale"}, "store_credit"),
                rec(3, T0, REFUND, {"category": "sale"}, "store_credit", outcome="SECRET-OUTCOME-1")]
        files = Files(self, rows=rows)
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_transcripts(files.transcripts)
        problems = caught.exception.problems
        self.assertTrue(any("line 2" in p and "at" in p for p in problems), problems)
        self.assertTrue(any("line 3" in p and "outcome" in p for p in problems), problems)
        self.assertNotIn("SECRET", "\n".join(problems))

    def test_missing_required_fields_are_errors(self):
        row = rec(1, T0, REFUND, {"category": "sale"}, "store_credit")
        del row["model_answer"]
        files = Files(self, rows=[row])
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_transcripts(files.transcripts)
        self.assertTrue(any("line 1" in p and "model_answer" in p for p in caught.exception.problems))

    def test_personal_data_in_subject_or_id_is_rejected_and_not_echoed(self):
        rows = [rec(1, T0, REFUND, {"category": "sale"}, "store_credit", subject="maria.pilot@example.com"),
                dict(rec(2, T0, REFUND, {"category": "sale"}, "store_credit"), id="+34 612 345 678"),
                rec(3, T0, REFUND, {"category": "sale"}, "store_credit", subject="4111 1111 1111 1111")]
        files = Files(self, rows=rows)
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_transcripts(files.transcripts)
        text = "\n".join(caught.exception.problems)
        for line in ("line 1", "line 2", "line 3"):
            self.assertIn(line, text)
        self.assertIn("personal data", text)
        for secret in ("maria.pilot@example.com", "612 345 678", "4111"):
            self.assertNotIn(secret, text)

    def test_duplicate_ids_are_errors(self):
        rows = [rec(1, T0, REFUND, {"category": "sale"}, "store_credit"),
                rec(1, T0 + 5, REFUND, {"category": "sale"}, "store_credit")]
        files = Files(self, rows=rows)
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_transcripts(files.transcripts)
        self.assertTrue(any("line 2" in p and "id" in p for p in caught.exception.problems))

    def test_iso_times_need_a_utc_offset(self):
        good = rec(1, "2026-01-05T10:00:00Z", REFUND, {"category": "sale"}, "store_credit")
        naive = rec(2, "2026-01-05T10:00:00", REFUND, {"category": "sale"}, "store_credit")
        records = inputs.read_transcripts(Files(self, rows=[good]).transcripts)
        self.assertEqual(records[0]["at"], 1767607200.0)
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_transcripts(Files(self, rows=[good, naive]).transcripts)
        self.assertTrue(any("line 2" in p and "at" in p for p in caught.exception.problems))

    def test_a_catalogue_the_core_refuses_is_an_error(self):
        bad = json.loads(json.dumps(CATALOGUE))
        bad["keys"]["shipping.days"]["risk"] = "extreme"
        files = Files(self, catalogue=bad)
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_catalogue(files.catalogue)
        self.assertTrue(any("catalogue" in p and "shipping.days" in p for p in caught.exception.problems))
        unknown = dict(CATALOGUE, extras={})
        with self.assertRaises(inputs.InputError):
            inputs.read_catalogue(Files(self, catalogue=unknown).catalogue)

    def test_malformed_shapes_and_huge_numbers_are_input_errors_not_crashes(self):
        cases = [dict(CATALOGUE, seed=[{"key": ["refund.method"], "conditions": {"category": "sale"}, "answer": 1}]),
                 dict(CATALOGUE, thresholds={"max_wrong_upper": 10 ** 400}),
                 dict(CATALOGUE, sources={"refund.method": ["not an object"]}),
                 dict(CATALOGUE, economics={"cost_per_model_call": 1})]
        for catalogue in cases:
            with self.assertRaises(inputs.InputError):
                inputs.read_catalogue(Files(self, catalogue=catalogue).catalogue)
        huge = rec(1, 10 ** 400, REFUND, {"category": "sale"}, "store_credit")
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_transcripts(Files(self, rows=[huge]).transcripts)
        self.assertTrue(any("line 1" in p and "at" in p for p in caught.exception.problems))

    def test_numbers_too_large_for_a_float_are_refused_before_the_replay(self):
        rows = [rec(1, T0, REFUND, {"category": "sale"}, 10 ** 400),
                rec(2, T0, REFUND, {"category": 10 ** 400}, "store_credit"),
                rec(3, T0, REFUND, {"category": "sale"}, "store_credit", truth=[10 ** 400])]
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_transcripts(Files(self, rows=rows).transcripts)
        problems = caught.exception.problems
        for line, field in ((1, "model_answer"), (2, "context"), (3, "truth")):
            self.assertTrue(any(f"line {line}" in p and field in p for p in problems), problems)
        huge = json.loads(json.dumps(CATALOGUE))
        huge["sources"]["refund.method"][0]["value"] = 10 ** 400
        with self.assertRaises(inputs.InputError):
            inputs.read_catalogue(Files(self, catalogue=huge).catalogue)

    def test_line_numbers_count_line_feeds_only_and_a_byte_order_mark_is_fine(self):
        good = rec(1, T0, "a question with a line separator \u2028 inside", {"category": "sale"}, "store_credit")
        bad = rec(2, "bad-time", REFUND, {"category": "sale"}, "store_credit")
        raw = "\ufeff" + json.dumps(good, ensure_ascii=False) + "\r\n" + json.dumps(bad) + "\n"
        with self.assertRaises(inputs.InputError) as caught:
            inputs.read_transcripts(Files(self, raw=raw).transcripts)
        self.assertEqual(caught.exception.problems, ["line 2: at: invalid"])

    def test_the_check_command_exits_non_zero_writes_nothing_and_echoes_nothing(self):
        rows = [rec(1, T0, REFUND, {"category": "sale"}, "store_credit", subject="maria.pilot@example.com")]
        files = Files(self, rows=rows)
        before = sorted(os.listdir(files.dir))
        code, output = cli("check", "--catalogue", files.catalogue, "--transcripts", files.transcripts)
        self.assertNotEqual(code, 0)
        self.assertIn("line 1", output)
        self.assertNotIn("maria.pilot@example.com", output)
        self.assertEqual(sorted(os.listdir(files.dir)), before)
        good = Files(self, rows=[rec(1, T0, REFUND, {"category": "sale"}, "store_credit")])
        code, output = cli("check", "--catalogue", good.catalogue, "--transcripts", good.transcripts)
        self.assertEqual(code, 0, output)
        self.assertIn("records", output)
        self.assertEqual(sorted(os.listdir(good.dir)), ["catalogue.json", "transcripts.jsonl"])


class ShadowReplayTest(unittest.TestCase):
    """AC2: shadow replay through the trust core's own rules and roles."""

    def run_rows(self, rows, catalogue=None):
        files = Files(self, catalogue=catalogue, rows=rows)
        replayer = Replay(inputs.read_catalogue(files.catalogue))
        return replayer, replayer.run(inputs.read_transcripts(files.transcripts))

    def test_a_source_read_makes_a_grants_claim_trusted_and_the_next_ask_would_be_served(self):
        rows = [rec(1, T0 + 10, REFUND, {"category": "sale"}, "store_credit"),
                rec(2, T0 + 20, REFUND, {"category": "sale"}, "store_credit")]
        _replayer, result = self.run_rows(rows)
        self.assertEqual(result["decisions"]["trusted"], 1)
        self.assertEqual(result["would_serve"]["answers"], 1)
        self.assertEqual(result["avoided"]["model_calls"], 1)
        self.assertEqual(result["trusted_hit_rate"]["learned"], 0.5)

    def test_records_are_replayed_in_time_order_whatever_the_file_order(self):
        rows = [rec(1, T0 + 10, REFUND, {"category": "sale"}, "store_credit"),
                rec(2, T0 + 20, REFUND, {"category": "sale"}, "store_credit"),
                rec(3, T0 + 30, REFUND, {"category": "standard"}, "original_payment")]
        _r, ordered = self.run_rows(rows)
        _r, reversed_ = self.run_rows(list(reversed(rows)))
        self.assertEqual(json.dumps(ordered, sort_keys=True), json.dumps(reversed_, sort_keys=True))
        self.assertEqual(ordered["would_serve"]["answers"], 1)

    def test_an_outcome_lands_only_on_the_claim_equal_to_the_model_answer(self):
        rows = [rec(1, T0 + 10, REFUND, {"category": "sale"}, "store_credit"),
                rec(2, T0 + 20, REFUND, {"category": "sale"}, "original_payment", outcome="accept", verified=True)]
        replayer, result = self.run_rows(rows)
        self.assertEqual(result["would_serve"]["differ_from_model"], 1)
        by_answer = {c["answer"]: c for c in claims(replayer.brain)}
        self.assertNotIn("E4", [row["kind"] for row in by_answer["store_credit"]["rows"]])
        self.assertIn("E4", [row["kind"] for row in by_answer["original_payment"]["rows"]])

    def test_verified_outcomes_weigh_one_through_the_reporter_and_others_a_quarter(self):
        rows = [rec(1, T0 + 10, WINDOW, {"category": "standard"}, 30, outcome="accept", verified=True),
                rec(2, T0 + 20, WINDOW, {"category": "standard"}, 30, outcome="accept")]
        calls = []
        real = replay_module.dispatch

        def spy(brain, operation, body, **kwargs):
            calls.append((operation, body.get("kind"), body.get("weight"), kwargs.get("role")))
            return real(brain, operation, body, **kwargs)

        with mock.patch.object(replay_module, "dispatch", spy):
            replayer, _result = self.run_rows(rows)
        weights = sorted(row["weight"] for c in claims(replayer.brain) for row in c["rows"] if row["kind"] == "E4")
        self.assertEqual(weights, [0.25, 1.0])
        self.assertIn(("evidence", "E4", 1.0, "reporter"), calls)
        self.assertIn(("evidence", "E4", 0.25, "caller"), calls)
        self.assertIn(("evidence", "E2", None, "connector"), calls)
        self.assertEqual(len(weights), sum(1 for call in calls if call[:2] == ("evidence", "E4")))
        stored = sum(1 for c in claims(replayer.brain) for row in c["rows"] if row["kind"] != "capture")
        self.assertEqual(stored, sum(1 for call in calls if call[0] == "evidence"))  # every evidence row via dispatch
        captured = sum(1 for c in claims(replayer.brain) for row in c["rows"] if row["kind"] == "capture")
        self.assertEqual(captured, sum(1 for call in calls if call[0] == "capture"))  # and every capture row
        for operation, kind, weight, role in calls:
            self.assertIsNotNone(role, operation)
            self.assertNotEqual(kind, "E5")
            if role == "admin":
                self.assertIn(operation, ("keys", "documents"))
            if kind == "E2":
                self.assertEqual(role, "connector")
            if isinstance(weight, (int, float)) and weight > 0.25:
                self.assertEqual(role, "reporter")

    def test_source_reads_come_only_from_the_export_and_never_from_the_future(self):
        future = json.loads(json.dumps(CATALOGUE))
        future["sources"]["refund.method"][0]["at"] = T0 + 1000
        rows = [rec(1, T0 + 10, REFUND, {"category": "sale"}, "store_credit"),
                rec(2, T0 + 20, REFUND, {"category": "sale"}, "store_credit"),
                rec(3, T0 + 2000, REFUND, {"category": "sale"}, "store_credit"),
                rec(4, T0 + 2010, REFUND, {"category": "sale"}, "store_credit")]
        _r, result = self.run_rows(rows, catalogue=future)
        self.assertEqual(result["would_serve"]["answers"], 1)  # only the ask after the export's time
        none = dict(CATALOGUE, sources={})
        _r, result = self.run_rows(rows, catalogue=none)
        self.assertEqual(result["would_serve"]["answers"], 0)

    def test_the_report_is_deterministic_and_holds_no_transcript_content(self):
        rows = [rec(1, T0 + 10, REFUND, {"category": "sale"}, "store_credit", truth="store_credit",
                    usage={"input_tokens": 900, "output_tokens": 40}),
                rec(2, T0 + 20, REFUND, {"category": "sale"}, "store_credit", truth="store_credit",
                    usage={"input_tokens": 910, "output_tokens": 41}, outcome="accept")]
        rows.append(rec(3, T0 + 30, SHIPPING, {"country": "SECRET-CONTEXT-3301"}, "SECRET-ANSWER-5510",
                        truth="SECRET-TRUTH-7720", outcome="accept"))
        _r, first = self.run_rows(rows)
        _r, second = self.run_rows(rows)
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        text = json.dumps(first) + report.markdown(first)
        for row in rows:
            for needle in (row["id"], row["subject"], row["question"]):
                self.assertNotIn(needle, text)
        for needle in ("SECRET-CONTEXT-3301", "SECRET-ANSWER-5510", "SECRET-TRUTH-7720", "store_credit"):
            self.assertNotIn(needle, text)

    def test_a_null_truth_label_is_unlabelled_not_wrong(self):
        rows = [rec(1, T0 + 10, REFUND, {"category": "sale"}, "store_credit"),
                rec(2, T0 + 20, REFUND, {"category": "sale"}, "store_credit", truth=None)]
        _r, result = self.run_rows(rows)
        self.assertEqual(result["would_serve"]["answers"], 1)
        self.assertEqual((result["would_serve"]["labelled"], result["would_serve"]["wrong"]), (0, 0))
        self.assertEqual(result["inputs"]["labelled"], 0)

    def test_seed_claims_are_counted_apart_from_learned_ones(self):
        # Seeds are loaded at the first record's time, so a seed whose source read is already in the export is
        # confirmed before the first question is answered.
        seeded = dict(CATALOGUE, seed=[{"key": "refund.method", "conditions": {"category": "standard"},
                                        "answer": "original_payment"}])
        rows = [rec(1, T0 + 10, REFUND, {"category": "standard"}, "original_payment"),
                rec(2, T0 + 20, REFUND, {"category": "sale"}, "store_credit")]
        _r, result = self.run_rows(rows, catalogue=seeded)
        self.assertEqual(result["trusted_hit_rate"]["seed"], 0.5)
        self.assertEqual(result["trusted_hit_rate"]["learned"], 0.0)

    def test_the_cli_writes_both_reports_and_exits_zero_whatever_the_verdict(self):
        files = Files(self, rows=[rec(1, T0 + 10, REFUND, {"category": "sale"}, "store_credit")])
        out = os.path.join(files.dir, "out")
        code, output = cli("replay", "--catalogue", files.catalogue, "--transcripts", files.transcripts, "--out", out)
        self.assertEqual(code, 0, output)
        with open(os.path.join(out, "report.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["verdict"]["result"], "INCONCLUSIVE")
        self.assertTrue(os.path.exists(os.path.join(out, "report.md")))


class MetricsTest(unittest.TestCase):
    """AC3: proof metrics."""

    def test_the_report_has_every_proof_metric(self):
        rows = [rec(1, T0 + 10, REFUND, {"category": "sale"}, "store_credit"),
                rec(2, T0 + 20, REFUND, {"category": "sale"}, "store_credit", truth="original_payment",
                    usage={"input_tokens": 1000, "output_tokens": 50})]
        files = Files(self, rows=rows)
        result = Replay(inputs.read_catalogue(files.catalogue)).run(inputs.read_transcripts(files.transcripts))
        self.assertEqual(set(result["trusted_hit_rate"]),
                         {"overall", "last_14_days", "seed", "learned", "learned_last_14_days"})
        served = result["would_serve"]
        self.assertEqual((served["answers"], served["labelled"], served["wrong"], served["model_wrong_on_same"]),
                         (1, 1, 1, 1))
        self.assertAlmostEqual(served["wrong_upper_95"], 1.0)
        self.assertEqual(result["promotions"]["by_basis"], {"E2": 1})
        self.assertEqual(result["promotions"]["automatic_share"], 1.0)
        self.assertEqual(result["avoided"]["label"], "tenant-reported")
        self.assertEqual((result["avoided"]["input_tokens"], result["avoided"]["output_tokens"]), (1000, 50))
        self.assertIn("learnable_share", result["k2"])

    def test_clopper_pearson_upper_bound(self):
        self.assertAlmostEqual(report.clopper_pearson_upper(0, 150), 1 - 0.05 ** (1 / 150), places=6)
        self.assertAlmostEqual(report.clopper_pearson_upper(0, 598), 0.004997, places=5)
        self.assertAlmostEqual(report.clopper_pearson_upper(3, 100), 0.0757, places=3)
        self.assertEqual(report.clopper_pearson_upper(0, 0), 1.0)
        self.assertLess(report.clopper_pearson_upper(1, 500), report.clopper_pearson_upper(1, 100))

    def test_k2_inputs_per_key(self):
        rows = [rec(1, T0, WINDOW, {"category": "standard"}, 30, outcome="accept", verified=True),
                rec(2, T0 + DAY // 2, WINDOW, {"category": "standard"}, 30, outcome="accept"),
                rec(3, T0 + DAY, WINDOW, {"category": "standard"}, 30),
                rec(4, T0 + 3 * DAY // 2, SHIPPING, {"country": "ES"}, 2),
                rec(5, T0 + 2 * DAY, WINDOW, {"category": "standard"}, 30)]
        files = Files(self, rows=rows)
        k2 = Replay(inputs.read_catalogue(files.catalogue)).run(inputs.read_transcripts(files.transcripts))["k2"]
        window = k2["keys"]["returns.window"]
        self.assertEqual(window["answers"], 4)
        self.assertAlmostEqual(window["accept_rate"], 0.5)
        self.assertAlmostEqual(window["mean_weight"], 0.625)
        self.assertAlmostEqual(window["askers_per_day"], 2.0)
        self.assertAlmostEqual(window["days_to_three_accepts"], 4.8)
        self.assertTrue(window["learnable"])
        self.assertFalse(k2["keys"]["shipping.days"]["learnable"])
        self.assertAlmostEqual(k2["learnable_share"], 0.8)


GOOD = {"would_serve": {"labelled": 200, "wrong": 0, "wrong_upper_95": 0.0149, "high_risk_unverified": 0},
        "promotions": {"total": 10, "automatic": 10, "automatic_share": 1.0},
        "economics": {"monthly_value": 500.0, "monthly_cost": 130.0, "net": 370.0}}
DEFAULTS = {"min_labelled": 150, "max_wrong_upper": 0.02, "min_automatic_share": 0.5}


def changed(**sections):
    metrics = json.loads(json.dumps(GOOD))
    for name, values in sections.items():
        if values is None:
            metrics[name] = None
        else:
            metrics[name].update(values)
    return metrics


class VerdictTest(unittest.TestCase):
    """AC4: PASS needs every condition; FAIL on evidence of harm; INCONCLUSIVE otherwise, with reasons."""

    def test_pass_needs_every_condition(self):
        self.assertEqual(report.verdict(GOOD, DEFAULTS), {"result": "PASS", "reasons": []})

    def test_too_few_labels_is_inconclusive_even_with_no_errors(self):
        result = report.verdict(changed(would_serve={"labelled": 149, "wrong_upper_95": 0.0199}), DEFAULTS)
        self.assertEqual(result["result"], "INCONCLUSIVE")
        self.assertTrue(any("label" in reason for reason in result["reasons"]))

    def test_a_wrong_rate_bound_over_the_limit_fails(self):
        result = report.verdict(changed(would_serve={"wrong": 5, "wrong_upper_95": 0.052}), DEFAULTS)
        self.assertEqual(result["result"], "FAIL")

    def test_a_high_risk_answer_without_independent_evidence_fails(self):
        result = report.verdict(changed(would_serve={"high_risk_unverified": 1}), DEFAULTS)
        self.assertEqual(result["result"], "FAIL")

    def test_economics_decide_pass_or_fail_and_their_absence_is_inconclusive(self):
        self.assertEqual(report.verdict(changed(economics=None), DEFAULTS)["result"], "INCONCLUSIVE")
        losing = changed(economics={"monthly_value": 100.0, "net": -30.0})
        self.assertEqual(report.verdict(losing, DEFAULTS)["result"], "FAIL")

    def test_few_automatic_promotions_or_none_is_inconclusive(self):
        result = report.verdict(changed(promotions={"automatic": 4, "automatic_share": 0.4}), DEFAULTS)
        self.assertEqual(result["result"], "INCONCLUSIVE")
        result = report.verdict(changed(promotions={"total": 0, "automatic": 0, "automatic_share": None}), DEFAULTS)
        self.assertEqual(result["result"], "INCONCLUSIVE")

    def test_every_unmet_condition_is_listed(self):
        metrics = changed(would_serve={"labelled": 10, "wrong_upper_95": 0.26},
                          promotions={"automatic": 4, "automatic_share": 0.4}, economics=None)
        result = report.verdict(metrics, DEFAULTS)
        self.assertEqual(result["result"], "INCONCLUSIVE")
        reasons = result["reasons"]
        self.assertGreaterEqual(len(reasons), 3, reasons)  # the bound, with only 10 labels, may be listed too
        self.assertTrue(any("label" in reason for reason in reasons), reasons)
        self.assertTrue(any("automatic" in reason or "promotion" in reason for reason in reasons), reasons)
        self.assertTrue(any("economics" in reason for reason in reasons), reasons)

    def test_catalogue_thresholds_override_the_defaults(self):
        strict = json.loads(json.dumps(CATALOGUE))
        strict["thresholds"] = {"min_labelled": 500}
        files = Files(self, catalogue=strict, rows=[rec(1, T0, REFUND, {"category": "sale"}, "store_credit")])
        result = Replay(inputs.read_catalogue(files.catalogue)).run(inputs.read_transcripts(files.transcripts))
        self.assertEqual(result["thresholds"]["min_labelled"], 500)
        self.assertEqual(result["thresholds"]["max_wrong_upper"], 0.02)


class SyntheticFixtureTest(unittest.TestCase):
    """AC4 end to end on generated fixtures: they prove the tool, not the idea."""

    @classmethod
    def setUpClass(cls):
        from examples.pilot import fixtures
        cls.dir = tempfile.mkdtemp(prefix="pilot-fixtures-")
        fixtures.write(cls.dir)
        cls.results = {}
        for name in ("clean", "wrong-source", "tiny", "no-economics"):
            folder = os.path.join(cls.dir, name)
            catalogue = inputs.read_catalogue(os.path.join(folder, "catalogue.json"))
            records = inputs.read_transcripts(os.path.join(folder, "transcripts.jsonl"))
            cls.results[name] = Replay(catalogue).run(records)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, True)

    def test_clean_data_passes(self):
        result = self.results["clean"]
        self.assertEqual(result["verdict"], {"result": "PASS", "reasons": []})
        self.assertEqual(result["would_serve"]["wrong"], 0)

    def test_a_wrong_source_of_record_fails(self):
        result = self.results["wrong-source"]
        self.assertEqual(result["verdict"]["result"], "FAIL")
        self.assertGreater(result["would_serve"]["wrong"], 0)

    def test_tiny_and_cost_free_fixtures_are_inconclusive(self):
        self.assertEqual(self.results["tiny"]["verdict"]["result"], "INCONCLUSIVE")
        self.assertEqual(self.results["no-economics"]["verdict"]["result"], "INCONCLUSIVE")
        self.assertTrue(any("economics" in r for r in self.results["no-economics"]["verdict"]["reasons"]))


if __name__ == "__main__":
    unittest.main()
