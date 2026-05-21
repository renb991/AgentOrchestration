"""Tests for bounded histogram — regression test for Issue #982.

Verifies that MetricsCollector.histograms use bounded storage
and do not grow unboundedly with observation count.
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from common.metrics import MetricsCollector, BoundedHistogram


class TestBoundedHistogram:
    """Direct tests for the BoundedHistogram class."""

    def test_basic_observe(self):
        h = BoundedHistogram(max_samples=100)
        h.observe(1.0)
        h.observe(2.0)
        h.observe(3.0)
        assert h.count == 3
        assert h.sum == 6.0
        assert h.min == 1.0
        assert h.max == 3.0
        assert h.avg == 2.0

    def test_bounded_storage(self):
        """Core regression: histogram must NOT store more than max_samples raw values."""
        max_samples = 50
        h = BoundedHistogram(max_samples=max_samples)

        # Observe 10,000 values
        for i in range(10000):
            h.observe(float(i))

        # Count/sum/min/max should reflect ALL observations
        assert h.count == 10000
        assert h.sum == sum(range(10000))
        assert h.min == 0.0
        assert h.max == 9999.0
        assert abs(h.avg - 4999.5) < 0.01

        # But internal storage must be bounded!
        assert len(h._samples) <= max_samples, (
            f"Storage leaked: {len(h._samples)} samples stored, "
            f"expected <= {max_samples}"
        )

    def test_percentiles(self):
        h = BoundedHistogram(max_samples=1000)
        for i in range(1000):
            h.observe(float(i))
        # p50 should be around 500
        p50 = h.percentile(50)
        assert 400 <= p50 <= 600, f"p50={p50}, expected ~500"
        # p99 should be around 990
        p99 = h.percentile(99)
        assert 900 <= p99 <= 1000, f"p99={p99}, expected ~990"

    def test_snapshot_format(self):
        h = BoundedHistogram(max_samples=100)
        h.observe(1.0)
        h.observe(2.0)
        snap = h.snapshot()
        assert snap["count"] == 2
        assert snap["sum"] == 3.0
        assert snap["min"] == 1.0
        assert snap["max"] == 2.0
        assert snap["avg"] == 1.5
        assert "p50" in snap
        assert "p95" in snap
        assert "p99" in snap

    def test_empty_histogram(self):
        h = BoundedHistogram()
        snap = h.snapshot()
        assert snap["count"] == 0
        assert snap["avg"] == 0.0

    def test_single_value(self):
        h = BoundedHistogram()
        h.observe(42.0)
        assert h.count == 1
        assert h.min == 42.0
        assert h.max == 42.0
        assert h.avg == 42.0


class TestMetricsCollectorIntegration:
    """Integration tests for MetricsCollector with bounded histograms."""

    def test_observe_does_not_leak_memory(self):
        """Regression: collector histograms must not grow unboundedly."""
        mc = MetricsCollector(histogram_max_samples=100)

        for i in range(5000):
            mc.observe("latency", float(i))

        snap = mc.snapshot()
        hist = snap["histograms"]["latency"]
        assert hist["count"] == 5000
        assert hist["min"] == 0.0
        assert hist["max"] == 4999.0
        # Internal storage is bounded
        internal = mc._histograms["latency"]
        assert len(internal._samples) <= 100

    def test_multiple_histograms_independent(self):
        mc = MetricsCollector(histogram_max_samples=50)
        for i in range(200):
            mc.observe("a", float(i))
            mc.observe("b", float(i * 2))

        snap = mc.snapshot()
        assert snap["histograms"]["a"]["count"] == 200
        assert snap["histograms"]["b"]["count"] == 200
        assert snap["histograms"]["b"]["max"] == 398.0

    def test_timer_uses_bounded_histogram(self):
        mc = MetricsCollector(histogram_max_samples=10)
        for _ in range(50):
            mc.start_timer("req")
            mc.stop_timer("req")

        snap = mc.snapshot()
        assert snap["histograms"]["req"]["count"] == 50
        assert len(mc._histograms["req"]._samples) <= 10

    def test_reset_clears_all(self):
        mc = MetricsCollector()
        mc.increment("counter")
        mc.gauge("gauge", 1.0)
        mc.observe("hist", 1.0)
        mc.start_timer("t")
        mc.reset()
        snap = mc.snapshot()
        assert snap["counters"] == {}
        assert snap["gauges"] == {}
        assert snap["histograms"] == {}

    def test_snapshot_thread_safety(self):
        """Multiple threads observing the same metric should not crash."""
        import threading
        mc = MetricsCollector(histogram_max_samples=100)
        errors = []

        def worker():
            try:
                for _ in range(200):
                    mc.observe("shared", 1.0)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, f"Thread safety errors: {errors}"
        snap = mc.snapshot()
        assert snap["histograms"]["shared"]["count"] == 800
        assert len(mc._histograms["shared"]._samples) <= 100


if __name__ == "__main__":
    import traceback
    passed = 0
    failed = 0

    for cls in [TestBoundedHistogram, TestMetricsCollectorIntegration]:
        for name in dir(cls):
            if name.startswith("test_"):
                test = getattr(cls(), name)
                try:
                    test()
                    print(f"  PASS: {cls.__name__}.{name}")
                    passed += 1
                except Exception as e:
                    print(f"  FAIL: {cls.__name__}.{name}")
                    traceback.print_exc()
                    failed += 1

    print(f"\n{'='*50}")
    print(f"Results: {passed} passed, {failed} failed")
    if failed:
        sys.exit(1)
