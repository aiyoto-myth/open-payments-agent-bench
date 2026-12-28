"""Cross-currency payment corridors and autonomous AI agent workload specifications.

Corridor parameters reflect realistic RTTs, multi-hop Interledger connector topologies,
FX spreads, daily FX volatility, connector maxPacketAmount ceilings, and bilateral
liquidity budgets across both Tier-1 domestic and Global South cross-border corridors.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class CorridorSpec:
    corridor_id: str
    source_currency: str
    dest_currency: str
    region_class: str  # "Domestic-Tier1" or "Global-South-CrossBorder"
    hops: int
    base_rtt_ms: float
    rtt_jitter_ms: float
    base_fx_rate: float  # dest units per 1 source unit
    base_spread_bps: float  # connector FX + routing spread (basis points)
    daily_fx_vol: float  # annualized/daily sigma (daily decimal, e.g., 0.015 = 1.5%/day)
    connector_max_packet_usd: float  # RFC-0027 F08 ceiling on bottleneck hop
    connector_liquidity_usd: float  # bilateral channel prefund / credit line before settlement
    liquidity_refill_usd_per_sec: float  # asynchronous settlement replenishment rate
    packet_timeout_prob: float  # base R00 transient timeout probability under network jitter
    legacy_rpw_pct: float  # reference legacy remittance take-rate (%) for comparison
    legacy_rpw_fixed_usd: float  # fixed floor on traditional bank/MTO rail


@dataclass(frozen=True)
class AgentWorkload:
    workload_id: str
    name: str
    description: str
    unit_value_usd: float
    calls_per_session: int
    inter_arrival_ms: float
    latency_sla_ms: float
    quote_hold_s: float  # typical delay between quote creation and outgoing-payment execution
    requires_cross_currency: bool


CORRIDORS: Dict[str, CorridorSpec] = {
    "USD_USD": CorridorSpec(
        corridor_id="USD_USD",
        source_currency="USD",
        dest_currency="USD",
        region_class="Domestic-Tier1",
        hops=1,
        base_rtt_ms=25.0,
        rtt_jitter_ms=5.0,
        base_fx_rate=1.0,
        base_spread_bps=5.0,
        daily_fx_vol=0.0,
        connector_max_packet_usd=10.0,
        connector_liquidity_usd=250.0,
        liquidity_refill_usd_per_sec=100.0,
        packet_timeout_prob=0.002,
        legacy_rpw_pct=2.9,
        legacy_rpw_fixed_usd=0.30,
    ),
    "USD_MXN": CorridorSpec(
        corridor_id="USD_MXN",
        source_currency="USD",
        dest_currency="MXN",
        region_class="Global-South-CrossBorder",
        hops=2,
        base_rtt_ms=85.0,
        rtt_jitter_ms=18.0,
        base_fx_rate=19.80,
        base_spread_bps=28.0,
        daily_fx_vol=0.009,
        connector_max_packet_usd=2.0,
        connector_liquidity_usd=60.0,
        liquidity_refill_usd_per_sec=25.0,
        packet_timeout_prob=0.008,
        legacy_rpw_pct=4.8,
        legacy_rpw_fixed_usd=2.50,
    ),
    "USD_PHP": CorridorSpec(
        corridor_id="USD_PHP",
        source_currency="USD",
        dest_currency="PHP",
        region_class="Global-South-CrossBorder",
        hops=2,
        base_rtt_ms=145.0,
        rtt_jitter_ms=28.0,
        base_fx_rate=57.50,
        base_spread_bps=42.0,
        daily_fx_vol=0.007,
        connector_max_packet_usd=1.5,
        connector_liquidity_usd=45.0,
        liquidity_refill_usd_per_sec=18.0,
        packet_timeout_prob=0.012,
        legacy_rpw_pct=5.1,
        legacy_rpw_fixed_usd=2.99,
    ),
    "USD_KES": CorridorSpec(
        corridor_id="USD_KES",
        source_currency="USD",
        dest_currency="KES",
        region_class="Global-South-CrossBorder",
        hops=3,
        base_rtt_ms=185.0,
        rtt_jitter_ms=40.0,
        base_fx_rate=129.0,
        base_spread_bps=75.0,
        daily_fx_vol=0.014,
        connector_max_packet_usd=0.50,
        connector_liquidity_usd=10.0,
        liquidity_refill_usd_per_sec=2.5,
        packet_timeout_prob=0.020,
        legacy_rpw_pct=6.9,
        legacy_rpw_fixed_usd=3.50,
    ),
    "EUR_NGN": CorridorSpec(
        corridor_id="EUR_NGN",
        source_currency="EUR",
        dest_currency="NGN",
        region_class="Global-South-CrossBorder",
        hops=3,
        base_rtt_ms=220.0,
        rtt_jitter_ms=55.0,
        base_fx_rate=1680.0,
        base_spread_bps=135.0,
        daily_fx_vol=0.028,
        connector_max_packet_usd=0.25,
        connector_liquidity_usd=6.0,
        liquidity_refill_usd_per_sec=1.5,
        packet_timeout_prob=0.032,
        legacy_rpw_pct=8.4,
        legacy_rpw_fixed_usd=4.50,
    ),
}


WORKLOADS: List[AgentWorkload] = [
    AgentWorkload(
        workload_id="W1_SUBCENT_API",
        name="Sub-cent AI inference / data API metering",
        description="Autonomous agent paying $0.002 per API query across 200 sequential calls.",
        unit_value_usd=0.002,
        calls_per_session=200,
        inter_arrival_ms=250.0,
        latency_sla_ms=500.0,
        quote_hold_s=5.0,
        requires_cross_currency=True,
    ),
    AgentWorkload(
        workload_id="W2_MICROTASK_PAYOUT",
        name="Human-in-the-loop data verification micro-payouts",
        description="AI pipeline streaming $0.05 micro-payouts to 50 mobile-money contributors.",
        unit_value_usd=0.05,
        calls_per_session=50,
        inter_arrival_ms=1000.0,
        latency_sla_ms=2000.0,
        quote_hold_s=15.0,
        requires_cross_currency=True,
    ),
    AgentWorkload(
        workload_id="W3_AGENTIC_TOOL",
        name="Cross-border agentic tool procurement",
        description="Autonomous research agent invoking $0.50 specialized external services (10 calls).",
        unit_value_usd=0.50,
        calls_per_session=10,
        inter_arrival_ms=2000.0,
        latency_sla_ms=3000.0,
        quote_hold_s=30.0,
        requires_cross_currency=True,
    ),
    AgentWorkload(
        workload_id="W4_MICRO_REMITTANCE",
        name="Low-value cross-border micro-remittance",
        description="Single $15.00 wallet-to-wallet remittance benchmarked against World Bank RPW & SDG 10.c.",
        unit_value_usd=15.00,
        calls_per_session=1,
        inter_arrival_ms=0.0,
        latency_sla_ms=10000.0,
        quote_hold_s=60.0,
        requires_cross_currency=True,
    ),
]
