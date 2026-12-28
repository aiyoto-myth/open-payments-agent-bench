"""ILPv4 (RFC-0027) & STREAM (RFC-0029) Packet-Switched Data Plane Simulator.

Models:
  - Authentic Prepare -> Fulfill / Reject packet routing across multi-hop corridors
  - Real SHA-256 hashlock condition/fulfillment verification on every packet
  - RFC-0027 F08 (Amount Too Large) dynamic packet-ceiling discovery
  - RFC-0027 T04 (Insufficient Liquidity) bilateral connector credit depletion & settlement refill
  - RFC-0027 R00 (Transfer Timed Out) transient expiry & STREAM retry recovery
  - Exact value conservation (rejected packets never debit the sender)
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Dict, List, Union

from benchmark.corridors import CorridorSpec
from benchmark.protocol_specs import (
    ILPErrorCode,
    ILPFulfill,
    ILPPrepare,
    ILPReject,
    derive_stream_fulfillment_and_condition,
    deterministic_seed,
    verify_ilp_fulfillment,
)

MICRO_USD = 1_000_000  # 1 USD = 1,000,000 minor units (scale 6)


@dataclass
class ConnectorHop:
    hop_id: str
    max_packet_minor: int
    liquidity_capacity_minor: int
    available_liquidity_minor: float
    refill_minor_per_ms: float
    spread_bps: float
    last_refill_ms: float = 0.0

    def refill_to(self, now_ms: float) -> None:
        if now_ms > self.last_refill_ms:
            dt = now_ms - self.last_refill_ms
            self.available_liquidity_minor = min(
                float(self.liquidity_capacity_minor),
                self.available_liquidity_minor + dt * self.refill_minor_per_ms,
            )
            self.last_refill_ms = now_ms


@dataclass(frozen=True)
class StreamSessionResult:
    corridor_id: str
    target_amount_usd: float
    delivered_source_usd: float
    delivered_dest_units: float
    effective_spread_bps: float
    packets_attempted: int
    packets_fulfilled: int
    rejects_f08: int
    rejects_t04: int
    rejects_r00: int
    hashlock_verifications: int
    total_stream_time_ms: float
    mean_packet_usd: float
    discovered_max_packet_usd: float
    goodput_ratio: float
    value_conserved: bool


def _build_hops(corridor: CorridorSpec) -> List[ConnectorHop]:
    per_hop_spread = corridor.base_spread_bps / max(1, corridor.hops)
    hops: List[ConnectorHop] = []
    for i in range(corridor.hops):
        # Bottleneck hop (last cross-border hop) carries corridor's tightest maxPacket & liquidity
        is_bottleneck = i == corridor.hops - 1
        max_pkt = corridor.connector_max_packet_usd if is_bottleneck else corridor.connector_max_packet_usd * 4.0
        liq = corridor.connector_liquidity_usd if is_bottleneck else corridor.connector_liquidity_usd * 3.0
        refill = corridor.liquidity_refill_usd_per_sec if is_bottleneck else corridor.liquidity_refill_usd_per_sec * 3.0
        hops.append(
            ConnectorHop(
                hop_id=f"g.{corridor.corridor_id.lower()}.hop{i+1}",
                max_packet_minor=max(1, int(round(max_pkt * MICRO_USD))),
                liquidity_capacity_minor=max(1, int(round(liq * MICRO_USD))),
                available_liquidity_minor=float(max(1, int(round(liq * MICRO_USD)))),
                refill_minor_per_ms=(refill * MICRO_USD) / 1000.0,
                spread_bps=per_hop_spread,
            )
        )
    return hops


def _route_packet(
    prepare: ILPPrepare,
    hops: List[ConnectorHop],
    corridor: CorridorSpec,
    shared_secret: bytes,
    now_ms: float,
    rng: random.Random,
) -> Union[ILPFulfill, ILPReject]:
    """Forward a single ILPv4 Prepare across connectors; return Fulfill or Reject."""
    forwarded_minor = prepare.amount_minor
    for hop in hops:
        hop.refill_to(now_ms)
        if forwarded_minor > hop.max_packet_minor:
            return ILPReject(
                packet_id=prepare.packet_id,
                code=ILPErrorCode.F08_AMOUNT_TOO_LARGE,
                triggered_by=hop.hop_id,
                message="Packet exceeds connector maxPacketAmount",
                received_amount_minor=forwarded_minor,
                maximum_amount_minor=hop.max_packet_minor,
            )
        if forwarded_minor > hop.available_liquidity_minor:
            return ILPReject(
                packet_id=prepare.packet_id,
                code=ILPErrorCode.T04_INSUFFICIENT_LIQUIDITY,
                triggered_by=hop.hop_id,
                message="Bilateral peer liquidity temporarily exhausted",
            )
        # Apply per-hop routing/FX spread (retained by connector upon fulfillment)
        forwarded_minor = max(1, int(math.floor(forwarded_minor * (1.0 - hop.spread_bps / 10_000.0))))

    # Stochastic link timeout (R00) before fulfillment returns
    if rng.random() < corridor.packet_timeout_prob:
        return ILPReject(
            packet_id=prepare.packet_id,
            code=ILPErrorCode.R00_TRANSFER_TIMED_OUT,
            triggered_by=hops[-1].hop_id,
            message="ILPv4 transfer expired before fulfillment arrived",
        )

    # Receiver derives matching fulfillment from shared secret and sequence
    fulfillment, expected_cond = derive_stream_fulfillment_and_condition(
        shared_secret, prepare.packet_id, prepare.data
    )
    if expected_cond != prepare.execution_condition or not verify_ilp_fulfillment(
        prepare.execution_condition, fulfillment
    ):
        return ILPReject(
            packet_id=prepare.packet_id,
            code=ILPErrorCode.F05_WRONG_CONDITION,
            triggered_by="g.receiver",
            message="Execution condition mismatch",
        )

    # Only on valid Fulfill do connectors commit bilateral liquidity debits!
    debit_running = prepare.amount_minor
    for hop in hops:
        hop.available_liquidity_minor = max(0.0, hop.available_liquidity_minor - debit_running)
        debit_running = max(1, int(math.floor(debit_running * (1.0 - hop.spread_bps / 10_000.0))))

    return ILPFulfill(
        packet_id=prepare.packet_id,
        fulfillment=fulfillment,
        delivered_minor=forwarded_minor,
    )


def simulate_stream_transfer(
    corridor: CorridorSpec,
    target_amount_usd: float,
    initial_packet_usd: float = 1.0,
    max_in_flight: int = 4,
    seed: int = 20270117,
) -> StreamSessionResult:
    """Simulate a full RFC-0029 STREAM transfer over RFC-0027 ILPv4 packets.

    Implements STREAM packet-size discovery on F08, AIMD backoff on T04,
    and clean retry on R00 while verifying SHA-256 hashlocks on every fulfillment.
    """
    rng = random.Random(deterministic_seed(seed, corridor.corridor_id, int(round(target_amount_usd * 1_000_000))))
    hops = _build_hops(corridor)
    shared_secret = f"stream-secret-{corridor.corridor_id}".encode("utf-8")

    target_minor = max(1, int(round(target_amount_usd * MICRO_USD)))
    current_pkt_minor = max(1, min(target_minor, int(round(initial_packet_usd * MICRO_USD))))
    discovered_max_minor = target_minor
    min_pkt_minor = max(1, int(round(0.0005 * MICRO_USD)))  # $0.0005 floor

    remaining_minor = target_minor
    debited_source_minor = 0
    delivered_source_equiv_minor = 0

    packets_attempted = 0
    packets_fulfilled = 0
    rejects_f08 = 0
    rejects_t04 = 0
    rejects_r00 = 0
    hashlock_verifications = 0

    now_ms = 0.0
    seq = 1
    backoff_ms = 15.0
    max_iterations = 25_000

    while remaining_minor > 0 and packets_attempted < max_iterations:
        # Multiplex up to max_in_flight packets per RTT window when steady-state
        batch_budget = max_in_flight if packets_fulfilled > 0 else 1
        batch_rtt = max(corridor.base_rtt_ms * 0.6, corridor.base_rtt_ms + rng.gauss(0.0, corridor.rtt_jitter_ms))
        hit_congestion = False

        for _ in range(batch_budget):
            if remaining_minor <= 0:
                break
            send_minor = min(remaining_minor, current_pkt_minor, discovered_max_minor)
            payload = f"seq={seq}".encode("ascii")
            _, condition = derive_stream_fulfillment_and_condition(shared_secret, seq, payload)
            prepare = ILPPrepare(
                packet_id=seq,
                destination=f"g.{corridor.corridor_id.lower()}.receiver",
                amount_minor=send_minor,
                expires_at_ms=now_ms + max(500.0, corridor.base_rtt_ms * 4.0),
                execution_condition=condition,
                data=payload,
            )
            seq += 1
            packets_attempted += 1

            resp = _route_packet(prepare, hops, corridor, shared_secret, now_ms, rng)
            if isinstance(resp, ILPFulfill):
                if not verify_ilp_fulfillment(prepare.execution_condition, resp.fulfillment):
                    raise RuntimeError("Sender failed RFC-0027 SHA-256 fulfillment check")
                hashlock_verifications += 1
                packets_fulfilled += 1
                debited_source_minor += send_minor
                delivered_source_equiv_minor += resp.delivered_minor
                remaining_minor -= send_minor
                # AIMD additive increase toward discovered ceiling
                current_pkt_minor = min(discovered_max_minor, int(current_pkt_minor * 1.15) + min_pkt_minor)
                backoff_ms = 15.0
            else:
                if resp.code == ILPErrorCode.F08_AMOUNT_TOO_LARGE:
                    rejects_f08 += 1
                    if resp.maximum_amount_minor > 0:
                        discovered_max_minor = min(discovered_max_minor, resp.maximum_amount_minor)
                        current_pkt_minor = discovered_max_minor
                    else:
                        current_pkt_minor = max(min_pkt_minor, send_minor // 2)
                    hit_congestion = True
                    break
                elif resp.code == ILPErrorCode.T04_INSUFFICIENT_LIQUIDITY:
                    rejects_t04 += 1
                    current_pkt_minor = max(min_pkt_minor, send_minor // 2)
                    now_ms += backoff_ms
                    backoff_ms = min(250.0, backoff_ms * 1.75)
                    hit_congestion = True
                    break
                elif resp.code == ILPErrorCode.R00_TRANSFER_TIMED_OUT:
                    rejects_r00 += 1
                    hit_congestion = True
                else:
                    raise RuntimeError(f"Unhandled fatal ILPv4 error: {resp.code} ({resp.message})")

        now_ms += batch_rtt if not hit_congestion else batch_rtt * 1.1

    delivered_source_usd = debited_source_minor / MICRO_USD
    delivered_dest_units = (delivered_source_equiv_minor / MICRO_USD) * corridor.base_fx_rate
    effective_spread_bps = (
        (1.0 - (delivered_source_equiv_minor / debited_source_minor)) * 10_000.0
        if debited_source_minor > 0
        else 0.0
    )
    mean_pkt_usd = (delivered_source_usd / packets_fulfilled) if packets_fulfilled > 0 else 0.0
    goodput = (packets_fulfilled / packets_attempted) if packets_attempted > 0 else 0.0
    value_conserved = debited_source_minor == target_minor and remaining_minor == 0

    return StreamSessionResult(
        corridor_id=corridor.corridor_id,
        target_amount_usd=round(target_amount_usd, 6),
        delivered_source_usd=round(delivered_source_usd, 6),
        delivered_dest_units=round(delivered_dest_units, 4),
        effective_spread_bps=round(effective_spread_bps, 2),
        packets_attempted=packets_attempted,
        packets_fulfilled=packets_fulfilled,
        rejects_f08=rejects_f08,
        rejects_t04=rejects_t04,
        rejects_r00=rejects_r00,
        hashlock_verifications=hashlock_verifications,
        total_stream_time_ms=round(now_ms, 2),
        mean_packet_usd=round(mean_pkt_usd, 6),
        discovered_max_packet_usd=round(discovered_max_minor / MICRO_USD, 6),
        goodput_ratio=round(goodput, 4),
        value_conserved=value_conserved,
    )
