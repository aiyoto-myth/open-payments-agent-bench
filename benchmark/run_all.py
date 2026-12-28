"""Deterministic end-to-end runner for open-payments-agent-bench.

Generates reproducible CSV, JSON, and Markdown summary tables under `results/`
in <2 seconds on a single CPU core.
"""

from __future__ import annotations

import csv
import dataclasses
import json
import pathlib
import time
from typing import Any, Dict, List

from benchmark.corridors import CORRIDORS, WORKLOADS
from benchmark.ilp_stream_engine import simulate_stream_transfer
from benchmark.op_control_plane import simulate_control_plane
from benchmark.settlement_verifier import (
    find_sdg_crossover_usd,
    run_idempotency_audit,
    run_quote_lock_sensitivity,
    run_rail_fee_comparison,
)

DEFAULT_SEED = 20270117


def _write_csv(path: pathlib.Path, rows: List[Any]) -> None:
    if not rows:
        return
    dicts = [dataclasses.asdict(r) for r in rows]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(dicts[0].keys()))
        writer.writeheader()
        writer.writerows(dicts)


def run_benchmark_suite(output_dir: pathlib.Path, seed: int = DEFAULT_SEED) -> Dict[str, Any]:
    """Run all five empirical experiments and write CSV/JSON/Markdown artifacts."""
    t0 = time.perf_counter()
    output_dir.mkdir(parents=True, exist_ok=True)

    # Experiment 1: Open Payments Control Plane Overhead (S1 vs S2 vs S3)
    cp_rows = []
    for corridor in CORRIDORS.values():
        for workload in WORKLOADS:
            for strat in ("S1_PER_TX_INTERACTIVE", "S2_BOUNDED_RECURRING", "S3_SESSION_STREAM"):
                cp_rows.append(simulate_control_plane(corridor, workload, strat, seed=seed))
    _write_csv(output_dir / "exp1_control_plane.csv", cp_rows)

    # Experiment 2: ILPv4 + STREAM Packet Sizing, F08/T04/R00 Dynamics & Liquidity
    stream_rows = []
    for corridor in CORRIDORS.values():
        for amount_usd in (0.40, 2.50, 15.00):
            stream_rows.append(
                simulate_stream_transfer(corridor, target_amount_usd=amount_usd, initial_packet_usd=1.0, seed=seed)
            )
    _write_csv(output_dir / "exp2_ilp_stream.csv", stream_rows)

    # Experiment 3: Idempotency & Retry Failure-Mode Audit
    idemp_rows = []
    for corridor in CORRIDORS.values():
        for p_ambig in (0.01, 0.05, 0.10):
            idemp_rows.append(run_idempotency_audit(corridor, ambiguous_timeout_prob=p_ambig, trials=1000, seed=seed))
    _write_csv(output_dir / "exp3_idempotency_audit.csv", idemp_rows)

    # Experiment 4: Quote-Lock Window vs. FX Volatility Sensitivity
    quote_rows = []
    for corridor in CORRIDORS.values():
        quote_rows.extend(run_quote_lock_sensitivity(corridor, trials=1000, seed=seed))
    _write_csv(output_dir / "exp4_quote_lock_fx.csv", quote_rows)

    # Experiment 5: Effective Fee-Floor & UN SDG 10.c (3.0%) Crossover Analysis
    fee_rows = []
    crossovers: Dict[str, Dict[str, Any]] = {}
    for corridor in CORRIDORS.values():
        fee_rows.extend(run_rail_fee_comparison(corridor))
        crossovers[corridor.corridor_id] = find_sdg_crossover_usd(corridor, target_pct=3.0)
    _write_csv(output_dir / "exp5_rail_fee_comparison.csv", fee_rows)

    elapsed_s = round(time.perf_counter() - t0, 3)

    summary = {
        "benchmark_version": "0.1.0",
        "seed": seed,
        "runtime_seconds": elapsed_s,
        "corridors": list(CORRIDORS.keys()),
        "workloads": [w.workload_id for w in WORKLOADS],
        "counts": {
            "exp1_control_plane_rows": len(cp_rows),
            "exp2_ilp_stream_rows": len(stream_rows),
            "exp3_idempotency_rows": len(idemp_rows),
            "exp4_quote_lock_rows": len(quote_rows),
            "exp5_fee_comparison_rows": len(fee_rows),
        },
        "sdg_3pct_crossover_usd": crossovers,
        "key_invariants": {
            "all_stream_sessions_value_conserved": all(r.value_conserved for r in stream_rows),
            "all_idempotent_duplicate_debits_zero": all(r.idempotent_duplicate_debits == 0 for r in idemp_rows),
            "total_sha256_hashlock_verifications": sum(r.hashlock_verifications for r in stream_rows),
            "total_rfc9421_signed_requests": sum(r.rfc9421_signed_requests for r in cp_rows),
        },
        "exp1_control_plane": [dataclasses.asdict(r) for r in cp_rows],
        "exp2_ilp_stream": [dataclasses.asdict(r) for r in stream_rows],
        "exp3_idempotency_audit": [dataclasses.asdict(r) for r in idemp_rows],
        "exp4_quote_lock_fx": [dataclasses.asdict(r) for r in quote_rows],
        "exp5_rail_fee_comparison": [dataclasses.asdict(r) for r in fee_rows],
    }

    with (output_dir / "benchmark_results.json").open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    _write_markdown_tables(output_dir / "SUMMARY_TABLES.md", cp_rows, stream_rows, idemp_rows, quote_rows, fee_rows, crossovers, elapsed_s)
    return summary


def _write_markdown_tables(
    path: pathlib.Path,
    cp_rows: List[Any],
    stream_rows: List[Any],
    idemp_rows: List[Any],
    quote_rows: List[Any],
    fee_rows: List[Any],
    crossovers: Dict[str, Any],
    elapsed_s: float,
) -> None:
    lines: List[str] = [
        "# Empirical Benchmark Summary Tables (`open-payments-agent-bench`)",
        "",
        f"Deterministic run (`seed=20270117`), completed in **{elapsed_s:.3f} s**.",
        "",
        "## Table 1: Open Payments Control-Plane Amortization (Workload W1: $0.002 x 200 calls)",
        "",
        "| Corridor | Strategy | RTTs/Call | Mean Ctrl Latency (ms) | SLA Violation Rate | Infra Overhead (% of $0.002) |",
        "| :--- | :--- | ---: | ---: | ---: | ---: |",
    ]
    for r in cp_rows:
        if r.workload_id == "W1_SUBCENT_API":
            lines.append(
                f"| {r.corridor_id} | `{r.strategy}` | {r.rtts_per_call:.3f} | "
                f"{r.mean_control_latency_per_call_ms:.2f} | {r.sla_violation_rate*100:.1f}% | "
                f"{r.infra_overhead_pct_of_value:.2f}% |"
            )

    lines.extend([
        "",
        "## Table 2: ILPv4 + STREAM Packet Sizing & Liquidity Dynamics ($15.00 Transfer)",
        "",
        "| Corridor | Hops | Packets Fulfilled | F08 Rejects | T04 Rejects | R00 Rejects | Goodput | Stream Time (ms) | Effective Spread (bps) | Value Conserved |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ])
    for r in stream_rows:
        if abs(r.target_amount_usd - 15.00) < 1e-6:
            hops = CORRIDORS[r.corridor_id].hops
            lines.append(
                f"| {r.corridor_id} | {hops} | {r.packets_fulfilled} | {r.rejects_f08} | "
                f"{r.rejects_t04} | {r.rejects_r00} | {r.goodput_ratio*100:.1f}% | "
                f"{r.total_stream_time_ms:.1f} | {r.effective_spread_bps:.2f} | {r.value_conserved} |"
            )

    lines.extend([
        "",
        "## Table 3: Autonomous Retry Idempotency Audit (5% Ambiguous HTTP Timeout, n=1,000 trials)",
        "",
        "| Corridor | Naive Duplicate Rate | Naive Excess Spend | Idempotent Duplicate Rate | Stale-Quote Aborts Guarded |",
        "| :--- | ---: | ---: | ---: | ---: |",
    ])
    for r in idemp_rows:
        if abs(r.ambiguous_timeout_prob - 0.05) < 1e-9:
            lines.append(
                f"| {r.corridor_id} | {r.naive_duplicate_rate_pct:.2f}% | +{r.naive_excess_spend_pct:.2f}% | "
                f"**{r.idempotent_duplicate_rate_pct:.2f}%** | {r.stale_quote_aborts_prevented} |"
            )

    lines.extend([
        "",
        "## Table 4: Quote-Lock Window vs. Adverse-Selection FX Spread (`EUR_NGN` & `USD_KES`)",
        "",
        "| Corridor | Daily Vol | Quote Lock (s) | Base Spread (bps) | Hedging Spread (bps) | Total Spread (bps) | Expiry Abort Rate |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for r in quote_rows:
        if r.corridor_id in ("USD_KES", "EUR_NGN"):
            lines.append(
                f"| {r.corridor_id} | {r.daily_fx_vol_pct:.2f}% | {r.quote_lock_s:.0f}s | "
                f"{r.base_spread_bps:.1f} | {r.hedging_spread_bps:.2f} | {r.total_quoted_spread_bps:.2f} | "
                f"{r.agent_expiry_abort_rate_pct:.2f}% |"
            )

    lines.extend([
        "",
        "## Table 5: Effective Take-Rate (%) & UN SDG 10.c (<=3.0%) Minimum Viable Payment Crossover",
        "",
        "| Corridor | Card Rail Min for <=3% | Legacy RPW Min for <=3% | Open Payments S1 Min | Open Payments S2 Min | Open Payments+STREAM S3 Min | S3 Take-Rate at $0.05 | S3 Take-Rate at $15.00 |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    fee_lookup = {(r.corridor_id, r.payment_usd): r for r in fee_rows}
    for cid, cx in crossovers.items():
        def fmt(v: Any) -> str:
            return "Impossible (>3% floor)" if v is None else f"${v:.4f}"
        f05 = fee_lookup[(cid, 0.05)].op_s3_stream_pct
        f15 = fee_lookup[(cid, 15.00)].op_s3_stream_pct
        lines.append(
            f"| {cid} | {fmt(cx['card_rail_min_usd'])} | {fmt(cx['legacy_rpw_min_usd'])} | "
            f"{fmt(cx['op_s1_min_usd'])} | {fmt(cx['op_s2_min_usd'])} | **{fmt(cx['op_s3_stream_min_usd'])}** | "
            f"{f05:.3f}% | {f15:.3f}% |"
        )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    res = run_benchmark_suite(repo_root / "results")
    print(
        f"Benchmark complete in {res['runtime_seconds']}s | "
        f"invariants={res['key_invariants']}"
    )
