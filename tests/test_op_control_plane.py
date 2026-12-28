"""Tests for Open Payments Control Plane (GNAP RFC 9635, RFC 9421, quote-lock model)."""

from __future__ import annotations

import pytest

from benchmark.corridors import CORRIDORS, WORKLOADS
from benchmark.op_control_plane import (
    compute_quote_lock_hedging_spread_bps,
    simulate_control_plane,
)
from benchmark.protocol_specs import (
    GNAPGrant,
    OpenPaymentsQuote,
    build_rfc9421_signature,
    verify_rfc9421_signature,
)


def test_rfc9421_signature_canonicalization_and_tamper_detection() -> None:
    body = b'{"debitAmount":{"value":"200","assetCode":"USD","assetScale":2}}'
    secret = b"ase-key-material"
    signed = build_rfc9421_signature(
        method="POST",
        target_uri="https://ase.example/outgoing-payments",
        body=body,
        key_id="wallet-key-1",
        signing_secret=secret,
        authorization="GNAP token-xyz",
    )
    assert '"@method": POST' in signed.signature_base
    assert '"content-digest": sha-512=:' in signed.signature_base
    assert '"authorization": GNAP token-xyz' in signed.signature_base
    assert 'alg="ed25519"' in signed.signature_base
    assert verify_rfc9421_signature(signed, body=body, signing_secret=secret, authorization="GNAP token-xyz")
    # Tampering body or auth header must fail verification
    assert not verify_rfc9421_signature(signed, body=body + b" ", signing_secret=secret, authorization="GNAP token-xyz")
    assert not verify_rfc9421_signature(signed, body=body, signing_secret=secret, authorization="GNAP wrong")


def test_gnap_grant_debit_limit_and_expiry_enforcement() -> None:
    grant = GNAPGrant(
        grant_id="g1",
        access_token="t1",
        resource_type="outgoing-payment",
        interactive=True,
        debit_limit_usd=1.00,
        expires_at_ms=10_000.0,
    )
    assert grant.can_authorize(0.60, now_ms=1000.0)
    grant.record_spend(0.60)
    assert grant.can_authorize(0.40, now_ms=2000.0)
    assert not grant.can_authorize(0.41, now_ms=2000.0)
    assert not grant.can_authorize(0.10, now_ms=10_001.0)


def test_open_payments_quote_expiry_check() -> None:
    q = OpenPaymentsQuote(
        quote_id="q-1",
        corridor_id="USD_KES",
        debit_amount_usd=1.0,
        receive_amount_dest=128.0,
        quoted_fx_rate=128.0,
        fx_spread_bps=75.0,
        created_at_ms=0.0,
        expires_at_ms=30_000.0,
        idempotency_key="idem-1",
    )
    assert not q.is_expired(29_999.0)
    assert q.is_expired(30_001.0)


def test_strategy_amortization_monotonicity_on_subcent_workload() -> None:
    corridor = CORRIDORS["USD_KES"]
    w1 = WORKLOADS[0]  # W1_SUBCENT_API: $0.002 x 200 calls
    s1 = simulate_control_plane(corridor, w1, "S1_PER_TX_INTERACTIVE")
    s2 = simulate_control_plane(corridor, w1, "S2_BOUNDED_RECURRING")
    s3 = simulate_control_plane(corridor, w1, "S3_SESSION_STREAM")

    # RTTs per call must strictly decrease: S1 (8.0) > S2 (~3.0) > S3 (<0.1)
    assert s1.rtts_per_call > s2.rtts_per_call > s3.rtts_per_call
    assert s3.rtts_per_call < 0.1
    # Mean control-plane latency must strictly decrease by >10x from S1 to S3
    assert s1.mean_control_latency_per_call_ms > s2.mean_control_latency_per_call_ms > s3.mean_control_latency_per_call_ms
    assert s1.mean_control_latency_per_call_ms / s3.mean_control_latency_per_call_ms > 50.0
    # Infrastructure cost overhead as % of $0.002 must plummet from S1 to S3
    assert s1.infra_overhead_pct_of_value > s2.infra_overhead_pct_of_value > s3.infra_overhead_pct_of_value


def test_quote_lock_hedging_spread_scales_with_volatility_and_sqrt_time() -> None:
    s_5s = compute_quote_lock_hedging_spread_bps(0.028, 5.0, "Global-South-CrossBorder")
    s_300s = compute_quote_lock_hedging_spread_bps(0.028, 300.0, "Global-South-CrossBorder")
    s_zero = compute_quote_lock_hedging_spread_bps(0.0, 300.0, "Domestic-Tier1")
    assert s_zero == 0.0
    assert s_300s > s_5s > 0.0
    # sqrt(300 / 5) = sqrt(60) ~= 7.746
    assert (s_300s / s_5s) == pytest.approx(60.0 ** 0.5, rel=1e-2)


def test_invalid_strategy_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Unknown strategy"):
        simulate_control_plane(CORRIDORS["USD_USD"], WORKLOADS[0], "INVALID_STRAT")
