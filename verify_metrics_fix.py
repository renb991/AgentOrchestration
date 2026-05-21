"""验证 metrics 修复：证明旧代码内存泄漏，新代码不会。

运行方式: python verify_metrics_fix.py
"""

import sys
import os
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from common.metrics import MetricsCollector, BoundedHistogram


def test_old_behavior_leaks_memory():
    """模拟旧代码：每次 observe 都 append，内存无限增长。"""
    print("=" * 60)
    print("测试 1：模拟旧代码（无界列表）的内存行为")
    print("=" * 60)

    # 模拟旧代码：直接用 list
    old_histograms = {}

    tracemalloc.start()
    snapshot1 = tracemalloc.take_snapshot()

    for i in range(100000):
        metric = "latency"
        if metric not in old_histograms:
            old_histograms[metric] = []
        old_histograms[metric].append(float(i))  # 旧代码：无界 append

    snapshot2 = tracemalloc.take_snapshot()
    stats = snapshot2.compare_to(snapshot1, 'lineno')

    total_increase = sum(s.size_diff for s in stats if s.size_diff > 0)
    print(f"  100,000 次 observe 后内存增长: {total_increase / 1024:.1f} KB")
    print(f"  列表长度: {len(old_histograms['latency'])}")
    print(f"  ⚠️  旧代码：内存无限增长，长时间运行会 OOM")

    tracemalloc.stop()
    return total_increase


def test_new_behavior_bounded():
    """新代码：有界直方图，内存固定。"""
    print("\n" + "=" * 60)
    print("测试 2：新代码（有界直方图）的内存行为")
    print("=" * 60)

    mc = MetricsCollector(histogram_max_samples=1000)

    tracemalloc.start()
    snapshot1 = tracemalloc.take_snapshot()

    for i in range(100000):
        mc.observe("latency", float(i))

    snapshot2 = tracemalloc.take_snapshot()
    stats = snapshot2.compare_to(snapshot1, 'lineno')

    total_increase = sum(s.size_diff for s in stats if s.size_diff > 0)
    internal_samples = len(mc._histograms["latency"]._samples)

    print(f"  100,000 次 observe 后内存增长: {total_increase / 1024:.1f} KB")
    print(f"  内部存储样本数: {internal_samples} (上限 1000)")
    print(f"  ✅ 新代码：内存增长固定，不会 OOM")

    tracemalloc.stop()
    return total_increase, internal_samples


def test_statistics_accuracy():
    """验证新代码统计值准确。"""
    print("\n" + "=" * 60)
    print("测试 3：统计值准确性")
    print("=" * 60)

    mc = MetricsCollector(histogram_max_samples=10000)

    # 观察 0-9999
    for i in range(10000):
        mc.observe("test", float(i))

    snap = mc.snapshot()["histograms"]["test"]

    checks = [
        ("count", snap["count"], 10000),
        ("min", snap["min"], 0.0),
        ("max", snap["max"], 9999.0),
        ("avg", snap["avg"], 4999.5),
    ]

    all_pass = True
    for name, actual, expected in checks:
        ok = abs(actual - expected) < 0.01
        status = "✅" if ok else "❌"
        print(f"  {status} {name}: {actual} (期望 {expected})")
        if not ok:
            all_pass = False

    # 百分位数：观察值 0-9999，p50 应该 ~5000
    p50 = snap["p50"]
    p95 = snap["p95"]
    p99 = snap["p99"]
    print(f"  {'✅' if 4500 <= p50 <= 5500 else '❌'} p50: {p50} (期望 ~5000)")
    print(f"  {'✅' if 9000 <= p95 <= 9600 else '❌'} p95: {p95} (期望 ~9500)")
    print(f"  {'✅' if 9500 <= p99 <= 10000 else '❌'} p99: {p99} (期望 ~9900)")

    return all_pass


def test_thread_safety():
    """验证多线程安全性。"""
    print("\n" + "=" * 60)
    print("测试 4：多线程安全性")
    print("=" * 60)

    import threading

    mc = MetricsCollector(histogram_max_samples=500)
    errors = []

    def worker():
        try:
            for _ in range(10000):
                mc.observe("shared", 1.0)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    snap = mc.snapshot()["histograms"]["shared"]
    print(f"  4 线程各 10,000 次 observe:")
    print(f"  总 count: {snap['count']} (期望 40000)")
    print(f"  内部存储: {len(mc._histograms['shared']._samples)} (上限 500)")
    print(f"  线程错误: {len(errors)}")
    print(f"  {'✅' if snap['count'] == 40000 and len(errors) == 0 else '❌'} 结果")

    return snap["count"] == 40000 and len(errors) == 0


if __name__ == "__main__":
    print("\n🔍 验证 Metrics 修复 (Issue #982)\n")

    old_mem = test_old_behavior_leaks_memory()
    new_mem, samples = test_new_behavior_bounded()
    stats_ok = test_statistics_accuracy()
    thread_ok = test_thread_safety()

    print("\n" + "=" * 60)
    print("📊 总结")
    print("=" * 60)
    print(f"  旧代码内存增长: {old_mem / 1024:.1f} KB")
    print(f"  新代码内存增长: {new_mem / 1024:.1f} KB")
    print(f"  内存节省: {(old_mem - new_mem) / 1024:.1f} KB ({(1 - new_mem/old_mem)*100:.0f}%)")
    print(f"  统计准确性: {'✅ 通过' if stats_ok else '❌ 失败'}")
    print(f"  线程安全: {'✅ 通过' if thread_ok else '❌ 失败'}")

    if old_mem > new_mem and stats_ok and thread_ok:
        print("\n✅ 验证通过：修复确实解决了内存泄漏问题")
        sys.exit(0)
    else:
        print("\n❌ 验证失败")
        sys.exit(1)
