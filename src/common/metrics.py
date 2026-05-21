"""Metrics collection and reporting."""

import random
import time
from collections import defaultdict
from typing import Dict, List, Optional
from threading import Lock


class BoundedHistogram:
    """Bounded histogram that stores count/sum/min/max + reservoir samples.

    Replaces the unbounded raw list approach to prevent memory pressure
    in long-running agents.
    """

    def __init__(self, max_samples: int = 1000):
        self.count: int = 0
        self.sum: float = 0.0
        self.min: float = float("inf")
        self.max: float = float("-inf")
        self._samples: List[float] = []
        self._max_samples: int = max_samples

    def observe(self, value: float) -> None:
        self.count += 1
        self.sum += value
        if value < self.min:
            self.min = value
        if value > self.max:
            self.max = value
        # Reservoir sampling: keep at most _max_samples values
        if len(self._samples) < self._max_samples:
            self._samples.append(value)
        else:
            idx = random.randint(0, self.count - 1)
            if idx < self._max_samples:
                self._samples[idx] = value

    @property
    def avg(self) -> float:
        return self.sum / self.count if self.count else 0.0

    def percentile(self, p: float) -> float:
        """Return approximate percentile from reservoir samples."""
        if not self._samples:
            return 0.0
        sorted_samples = sorted(self._samples)
        idx = int(len(sorted_samples) * p / 100)
        return sorted_samples[min(idx, len(sorted_samples) - 1)]

    def snapshot(self) -> Dict:
        return {
            "count": self.count,
            "sum": round(self.sum, 6),
            "min": round(self.min, 6) if self.min != float("inf") else 0.0,
            "max": round(self.max, 6) if self.max != float("-inf") else 0.0,
            "avg": round(self.avg, 6),
            "p50": round(self.percentile(50), 6),
            "p95": round(self.percentile(95), 6),
            "p99": round(self.percentile(99), 6),
        }


class MetricsCollector:
    def __init__(self, histogram_max_samples: int = 1000):
        self._lock = Lock()
        self._counters: Dict[str, int] = defaultdict(int)
        self._gauges: Dict[str, float] = {}
        self._histograms: Dict[str, BoundedHistogram] = defaultdict(
            lambda: BoundedHistogram(max_samples=histogram_max_samples)
        )
        self._timers: Dict[str, float] = {}

    def increment(self, metric: str, value: int = 1) -> None:
        with self._lock:
            self._counters[metric] += value

    def gauge(self, metric: str, value: float) -> None:
        with self._lock:
            self._gauges[metric] = value

    def observe(self, metric: str, value: float) -> None:
        with self._lock:
            self._histograms[metric].observe(value)

    def start_timer(self, metric: str) -> None:
        with self._lock:
            self._timers[metric] = time.time()

    def stop_timer(self, metric: str) -> float:
        with self._lock:
            if metric in self._timers:
                duration = time.time() - self._timers.pop(metric)
                self._histograms[metric].observe(duration)
                return duration
        return 0.0

    def snapshot(self) -> Dict:
        with self._lock:
            return {
                "counters": dict(self._counters),
                "gauges": dict(self._gauges),
                "histograms": {
                    k: h.snapshot() for k, h in self._histograms.items()
                },
            }

    def reset(self) -> None:
        """Reset all metrics to initial state."""
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._histograms.clear()
            self._timers.clear()


metrics = MetricsCollector()
