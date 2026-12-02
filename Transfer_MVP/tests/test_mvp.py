"""Contract, distance, ranking, and end-to-end tests for the approved terminal MVP."""
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from transfer_matcher.config import ROOT
from transfer_matcher.models import Fact, InputError
from transfer_matcher.mvp import SCHEMA_VERSION, load_mvp_dataset, match, zip_coverage
from transfer_matcher.mvp_explain import explain
from transfer_matcher.mvp_geo import ZipResolver, haversine_miles
from transfer_matcher.mvp_profile import choice_state, get_catalog


class MVPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = load_mvp_dataset(ROOT / "synthetic_transfer_test_data.xlsx")
        cls.resolver = ZipResolver.load()
        cls.demo = json.loads((ROOT / "examples" / "mvp_planning.json").read_text())["profile"]
        cls.first = next(p for p in cls.dataset.programs if p.program_id == "S01-P01")

    def match(self, profile=None, *, dataset=None, resolver=None, **changes):
        p = deepcopy(self.demo if profile is None else profile)
        p.update(changes)
        return match({"schema_version": SCHEMA_VERSION, "profile": p},
                     self.dataset if dataset is None else dataset,
                     self.resolver if resolver is None else resolver)

    @staticmethod
    def candidate(result, pid="S01-P01"):
        return next(p for p in result["candidates"] if p["program_id"] == pid)

    @staticmethod
    def check(candidate, rule):
        return next(row for row in candidate["checks"] if row["rule_id"] == rule)

    def subset(self, *programs):
        return replace(self.dataset, programs=list(programs))

    def variant(self, program_id="S01-P01", **facts):
        return replace(self.first, program_id=program_id, facts={**self.first.facts, **facts})

    def test_workbook_coverage_and_all_four_groups(self):
        report = zip_coverage(self.dataset, self.resolver)
        self.assertEqual((report["school_count"], report["mapped_count"]), (15, 15))
        self.assertEqual((report["census_mapped_count"], report["institutional_mapped_count"]), (14, 1))
        buffalo = next(row for row in report["schools"] if row["zip_code"] == "14260")
        self.assertEqual(buffalo["point"], (43.001, -78.790))
        self.assertEqual(buffalo["point_source"]["kind"], "institutional")
        result = self.match()
        self.assertTrue(result["synthetic"])
        self.assertEqual(result["counts"], {"recommended": 1, "planning": 6, "pending": 8, "excluded": 135})
        self.assertEqual(sum(result["counts"].values()), 150)
        self.assertAlmostEqual(self.candidate(result)["distance"]["miles"], 2.03266, places=4)
        self.assertEqual(self.candidate(result, "S02-P01")["distance"]["miles"], 0)
        distance = self.candidate(result, "S10-P01")["distance"]
        self.assertEqual(distance["status"], "known")
        self.assertEqual(distance["school_point_source"], buffalo["point_source"])
        self.assertEqual(get_catalog(self.dataset)["years"], [2027])

    def test_institutional_zip_fallback_preserves_census_priority_and_source(self):
        both = ZipResolver({"14260": (0, 0)}, "test", self.resolver.institutional)
        self.assertEqual(both.lookup("14260"), (0, 0))
        self.assertEqual(both.point_source("14260")["kind"], "census_zcta")
        self.assertEqual(self.resolver.distance("14260", "14260")["miles"], 0)
        result = self.match()
        details = explain(result, "S10-P01", "distance", "zh")
        self.assertTrue(any("Flint Entrance" in line for line in details["messages"]))
        self.assertTrue(any("buffalo.edu" in line for line in details["messages"]))

    def test_explicit_gpa_boundary_and_planning(self):
        for gpa, status, group in ((2.6, "pass", "recommended"), (2.59, "fail", "planning"),
                                   (0, "fail", "planning"), (None, "unknown", "pending")):
            with self.subTest(gpa=gpa):
                candidate = self.candidate(self.match(gpa=gpa))
                self.assertEqual(self.check(candidate, "gpa")["status"], status)
                self.assertEqual(candidate["group"], group)
        result = self.match(gpa=2.59)
        self.assertEqual(result["status"], "planning_available")
        answer = explain(result, "S01-P01", "planning", "zh")
        self.assertTrue(any("相差 0.01" in line for line in answer["messages"]))

    def test_baseline_freshman_without_academic_confirmation(self):
        result = self.match(gpa=4, academic_evidence=[])
        self.assertEqual(result["counts"], {"recommended": 0, "planning": 0, "pending": 15, "excluded": 135})
        result = self.match(gpa=4)
        self.assertEqual(result["counts"]["recommended"], 1)

    def test_transfer_no_is_excluded_only_for_applicable_year(self):
        profile = {"application_year": 2027}
        result = self.match(profile)
        self.assertEqual(self.candidate(result, "S06-P06")["group"], "excluded")
        result = self.match(profile, application_year=2028)
        row = self.candidate(result, "S06-P06")
        self.assertEqual(self.check(row, "transfer")["status"], "unknown")
        self.assertEqual(row["group"], "pending")

    def test_unknown_year_cannot_pass_unknown_data_year(self):
        variant = self.subset(self.variant(applicable_year=Fact()))
        row = self.candidate(self.match({}, dataset=variant))
        self.assertEqual(self.check(row, "cycle")["status"], "unknown")

    def test_credit_course_gap_and_empty_list_distinct(self):
        evidence = self.demo["academic_evidence"][0]
        partial = {**evidence, "confirmed_entry_credits": 29, "confirmed_completed_prerequisites": []}
        row = self.candidate(self.match(academic_evidence=[partial]))
        self.assertEqual(row["group"], "planning")
        self.assertEqual(row["academic_gaps"][0]["gap"], 1)
        self.assertEqual(row["academic_gaps"][1]["missing_course_codes"], ["ENG 101", "MAT 101"])
        pending = self.candidate(self.match(academic_evidence=[{**evidence, "confirmed_completed_prerequisites": None}]))
        self.assertEqual(pending["group"], "pending")

    def test_academic_fail_and_budget_unknown_or_failed_are_excluded(self):
        base = {"budget": {"hard_cap_usd": 6799.99}, "gpa": 2.59}
        row = self.candidate(self.match(**base, residency="in_state"))
        self.assertEqual((row["group"], self.check(row, "budget")["status"]), ("excluded", "fail"))
        row = self.candidate(self.match(**base))
        self.assertEqual((row["group"], self.check(row, "budget")["status"]), ("excluded", "unknown"))
        self.assertEqual(row["academic_gaps"][0]["gap"], 0.01)

    def test_budget_equal_hard_cap_and_no_school_rate_backfill(self):
        result = self.match(budget={"hard_cap_usd": 6800}, residency="in_state")
        row = self.candidate(result)
        self.assertEqual(self.check(row, "budget")["status"], "pass")
        self.assertEqual(row["group"], "recommended")
        self.assertIsNone(self.candidate(result, "S05-P01")["tuition"]["amount_usd"])
        self.assertEqual(self.candidate(result, "S05-P01")["group"], "pending")
        result = self.match(budget={"ideal_usd": 6600, "soft_limit_usd": 7000}, residency="in_state")
        score = next(s["value"] for s in self.candidate(result)["scores"] if s["criterion_id"] == "tuition")
        self.assertEqual(score, 50)

    def test_coverage_threshold_with_known_zero_and_no_preferences(self):
        kwargs = {"origin_zip": None, "region": choice_state("selected", ["city:Albany"]),
                  "distance": {"enabled": True}}
        row = self.candidate(self.match(**kwargs, weights={"major": 60, "geography": 60}))
        self.assertEqual(row["coverage"], 0.75)
        self.assertEqual(row["group"], "pending")
        row = self.candidate(self.match(**kwargs, weights={"major": 60, "geography": 40}))
        self.assertEqual(row["coverage"], 0.8)
        self.assertEqual(row["fit_score"], 75)
        self.assertEqual(row["group"], "recommended")
        row = self.candidate(self.match(weights={"major": 0}))
        self.assertIsNone(row["fit_score"])
        self.assertIsNone(row["coverage"])
        self.assertEqual(self.check(row, "major")["status"], "pass")

    def test_coverage_then_program_id_for_equal_fit(self):
        first = self.variant(delivery_mode=Fact())
        other = self.variant("S01-P02")
        other_evidence = {**self.demo["academic_evidence"][0], "program_id": other.program_id}
        profile = {**self.demo, "delivery": choice_state("selected", [other.known("delivery_mode")]),
                   "academic_evidence": [*self.demo["academic_evidence"], other_evidence]}
        subset = self.subset(first, other)
        self.assertEqual([x["program_id"] for x in self.match(profile, dataset=subset)["candidates"]],
                         ["S01-P02", "S01-P01"])
        profile["delivery"] = choice_state()
        expected = self.match(profile, dataset=subset)
        self.assertEqual([x["program_id"] for x in expected["candidates"]], ["S01-P01", "S01-P02"])
        self.assertEqual(expected, self.match(profile, dataset=self.subset(other, first)))

    def test_nyc_hybrid_and_online_enforced_separately(self):
        school = self.variant(delivery_mode=Fact("hybrid", "known"))
        subset = self.subset(school)
        kwargs = {"region": choice_state("selected", ["nyc"], required=True),
                  "delivery": choice_state("selected", ["online"], required=True)}
        row = self.candidate(self.match(dataset=subset, **kwargs))
        self.assertEqual(self.check(row, "region")["status"], "pass")
        self.assertEqual(self.check(row, "delivery")["status"], "fail")

    def test_empty_all_excluded_and_pending_status(self):
        only = self.subset(self.first)
        result = self.match(dataset=only, budget={"hard_cap_usd": 1}, residency="in_state")
        self.assertEqual((result["status"], result["exclusion_summary"]), ("all_excluded", {"budget": 1}))
        result = self.match(dataset=only, budget={"hard_cap_usd": 1})
        self.assertEqual(result["status"], "no_recommended")
        result = self.match({}, dataset=self.subset())
        self.assertEqual(result["status"], "no_candidates")

    def test_haversine_and_safe_geography_failures(self):
        self.assertAlmostEqual(haversine_miles((0, 0), (0, 1)), 69.09342, places=4)
        self.assertEqual(haversine_miles((0, 0), (0, 0)), 0)
        self.assertIsNotNone(self.resolver.lookup("02139"))
        with self.assertRaises(InputError):
            self.match(origin_zip="１２３４５")
        result = self.match(origin_zip="00000", distance={"enabled": True})
        self.assertEqual(self.candidate(result)["distance"]["reason_code"], "origin_zip_unmapped")
        self.assertNotIn("00000", json.dumps(result))
        result = self.match(resolver=ZipResolver())
        self.assertIn({"code": "GEO_DATA_UNAVAILABLE"}, result["warnings"])
        self.assertIsNone(self.candidate(result)["distance"]["miles"])

    def test_distance_score_boundaries(self):
        origin = (0, 0)
        for miles, value in ((0, 100), (12.5, 50), (25, 0), (30, 0)):
            point = (0, miles / haversine_miles(origin, (0, 1)))
            resolver = ZipResolver({"02139": origin, "10065": point}, "test")
            row = self.candidate(self.match(origin_zip="02139", distance={"enabled": True}, resolver=resolver))
            score = next(s["value"] for s in row["scores"] if s["criterion_id"] == "distance")
            self.assertAlmostEqual(score, value)
            self.assertEqual(row["group"], "recommended")

    def cli(self, script, *args, stdin=None):
        return subprocess.run([sys.executable, str(ROOT / script), *map(str, args)],
                              cwd=ROOT, capture_output=True, input=stdin, text=True, timeout=15,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=True)

    def test_zip_audit_counts_all_200_schools_including_those_without_programs(self):
        codes = ["10065"] * 196 + ["14260", "00000", None, "1426"]
        schools = [{"school_id": f"S{i:03}", "school_name": f"Test school {i}", "zip_code": zipcode}
                   for i, zipcode in enumerate(codes, 1)]
        programs = [{"program_id": f"P{i:03}", "school_id": school["school_id"], "major_name": "Test major"}
                    for i, school in enumerate(schools, 1) if i not in {196, 198, 199, 200}]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "dataset.json"
            path.write_text(json.dumps({"Schools": schools, "Programs": programs}), encoding="utf-8")
            result = json.loads(self.cli("run_transfer_mvp_en.py", "--data", path, "--zip-audit").stdout)
        self.assertEqual((result["school_count"], result["mapped_count"]), (200, 197))
        self.assertEqual(result["coverage_rate"], 0.985)
        self.assertEqual(result["schools_without_program_count"], 4)
        self.assertEqual(result["status_counts"], {"mapped": 197, "unmapped": 1, "school_zip_missing": 1,
                                                   "school_zip_invalid": 1, "geo_data_unavailable": 0})
        self.assertEqual(result["review"], {
            "unmapped_zip_codes": [{"zip_code": "00000", "school_ids": ["S198"]}],
            "missing_zip_school_ids": ["S199"],
            "invalid_zip_school_ids": ["S200"],
        })
        self.assertEqual(len(result["schools"]), 200)
        self.assertEqual(result["schools"][195]["program_count"], 0)
        self.assertEqual(result["schools"][195]["status"], "mapped")

    def test_batch_language_independence_and_stable_output(self):
        args = ["--profile", ROOT / "examples" / "mvp_planning.json", "--json"]
        zh = self.cli("run_transfer_mvp.py", *args)
        en = self.cli("run_transfer_mvp_en.py", *args)
        self.assertEqual(zh.stdout, en.stdout)
        result = json.loads(zh.stdout)
        self.assertEqual(result["counts"]["planning"], 6)
        self.assertNotIn("origin_zip", result)
        self.assertNotIn("profile", result)

    def test_interactive_new_student_checks_plan_and_edits(self):
        answers = ["1", "4", "y", "", "2.59", "?", "?", "10010", "n", "?", "?", "?", "n", "y",
                   "1", "S01-P01", "9", "2", "2", "", "2.60", "7",
                   "2", "2", "", "2.60", "6", "y", "6"]
        zh = self.cli("run_transfer_mvp.py", stdin="\n".join(answers) + "\n").stdout
        self.assertIn("【虚构测试数据】", zh)
        self.assertIn("转学规划 (8)", zh)
        self.assertIn("当前 2.59，门槛 2.6，相差 0.01", zh)
        self.assertIn("转学规划 (6)", zh)
        self.assertEqual(zh.count("转学规划 (6)"), 1)

    def test_english_comparing_and_exploring_branches(self):
        for branch, choices, text in (("2", ["4,5", "n"], "I am comparing majors"),
                                      ("3", ["1", "1", "n"], "Majors to consider")):
            answers = [branch, *choices, "", "?", "?", "0", "?", "n", "?", "?", "?", "n", "y", "6"]
            output = self.cli("run_transfer_mvp_en.py", stdin="\n".join(answers) + "\n").stdout
            self.assertIn(text, output)
            self.assertIn("Needs verification (149)", output)

    def test_interactive_academic_confirmation_moves_a_candidate_back_to_recommended(self):
        answers = ["y", "3", "S01-P01", "y", "29", "0", "y",
                   "3", "S01-P01", "y", "30", "ENG101; MAT101", "y", "6"]
        output = self.cli("run_transfer_mvp_en.py", "--profile", ROOT / "examples" / "mvp_planning.json",
                          "--interactive", stdin="\n".join(answers) + "\n").stdout
        self.assertEqual(output.count("Recommendations (1)"), 2)
        self.assertIn("Transfer planning (7)", output)
        self.assertIn("Current 29, required 30, gap 1", output)

    def test_bad_profile_redacts_private_input(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "profile.json"
            path.write_text(json.dumps({"schema_version": SCHEMA_VERSION, "profile": {"origin_zip": "123456"}}))
            with self.assertRaises(subprocess.CalledProcessError) as error:
                self.cli("run_transfer_mvp_en.py", "--profile", path, "--json")
        public = json.loads(error.exception.stdout)["error"]
        self.assertEqual(public["code"], "INPUT_INVALID")
        self.assertEqual(public["details"]["field_path"], "origin_zip")
        self.assertNotIn("123456", error.exception.stdout)
