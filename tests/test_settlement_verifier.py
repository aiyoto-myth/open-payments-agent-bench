"""Tests for idempotency audit, quote-lock FX sweep, and payment rail fee-floor analysis."""

from __future__ import annotations

import pytest

from benchmark.corridors import CORRIDORS
from benchmark.settlement_verifier import (
    find_sdg_crossover_usd,
    run_idempotency_audit,
    run_quote_lock_sensitivity,
    run_rail_fee_comparison,
)


@pytest.mark.parametrize("corridor_id", list(CORRIDORS.keys()))
def test_idempotent_client_guarantees_zero_duplicate_debits(corridor_id: str) -> None:
    res = run_idempotency_audit(CORRIDORS[corridor_id], ambiguous_timeout_prob=0.10, trials=500)
    assert res.idempotent_duplicate_debits == 0
    assert res.idempotent_duplicate_rate_pct == 0.0
    # Naive retries under 10% ambiguous timeout MUST experience duplicate debits
    assert res.naive_duplicate_debits > 20
    assert res.naive_excess_spend_pct > 5.0


def test_zero_timeout_probability_yields_zero_naive_duplicates() -> None:
    res = run_idempotency_audit(CORRIDORS["USD_MXN"], ambiguous_timeout_prob=0.0, trials=200)
    assert res.naive_duplicate_debits == 0
    assert res.idempotent_duplicate_debits == 0


def test_quote_lock_sweep_exhibits_spread_vs_abort_tradeoff() -> None:
    rows = run_quote_lock_sensitivity(CORRIDORS["EUR_NGN"], lock_windows_s=(5.0, 30.0, 300.0), trials=500)
    assert len(rows) == 3
    # Shorter lock window -> lower hedging spread, higher agent expiry abort rate
    assert rows[0].hedging_spread_bps < rows[1].hedging_spread_bps < rows[2].hedging_spread_bps
    assert rows[0].agent_expiry_abort_rate_pct > rows[1].agent_expiry_abort_rate_pct > rows[2].agent_expiry_abort_rate_pct


def test_rail_fee_comparison_shows_stream_dominance_at_micropayments() -> None:
    rows = run_rail_fee_comparison(CORRIDORS["USD_KES"])
    by_amt = {r.payment_usd: r for r in rows}
    # At $0.05 micro-payout, card rail is >600% and legacy RPW is >7000%, while S3 STREAM is <1.0%!
    assert by_amt[0.05].card_rail_pct > 600.0
    assert by_amt[0.05].legacy_rpw_pct > 5000.0
    assert by_amt[0.05].op_s3_stream_pct < 1.0
    assert by_amt[0.05].meets_sdg_3pct_s3 is True


def test_sdg_crossover_values_reflect_fixed_fee_floors() -> None:
    cx = find_sdg_crossover_usd(CORRIDORS["USD_KES"], target_pct=3.0)
    # Card rail: 2.9% + $0.30 -> hits 3.0% only at $300.00!
    assert cx["card_rail_min_usd"] == pytest.approx(300.0, rel=1e-4)
    # Legacy RPW USD->KES has 6.9% variable component -> structurally impossible to hit 3.0%
    assert cx["legacy_rpw_min_usd"] is None
    # Open Payments + STREAM S3 achieves <=3.0% below $0.001!
    assert cx["op_s3_stream_min_usd"] is not None
    assert cx["op_s3_stream_min_usd"] < 0.001
