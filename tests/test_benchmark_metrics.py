import signal
import sys
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import bench_metrics  # noqa: E402
import bench_search  # noqa: E402


class BenchmarkMetricsTest(unittest.TestCase):
    def test_nearest_rank_percentile(self):
        values = [30.0, 10.0, 20.0, 40.0]
        self.assertEqual(bench_metrics.nearest_rank_percentile(values, 0.50), 20.0)
        self.assertEqual(bench_metrics.nearest_rank_percentile(values, 0.95), 40.0)
        self.assertEqual(bench_metrics.nearest_rank_percentile([1, 2, 3], 1.0), 3)
        self.assertEqual(bench_metrics.nearest_rank_percentile(list(range(1, 101)), 0.95), 95)
        self.assertIsNone(bench_metrics.nearest_rank_percentile([], 0.50))
        self.assertEqual(values, [30.0, 10.0, 20.0, 40.0])
        with self.assertRaises(ValueError):
            bench_metrics.nearest_rank_percentile([1], 0)

    def test_summary_separates_success_failure_and_timeout(self):
        samples = [
            {"success": True, "timeout": False, "latency_ms": 12.345678},
            {"success": True, "timeout": False, "latency_ms": 20.5},
            {"success": True, "timeout": False, "latency_ms": 15.25},
            {"success": False, "timeout": False, "latency_ms": 4.0},
            {"success": False, "timeout": True, "latency_ms": 100.0},
        ]
        summary = bench_metrics.summarize_samples(samples)
        self.assertEqual(summary["total_samples"], 5)
        self.assertEqual(summary["success_count"], 3)
        self.assertEqual(summary["failure_count"], 1)
        self.assertEqual(summary["timeout_count"], 1)
        self.assertAlmostEqual(summary["success_rate"], 0.6)
        self.assertAlmostEqual(summary["failure_rate"], 0.2)
        self.assertAlmostEqual(summary["timeout_rate"], 0.2)
        self.assertEqual(summary["min_ms"], 12.345678)
        self.assertEqual(summary["p50_ms"], 15.25)
        self.assertEqual(summary["p95_ms"], 20.5)
        self.assertEqual(summary["max_ms"], 20.5)

    def test_no_success_samples_have_null_percentiles(self):
        summary = bench_metrics.summarize_samples([
            {"success": False, "timeout": True, "latency_ms": 50.0},
            {"success": False, "timeout": False, "latency_ms": 3.0},
        ])
        self.assertEqual(summary["total_samples"], 2)
        self.assertEqual(summary["success_count"], 0)
        self.assertEqual(summary["timeout_count"], 1)
        self.assertEqual(summary["failure_count"], 1)
        self.assertEqual(summary["success_rate"], 0.0)
        self.assertIsNone(summary["p50_ms"])
        self.assertIsNone(summary["p95_ms"])
        self.assertIsNone(summary["max_ms"])

    def test_empty_summary_uses_none_for_rates(self):
        summary = bench_metrics.summarize_samples([])
        self.assertEqual(summary["total_samples"], 0)
        self.assertIsNone(summary["success_rate"])
        self.assertIsNone(summary["timeout_rate"])
        self.assertIsNone(summary["p50_ms"])

    def test_fetch_statistics_uses_required_field_names(self):
        stats = bench_metrics.fetch_statistics([
            {"success": True, "timeout": False, "latency_ms": 1.1},
            {"success": False, "timeout": True, "latency_ms": 9.9},
        ])
        for key in (
            "fetch_p50_ms", "fetch_p95_ms", "fetch_max_ms",
            "fetch_success_count", "fetch_failure_count", "fetch_timeout_count",
            "fetch_sample_count", "fetch_success_rate", "fetch_timeout_rate",
        ):
            self.assertIn(key, stats)
        self.assertEqual(stats["fetch_sample_count"], 2)
        self.assertEqual(stats["fetch_success_count"], 1)
        self.assertEqual(stats["fetch_timeout_count"], 1)
        self.assertEqual(stats["fetch_p50_ms"], 1.1)

    def test_search_summary_reports_unmet_target_and_keeps_failures_visible(self):
        samples = [
            {
                "query_category": "short_fallback",
                "success": True,
                "timeout": False,
                "latency_ms": 12.5,
                "actual_backend": "grep",
                "fallback_used": True,
            },
            {
                "query_category": "short_fallback",
                "success": False,
                "timeout": True,
                "latency_ms": 100.0,
                "actual_backend": "unknown",
                "fallback_used": None,
            },
        ]
        summary = bench_search._search_phase_summary(
            samples, target_valid=2, max_attempts=2, metric="warm_search_latency_ms",
        )
        short = summary["by_category"]["short_fallback"]
        self.assertEqual(short["success_count"], 1)
        self.assertEqual(short["timeout_count"], 1)
        self.assertEqual(short["p50_ms"], 12.5)
        self.assertFalse(short["target_met"])
        self.assertEqual(short["unmet_reason"], "max_attempts_reached")
        self.assertEqual(short["actual_backend_distribution"], {"grep": 1, "unknown": 1})
        self.assertEqual(short["fallback_distribution"], {"true": 1, "unknown": 1})
        self.assertFalse(summary["all_targets_met"])

    @unittest.skipUnless(
        hasattr(signal, "SIGALRM") and hasattr(signal, "setitimer"),
        "SIGALRM timers are unavailable on this platform",
    )
    def test_time_limit_interrupts_and_clears_timer(self):
        with self.assertRaises(bench_metrics.BenchmarkTimeout):
            with bench_metrics.time_limit(0.02):
                time.sleep(0.20)
        # A cleared timer must not fire after the context exits.
        time.sleep(0.03)


if __name__ == "__main__":
    unittest.main()
