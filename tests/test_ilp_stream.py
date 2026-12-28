"""Unit and invariant tests for ILPv4 (RFC-0027) and STREAM (RFC-0029) data plane."""

from __future__ import annotations

import pytest

from benchmark.corridors import CORRIDORS, CorridorSpec
from benchmark.ilp_stream_engine import simulate_stream_transfer
from benchmark.protocol_specs import (
    derive_stream_fulfillment_and_condition,
    verify_ilp_fulfillment,
)


def test_sha256_hashlock_verification_roundtrip() -> None:
    secret = b"test-stream-shared-secret"
    fulfillment, condition = derive_stream_fulfillment_and_condition(secret, 42, b"seq=42")
    assert len(fulfillment) == 32
    assert len(condition) == 32
    assert verify_ilp_fulfillment(condition, fulfillment)


def test_sha256_hashlock_rejects_tampered_fulfillment_or_condition() -> None:
    secret = b"test-stream-shared-secret"
    fulfillment, condition = derive_stream_fulfillment_and_condition(secret, 1, b"seq=1")
    tampered_fulfillment = bytes([fulfillment[0] ^ 0xFF]) + fulfillment[1:]
    assert not verify_ilp_fulfillment(condition, tampered_fulfillment)
    assert not verify_ilp_fulfillment(condition, b"short")


@pytest.mark.parametrize("corridor_id", list(CORRIDORS.keys()))
def test_stream_exact_value_conservation_all_corridors(corridor_id: str) -> None:
    res = simulate_stream_transfer(CORRIDORS[corridor_id], target_amount_usd=2.50, initial_packet_usd=1.0)
    assert res.value_conserved is True
    assert res.delivered_source_usd == pytest.approx(2.50, abs=1e-6)
    assert res.hashlock_verifications == res.packets_fulfilled
    assert res.packets_fulfilled >= 1


def test_f08_amount_too_large_triggers_ceiling_discovery() -> None:
    # EUR_NGN has connector_max_packet_usd = 0.25; starting at $1.00 MUST trigger F08 and converge to $0.25
    res = simulate_stream_transfer(CORRIDORS["EUR_NGN"], target_amount_usd=2.00, initial_packet_usd=1.0)
    assert res.rejects_f08 >= 1
    assert res.discovered_max_packet_usd == pytest.approx(0.25, abs=1e-6)
    assert res.value_conserved is True


def test_t04_insufficient_liquidity_triggers_backoff_and_recovers() -> None:
    # EUR_NGN has connector_liquidity_usd = 12.0; a $15.00 transfer MUST hit T04 and still conserve value via refill
    res = simulate_stream_transfer(CORRIDORS["EUR_NGN"], target_amount_usd=15.00, initial_packet_usd=1.0)
    assert res.rejects_t04 >= 1
    assert res.value_conserved is True
    assert res.delivered_source_usd == pytest.approx(15.00, abs=1e-6)


def test_r00_timeout_recovery_never_double_debits() -> None:
    # Construct a high-timeout synthetic corridor to stress R00 recovery
    noisy = CorridorSpec(
        corridor_id="TEST_NOISY",
        source_currency="USD",
        dest_currency="KES",
        region_class="Global-South-CrossBorder",
        hops=2,
        base_rtt_ms=100.0,
        rtt_jitter_ms=15.0,
        base_fx_rate=129.0,
        base_spread_bps=50.0,
        daily_fx_vol=0.01,
        connector_max_packet_usd=0.50,
        connector_liquidity_usd=50.0,
        liquidity_refill_usd_per_sec=20.0,
        packet_timeout_prob=0.30,
        legacy_rpw_pct=6.5,
        legacy_rpw_fixed_usd=3.0,
    )
    res = simulate_stream_transfer(noisy, target_amount_usd=10.00, initial_packet_usd=0.50, seed=99)
    assert res.rejects_r00 >= 1
    assert res.value_conserved is True
    assert res.delivered_source_usd == pytest.approx(10.00, abs=1e-6)
    assert 0.0 < res.goodput_ratio < 1.0


def test_effective_spread_matches_multi_hop_corridor_bps() -> None:
    res = simulate_stream_transfer(CORRIDORS["USD_MXN"], target_amount_usd=10.00, initial_packet_usd=1.0)
    # 2 hops splitting 28 bps -> effective spread ~28 bps (within minor-unit rounding)
    assert 25.0 <= res.effective_spread_bps <= 32.0
