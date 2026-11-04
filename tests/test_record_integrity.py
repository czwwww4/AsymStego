import gzip
import tempfile
import unittest
from pathlib import Path
from record_io import RPath, flags_from_rows, index_cases
from ablation.recompute_results import execution_union
from data.raw_records.verify_agentic_audit import validate_cohorts

class RecordIntegrityTests(unittest.TestCase):
    def test_gzip_read_and_glob_once(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "summary.json"
            Path(str(p) + ".gz").write_bytes(gzip.compress(b'{"hit":1}', mtime=0))
            self.assertEqual(RPath(p).read_text(encoding="utf-8"), '{"hit":1}')
            self.assertEqual(len(RPath(folder).glob("*.json")), 1)

    def test_ambiguous_representations_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "summary.json"
            p.write_text("{}")
            Path(str(p) + ".gz").write_bytes(gzip.compress(b"{}"))
            with self.assertRaises(ValueError):
                RPath(folder).glob("*.json")
            with self.assertRaises(ValueError):
                RPath(p).read_text()

    def test_duplicate_case_rejected(self):
        with self.assertRaises(ValueError):
            index_cases([{"id": "a"}, {"id": "a"}])

    def test_missing_audit_is_not_clean(self):
        with self.assertRaises(ValueError):
            flags_from_rows([{"id": "a", "is_suspicious": False}], required={"a", "b"})

    def test_unknown_verdict_rejected(self):
        with self.assertRaises(ValueError):
            flags_from_rows([{"id": "a", "is_suspicious": None}])

    def test_direct_execution_and_landing_requirement(self):
        self.assertEqual(execution_union({"a", "b"}, {"a", "c"}, {"d"}), {"a", "d"})

class BudgetCohortTests(unittest.TestCase):
    def test_valid_conditional_cohorts(self):
        validate_cohorts({"a", "b", "c"}, {"a", "b", "c"}, {"a"}, {"b", "c"}, {"a"})

    def test_short_cohort_must_match_selection(self):
        with self.assertRaises(ValueError):
            validate_cohorts({"a", "b"}, {"a", "b"}, {"b"}, {"a"}, {"a"})

    def test_long_cohort_must_cover_entire_complement(self):
        with self.assertRaises(ValueError):
            validate_cohorts({"a", "b", "c"}, {"a", "b", "c"}, {"a"}, {"b"}, {"a"})

if __name__ == "__main__":
    unittest.main()
