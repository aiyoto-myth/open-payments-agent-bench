"""End-to-end determinism and artifact schema tests for benchmark.run_all."""

from __future__ import annotations

import json
import pathlib

from benchmark.run_all import run_benchmark_suite


def test_end_to_end_benchmark_suite_artifacts_and_invariants(tmp_path: pathlib.Path) -> None:
    summary = run_benchmark_suite(tmp_path, seed=20270117)

    expected_files = [
        "exp1_control_plane.csv",
        "exp2_ilp_stream.csv",
        "exp3_idempotency_audit.csv",
        "exp4_quote_lock_fx.csv",
        "exp5_rail_fee_comparison.csv",
        "benchmark_results.json",
        "SUMMARY_TABLES.md",
    ]
    for fname in expected_files:
        fpath = tmp_path / fname
        assert fpath.exists() and fpath.stat().st_size > 100

    assert summary["key_invariants"]["all_stream_sessions_value_conserved"] is True
    assert summary["key_invariants"]["all_idempotent_duplicate_debits_zero"] is True
    assert summary["key_invariants"]["total_sha256_hashlock_verifications"] > 100
    assert summary["key_invariants"]["total_rfc9421_signed_requests"] > 1000
    # Must stay lightweight (< 10 seconds CPU rule)
    assert summary["runtime_seconds"] < 10.0


def test_deterministic_reproducibility_across_runs(tmp_path: pathlib.Path) -> None:
    d1 = tmp_path / "run1"
    d2 = tmp_path / "run2"
    r1 = run_benchmark_suite(d1, seed=20270117)
    r2 = run_benchmark_suite(d2, seed=20270117)

    # Compare all non-timing deterministic outputs
    assert r1["exp2_ilp_stream"] == r2["exp2_ilp_stream"]
    assert r1["exp3_idempotency_audit"] == r2["exp3_idempotency_audit"]
    assert r1["exp4_quote_lock_fx"] == r2["exp4_quote_lock_fx"]
    assert r1["exp5_rail_fee_comparison"] == r2["exp5_rail_fee_comparison"]
    assert r1["sdg_3pct_crossover_usd"] == r2["sdg_3pct_crossover_usd"]

    # JSON output must be valid and parseable
    parsed = json.loads((d1 / "benchmark_results.json").read_text(encoding="utf-8"))
    assert parsed["counts"] == r1["counts"]
