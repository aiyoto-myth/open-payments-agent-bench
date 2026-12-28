"""Settlement Failure-Mode Verifier, Idempotency Audit, FX Sensitivity, & Inclusion Fee-Floor Model.

Three empirical experiments:
  1. Idempotency & Retry Semantics Audit:
     Measures duplicate-debit risk under ambiguous HTTP timeouts with and without
     deterministic Open Payments idempotency keys & quote-expiry enforcement.
  2. Quote-Lock Window vs. FX Volatility Sensitivity:
     Sweeps quote lock durations T_lock in {5s, 30s, 60s, 120s, 300s} across corridors,
     quantifying connector adverse-selection spread vs. agent quote-expiry abort rate.
  3. Payment Rail Fee-Floor & Financial Inclusion Crossover Analysis:
     Compares total effective take-rate (%) across payment sizes [$0.001 .. $50.00]
     against legacy cards (2.9% + $0.30), World Bank RPW corridor baselines, and the
     UN SDG 10.c 3.0% cross-border remittance cost target.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from benchmark.corridors import CorridorSpec
from benchmark.op_control_plane import compute_quote_lock_hedging_spread_bps
from benchmark.protocol_specs import deterministic_seed


@dataclass(frozen=True)
class IdempotencyAuditResult:
    corridor_id: str
    ambiguous_timeout_prob: float
    trials: int
    naive_duplicate_debits: int
    naive_duplicate_rate_pct: float
    naive_excess_spend_pct: float
    idempotent_duplicate_debits: int
    idempotent_duplicate_rate_pct: float
    stale_quote_aborts_prevented: int


@dataclass(frozen=True)
class QuoteLockSweepRow:
    corridor_id: str
    daily_fx_vol_pct: float
    quote_lock_s: float
    base_spread_bps: float
    hedging_spread_bps: float
    total_quoted_spread_bps: float
    agent_expiry_abort_rate_pct: float


@dataclass(frozen=True)
class RailFeeComparisonRow:
    corridor_id: str
    payment_usd: float
    card_rail_pct: float
    legacy_rpw_pct: float
    op_s1_per_tx_pct: float
    op_s2_recurring_pct: float
    op_s3_stream_pct: float
    meets_sdg_3pct_s3: bool


def run_idempotency_audit(
    corridor: CorridorSpec,
    ambiguous_timeout_prob: float,
    trials: int = 1000,
    max_retries: int = 3,
    quote_ttl_s: float = 30.0,
    seed: int = 20270117,
) -> IdempotencyAuditResult:
    """Compare naive autonomous retries vs. idempotent Open Payments submission under ambiguous timeouts."""
    rng = random.Random(deterministic_seed(seed, corridor.corridor_id, int(ambiguous_timeout_prob * 10_000)))

    naive_dups = 0
    naive_total_debits = 0
    idemp_dups = 0
    stale_aborts = 0

    for t in range(trials):
        idempotency_key = f"op-{corridor.corridor_id}-{t}"
        committed_keys: Dict[str, int] = {}
        naive_debits_for_tx = 0
        idemp_debits_for_tx = 0
        elapsed_s = 0.0

        # Agent executes initial attempt + up to max_retries on ambiguous timeout
        for attempt in range(max_retries + 1):
            # Server processes outgoing payment creation; network may drop the HTTP 201 response!
            server_committed = True
            response_lost = rng.random() < ambiguous_timeout_prob

            # --- Naive agent (no idempotency key): every retry creates a new outgoing payment ---
            if server_committed:
                naive_debits_for_tx += 1

            # --- Idempotent Open Payments client (RFC-compliant idempotency key + quote expiry guard) ---
            if elapsed_s > quote_ttl_s:
                stale_aborts += 1
                break
            if idempotency_key not in committed_keys:
                committed_keys[idempotency_key] = 1
                idemp_debits_for_tx += 1
            # Else server returns cached original resource without re-debiting!

            if not response_lost:
                break
            # Client waits exponential retry timeout before retrying
            elapsed_s += (2.0 ** attempt) * max(1.5, corridor.base_rtt_ms / 100.0)

        naive_total_debits += naive_debits_for_tx
        if naive_debits_for_tx > 1:
            naive_dups += 1
        if idemp_debits_for_tx > 1:
            idemp_dups += 1

    excess_spend_pct = ((naive_total_debits - trials) / trials) * 100.0
    return IdempotencyAuditResult(
        corridor_id=corridor.corridor_id,
        ambiguous_timeout_prob=ambiguous_timeout_prob,
        trials=trials,
        naive_duplicate_debits=naive_dups,
        naive_duplicate_rate_pct=round((naive_dups / trials) * 100.0, 2),
        naive_excess_spend_pct=round(excess_spend_pct, 2),
        idempotent_duplicate_debits=idemp_dups,
        idempotent_duplicate_rate_pct=round((idemp_dups / trials) * 100.0, 2),
        stale_quote_aborts_prevented=stale_aborts,
    )


def run_quote_lock_sensitivity(
    corridor: CorridorSpec,
    lock_windows_s: Tuple[float, ...] = (5.0, 30.0, 60.0, 120.0, 300.0),
    trials: int = 1000,
    seed: int = 20270117,
) -> List[QuoteLockSweepRow]:
    """Sweep quote-lock durations to measure the spread vs. expiry-abort trade-off."""
    rng = random.Random(deterministic_seed(seed, "quote_sweep", corridor.corridor_id))
    # Agent LLM reasoning + tool execution delay between quote creation and outgoing payment:
    # Log-normal with median ~12s and heavy tail (representing autonomous multi-step tool latency).
    simulated_holds = [rng.lognormvariate(math.log(12.0), 0.85) for _ in range(trials)]

    rows: List[QuoteLockSweepRow] = []
    for lock_s in lock_windows_s:
        hedging_bps = compute_quote_lock_hedging_spread_bps(
            corridor.daily_fx_vol, lock_s, corridor.region_class
        )
        abort_rate = (sum(1 for h in simulated_holds if h > lock_s) / trials) * 100.0
        rows.append(
            QuoteLockSweepRow(
                corridor_id=corridor.corridor_id,
                daily_fx_vol_pct=round(corridor.daily_fx_vol * 100.0, 2),
                quote_lock_s=lock_s,
                base_spread_bps=corridor.base_spread_bps,
                hedging_spread_bps=hedging_bps,
                total_quoted_spread_bps=round(corridor.base_spread_bps + hedging_bps, 2),
                agent_expiry_abort_rate_pct=round(abort_rate, 2),
            )
        )
    return rows


def run_rail_fee_comparison(
    corridor: CorridorSpec,
    amounts_usd: Tuple[float, ...] = (0.001, 0.002, 0.01, 0.05, 0.50, 1.00, 5.00, 15.00, 50.00),
    session_calls_for_s3: int = 100,
) -> List[RailFeeComparisonRow]:
    """Compare effective percentage take-rate across payment sizes and rails."""
    # Fixed per-transaction compute/API infra costs (USD)
    s1_fixed_infra = 7 * 0.000045  # 7 signed API calls per tx
    s2_fixed_infra = 3 * 0.000045  # 3 signed API calls per tx
    s3_fixed_infra = (8 * 0.000045) / session_calls_for_s3 + 0.000002  # amortized setup + ILP packet

    quote_30s_hedge_bps = compute_quote_lock_hedging_spread_bps(
        corridor.daily_fx_vol, 30.0, corridor.region_class
    )
    stream_hedge_bps = compute_quote_lock_hedging_spread_bps(
        corridor.daily_fx_vol, 0.5, corridor.region_class
    )

    rows: List[RailFeeComparisonRow] = []
    for amt in amounts_usd:
        # 1. Legacy card rail: 2.9% + $0.30
        card_pct = 2.9 + (0.30 / amt) * 100.0
        # 2. Legacy cross-border MTO / RPW corridor benchmark
        legacy_rpw = corridor.legacy_rpw_pct + (corridor.legacy_rpw_fixed_usd / amt) * 100.0
        # 3. Open Payments S1 (per-tx interactive + 30s quote spread + infra)
        s1_pct = (corridor.base_spread_bps + quote_30s_hedge_bps) / 100.0 + (s1_fixed_infra / amt) * 100.0
        # 4. Open Payments S2 (bounded recurring + 30s quote spread + infra)
        s2_pct = (corridor.base_spread_bps + quote_30s_hedge_bps) / 100.0 + (s2_fixed_infra / amt) * 100.0
        # 5. Open Payments + STREAM S3 (session-amortized + dynamic ILP spread + infra)
        s3_pct = (corridor.base_spread_bps + stream_hedge_bps) / 100.0 + (s3_fixed_infra / amt) * 100.0

        rows.append(
            RailFeeComparisonRow(
                corridor_id=corridor.corridor_id,
                payment_usd=amt,
                card_rail_pct=round(card_pct, 2),
                legacy_rpw_pct=round(legacy_rpw, 2),
                op_s1_per_tx_pct=round(s1_pct, 3),
                op_s2_recurring_pct=round(s2_pct, 3),
                op_s3_stream_pct=round(s3_pct, 3),
                meets_sdg_3pct_s3=(s3_pct <= 3.0),
            )
        )
    return rows


def find_sdg_crossover_usd(corridor: CorridorSpec, target_pct: float = 3.0) -> Dict[str, Optional[float]]:
    """Analytically compute minimum payment (USD) where effective take-rate <= target_pct."""
    s1_fixed = 7 * 0.000045
    s2_fixed = 3 * 0.000045
    s3_fixed = (8 * 0.000045) / 100.0 + 0.000002

    quote_30s_pct = (
        corridor.base_spread_bps
        + compute_quote_lock_hedging_spread_bps(corridor.daily_fx_vol, 30.0, corridor.region_class)
    ) / 100.0
    stream_pct = (
        corridor.base_spread_bps
        + compute_quote_lock_hedging_spread_bps(corridor.daily_fx_vol, 0.5, corridor.region_class)
    ) / 100.0

    def min_amt(var_pct: float, fixed_usd: float) -> Optional[float]:
        if var_pct >= target_pct:
            return None  # Structurally impossible to meet target_pct at any value
        return round((fixed_usd * 100.0) / (target_pct - var_pct), 6)

    return {
        "card_rail_min_usd": min_amt(2.9, 0.30),
        "legacy_rpw_min_usd": min_amt(corridor.legacy_rpw_pct, corridor.legacy_rpw_fixed_usd),
        "op_s1_min_usd": min_amt(quote_30s_pct, s1_fixed),
        "op_s2_min_usd": min_amt(quote_30s_pct, s2_fixed),
        "op_s3_stream_min_usd": min_amt(stream_pct, s3_fixed),
    }
