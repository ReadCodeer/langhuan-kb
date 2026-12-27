import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BENCH = REPO / "scripts" / "bench_search.py"


class BenchSearchIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory(prefix="lh-bench-test-")
        env = os.environ.copy()
        for key in (
            "KB_ROOT", "HERMES_KB_ROOT", "KB_SOURCE", "HERMES_KB_SOURCE",
            "KB_EXACT_BACKEND",
        ):
            env.pop(key, None)
        cls.completed = subprocess.run(
            [
                sys.executable, str(BENCH), "--docs", "7", "--rounds", "1",
                "--cold-rounds", "1", "--fetch-rounds", "1", "--timeout", "30",
                "--seed", "17", "--mode", "all",
            ],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=120,
        )
        if cls.completed.returncode != 0:
            raise AssertionError(cls.completed.stderr[-1000:] or cls.completed.stdout[-1000:])
        cls.result = json.loads(cls.completed.stdout)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_top_level_environment_and_dataset(self):
        result = self.result
        self.assertEqual(result["schema_version"], 2)
        self.assertEqual(result["docs"], 7)
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(result["mode"], "all")
        self.assertIn("init_ms", result)
        self.assertNotIn("search_exact_ms", result)

        env = result["environment"]
        required = {
            "python_version", "macos_version", "os_platform", "cpu_arch",
            "cpu_model", "physical_memory_bytes", "document_count",
            "document_total_size_bytes", "index_generation", "fts_backend",
            "trigram_status", "zvec_status", "query_backend_policy",
            "random_seed", "tested_at", "git_commit",
        }
        self.assertTrue(required.issubset(env))
        for key in required:
            self.assertIsNotNone(env[key], key)
        self.assertEqual(env["document_count"], 7)
        self.assertGreater(env["document_total_size_bytes"], 0)
        self.assertEqual(env["fts_backend"], "fts5")
        self.assertEqual(env["trigram_status"], "available")
        self.assertEqual(env["zvec_status"], "not_used")
        self.assertEqual(env["random_seed"], 17)

        dataset = result["dataset"]
        self.assertEqual(dataset["search_document_count"], 7)
        self.assertEqual(dataset["indexed_document_count"], 7)
        self.assertEqual(dataset["source_document_count"], 7)
        self.assertGreater(dataset["source_total_size_bytes"], 0)
        self.assertEqual(dataset["fetch_fixture_count"], 7)

    def test_search_samples_have_category_backend_generation_and_raw_precision(self):
        warm = self.result["raw_samples"]["search_warm"]
        cold = self.result["raw_samples"]["search_cold_start"]
        self.assertEqual(len(warm), 5)
        self.assertEqual(len(cold), 5)
        self.assertEqual([sample["sequence"] for sample in warm], [1, 2, 3, 4, 5])
        self.assertEqual([sample["sequence"] for sample in cold], [1, 2, 3, 4, 5])

        sample_fields = {
            "sample_id", "sequence", "query_id", "query_category", "query",
            "started_at", "relative_start_ms", "latency_ns", "latency_ms",
            "success", "timeout", "actual_backend", "fallback_used",
            "index_generation", "docs_count",
        }
        for sample in warm + cold:
            self.assertTrue(sample_fields.issubset(sample), sample_fields - set(sample))
            self.assertTrue(sample["success"])
            self.assertFalse(sample["timeout"])
            self.assertEqual(sample["docs_count"], 7)
            self.assertEqual(sample["index_generation"], self.result["environment"]["index_generation"])
            self.assertIsInstance(sample["latency_ns"], int)
            self.assertEqual(sample["latency_ms"], sample["latency_ns"] / 1_000_000)
            self.assertIn(sample["actual_backend"], {"trigram", "grep", "fts", "filename", "unknown"})
        self.assertTrue(any(
            sample["latency_ms"] != round(sample["latency_ms"], 2)
            for sample in warm + cold
        ))

        expected_backends = {
            "trigram_eligible": {"trigram"},
            "short_fallback": {"grep"},
            "chinese_multiword": {"grep"},
            "special_chars": {"trigram"},
            "case_boundary": {"grep"},
        }
        for phase in ("cold_start", "warm"):
            by_category = self.result["search"][phase]["by_category"]
            self.assertEqual(set(by_category), set(expected_backends))
            for category, expected in expected_backends.items():
                summary = by_category[category]
                self.assertEqual(summary["success_count"], 1)
                self.assertEqual(summary["failure_count"], 0)
                self.assertEqual(summary["timeout_count"], 0)
                self.assertIsNotNone(summary["p50_ms"])
                self.assertIsNotNone(summary["p95_ms"])
                self.assertEqual(
                    set(summary["actual_backend_distribution"]), expected, category
                )
                if category in {"short_fallback", "chinese_multiword", "case_boundary"}:
                    self.assertEqual(summary["fallback_distribution"], {"true": 1})
                else:
                    self.assertEqual(summary["fallback_distribution"], {"false": 1})

    def test_fetch_covers_types_sizes_ranges_and_cache_states(self):
        dataset = self.result["dataset"]
        fixtures = {item["document_id"]: item for item in dataset["fetch_fixtures"]}
        self.assertEqual(len(fixtures), 7)
        self.assertEqual({item["file_type"] for item in fixtures.values()},
                         {"markdown", "txt", "pdf"})
        self.assertEqual({item["size_bucket"] for item in fixtures.values()},
                         {"small", "medium", "large"})
        self.assertGreater(len({item["directory_group"] for item in fixtures.values()}), 1)
        for item in fixtures.values():
            self.assertGreater(item["size_bytes"], 0)

        fresh = self.result["raw_samples"]["fetch_fresh_process"]
        warm = self.result["raw_samples"]["fetch_warm"]
        self.assertEqual(len(fresh), 20)
        self.assertEqual(len(warm), 20)
        for sample in fresh + warm:
            required = {
                "sample_id", "sequence", "cache_state", "document_id",
                "file_type", "extension", "directory_group", "size_bucket",
                "size_bytes", "locator_id", "read_range", "docs_count",
                "index_generation", "started_at", "relative_start_ms",
                "latency_ns", "latency_ms", "success", "timeout", "error",
            }
            self.assertTrue(required.issubset(sample), required - set(sample))
            self.assertTrue(sample["success"], sample)
            self.assertFalse(sample["timeout"])
            fixture = fixtures[sample["document_id"]]
            self.assertEqual(sample["file_type"], fixture["file_type"])
            self.assertEqual(sample["size_bucket"], fixture["size_bucket"])
            self.assertEqual(sample["size_bytes"], fixture["size_bytes"])
            self.assertEqual(sample["cache_state"],
                             "fresh_process_fetch" if sample in fresh else "warm_fetch")
        self.assertIn("PDF", {item["file_type"].upper() for item in fixtures.values()})
        self.assertEqual({sample["read_range"] for sample in fresh + warm},
                         {"head", "middle", "tail", "page_1", "page_2"})
        self.assertGreater(len({sample["document_id"] for sample in fresh + warm}), 1)
        self.assertGreater(len({sample["directory_group"] for sample in fresh + warm}), 1)

        for phase_name in ("fresh_process", "warm"):
            phase = self.result["fetch"][phase_name]
            for key in ("overall", "by_file_type", "by_size_bucket", "by_read_range"):
                self.assertIn(key, phase)
            for stats in (phase["overall"], *phase["by_file_type"].values(),
                          *phase["by_size_bucket"].values(), *phase["by_read_range"].values()):
                for field in (
                    "fetch_p50_ms", "fetch_p95_ms", "fetch_max_ms",
                    "fetch_success_count", "fetch_failure_count",
                    "fetch_timeout_count", "fetch_sample_count",
                    "fetch_success_rate", "fetch_timeout_rate",
                ):
                    self.assertIn(field, stats)
            self.assertEqual(phase["overall"]["fetch_sample_count"], 20)
            self.assertEqual(phase["overall"]["fetch_success_count"], 20)
            self.assertEqual(phase["overall"]["fetch_timeout_count"], 0)
        self.assertEqual(self.result["search"]["warm"]["by_category"]
                         ["short_fallback"]["timeout_count"], 0)

    def test_output_contains_no_temp_paths_or_document_body(self):
        rendered = self.completed.stdout
        forbidden = [
            self.td.name,
            str(REPO),
            "/Users/",
            "/private/tmp/",
            "raw_text/",
            "raw_pdf/",
            "fetch/small/note.md",
            "small-markdown-padding",
            "large-markdown-padding",
        ]
        for value in forbidden:
            self.assertNotIn(value, rendered)


if __name__ == "__main__":
    unittest.main()
