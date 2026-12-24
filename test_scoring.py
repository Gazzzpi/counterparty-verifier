import unittest
from copy import deepcopy
from datetime import datetime, timezone
from scoring import evaluate

NOW = datetime(2026, 11, 21, tzinfo=timezone.utc)


def identity(completed=234, stopped=7):
    return {"registered": "15.12.2015", "context": [], "contract_history": {
        "completed": completed, "terminated": stopped, "complete": True,
        "sources": [], "url": "https://example.org/contracts"},
        "public_registers": {"url": "https://example.org/registers", "rnp": {"active": 0},
                             "bankrot": {"cases": 0, "out_of_court": 0, "intentions": 0}}}


class ScoringTests(unittest.TestCase):
    def score(self, data, saved=None, criteria=()):
        return evaluate(data, saved, criteria, NOW)

    def test_missing_data_is_not_perfect_score_or_fabricated_violation(self):
        r = self.score({})
        self.assertEqual(r["score"], 100)
        self.assertEqual(r["fact_deduction"], 0)
        self.assertEqual(r["evidence_coverage"], 0)
        self.assertEqual((r["score_lower"], r["score_upper"]), (0, 100))

    def test_experience_improves_and_stops_reduce_score_smoothly(self):
        self.assertEqual(self.score(identity(20, 0))["score"], self.score(identity(19, 0))["score"])
        self.assertGreater(self.score(identity(200, 1))["score"], self.score(identity(20, 1))["score"])
        self.assertGreater(self.score(identity(234, 7))["score"], self.score(identity(234, 8))["score"])

    def test_age_and_unknown_legal_data_never_deduct(self):
        data = identity(0, 0)
        data["registered"] = "01.01.2001"
        r = self.score(data)
        self.assertEqual(r["score"], 100)
        self.assertEqual(r["score_details"][1]["deduction"], 0)
        self.assertEqual(r["score_details"][4]["deduction"], 0)

    def test_no_division_by_zero(self):
        r = self.score(identity(0, 0))
        self.assertEqual(r["score_details"][0]["risk_penalty"], 0)

    def test_active_rnp_cannot_be_offset_by_large_volume(self):
        data = identity(100000, 0)
        data["public_registers"]["rnp"]["active"] = 1
        r = self.score(data)
        self.assertLessEqual(r["score"], 49)
        self.assertEqual(r["risk"], "high")
        data["public_registers"]["rnp"]["active"] = 2
        self.assertGreater(self.score(data)["score_details"][2]["risk_penalty"], r["score_details"][2]["risk_penalty"])

    def test_bankruptcy_cases_are_not_active_bankruptcy(self):
        data = identity()
        data["public_registers"]["bankrot"]["cases"] = 1
        self.assertFalse(any(b["id"] == "critical" for b in self.score(data)["score_details"]))
        data["public_registers"]["bankrot"]["status"] = "Конкурсное производство"
        self.assertLessEqual(self.score(data)["score"], 39)

    def test_historical_rnp_does_not_override_current_zero(self):
        saved = {"rnp": {"description": "Old decision", "sources": [{"url": "https://example.org/old", "label": "Act"}]}}
        r = self.score(identity(), saved)
        self.assertEqual(r["score_details"][2]["risk_penalty"], 8)
        self.assertFalse(any(b["id"] == "critical" for b in r["score_details"]))

    def test_same_legal_document_not_counted_twice(self):
        evidence = {"description": "Confirmed", "sources": [{"url": "https://example.org/act", "label": "Act"}]}
        one = self.score(identity(), {"terminated": evidence})
        two = self.score(identity(), {"terminated": evidence, "judgments": evidence})
        self.assertEqual(one["score"], two["score"])

    def test_informational_criteria_do_not_penalize_right_to_complain(self):
        criteria = [{}, {"status": "100 complaints"}, {"status": "0 products"}, {"status": "Common founder"}]
        self.assertEqual(self.score(identity())["score"], self.score(identity(), criteria=criteria)["score"])

    def test_partial_history_reduces_coverage(self):
        data = identity()
        full = self.score(data)
        data["contract_history"]["complete"] = False
        partial = self.score(data)
        self.assertLess(partial["evidence_coverage"], full["evidence_coverage"])
        self.assertEqual(partial["uncertainty_deduction"], 0)

    def test_ceased_entity_has_critical_limit(self):
        data = identity()
        data["ceased_on"] = "01.10.2026"
        self.assertLessEqual(self.score(data)["score"], 19)

    def test_bounds_and_reconcilable_breakdown(self):
        for complete in (0, 1, 8, 234, 5000):
            for stopped in (0, 1, 20, 5000):
                r = self.score(identity(complete, stopped))
                self.assertLessEqual(r["score_lower"], r["score"])
                self.assertLessEqual(r["score"], r["score_upper"])
                self.assertAlmostEqual(100 - sum(b["deduction"] for b in r["score_details"]), r["score"], delta=.051)
                self.assertTrue(0 <= r["score"] <= 100)


if __name__ == "__main__":
    unittest.main()
