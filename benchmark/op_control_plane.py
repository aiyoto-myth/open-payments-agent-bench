"""Open Payments Control Plane Simulator (GNAP RFC 9635 + HTTP Message Signatures RFC 9421).

Quantifies control-plane round-trips, cryptographic canonicalization overhead,
latency amortization, and quote-lock adverse-selection spread across three
autonomous AI agent authorization strategies:
  - S1: Per-Transaction Interactive GNAP Grant
  - S2: Bounded Recurring GNAP Grant (debitAmount + ISO 8601 interval) + Per-Call Quote
  - S3: Session-Amortized Open Payments Grant + STREAM Multiplexed ILPv4 Data Plane
"""

from __future__ import annotations

import json
import math
import random
import time
from dataclasses import dataclass
from typing import Dict, List

from benchmark.corridors import AgentWorkload, CorridorSpec
from benchmark.protocol_specs import (
    GNAPGrant,
    OpenPaymentsQuote,
    build_rfc9421_signature,
    deterministic_seed,
    verify_rfc9421_signature,
)

# Published reference cryptographic and HTTP serialization timings (milliseconds)
ED25519_SIGN_MS = 0.06
ED25519_VERIFY_MS = 0.18
HTTP_TLS_JSON_OVERHEAD_MS = 1.20
POLICY_CONSENT_AUTOMATED_MS = 45.0  # Automated policy engine / HSM approval latency
INTERACTIVE_HUMAN_CONSENT_MS = 850.0  # Simulated fast-path user/device consent tap
TOKEN_ROTATION_EVERY_N_CALLS = 50


@dataclass(frozen=True)
class ControlPlaneMetrics:
    strategy: str
    corridor_id: str
    workload_id: str
    calls_per_session: int
    unit_value_usd: float
    total_http_rtts: int
    rtts_per_call: float
    rfc9421_signed_requests: int
    measured_sig_canon_ms_total: float
    mean_control_latency_per_call_ms: float
    p95_control_latency_per_call_ms: float
    sla_violation_rate: float
    quote_lock_hedging_spread_bps: float
    infra_cost_per_call_usd: float
    infra_overhead_pct_of_value: float


def compute_quote_lock_hedging_spread_bps(
    daily_fx_vol: float, quote_lock_s: float, region_class: str
) -> float:
    """Compute minimum FX spread (bps) a connector must charge to hedge a locked Quote.

    A fixed-rate Open Payments quote held for `quote_lock_s` seconds grants the payer
    a free short-dated option to execute if spot moves favorably or let the quote expire
    if spot moves unfavorably. Using the short-maturity at-the-money Bachelier option
    value (~0.3989 * sigma_daily * sqrt(T / 86400)) scaled by an emerging-market
    liquidity risk factor gives the adverse-selection break-even spread in basis points.
    """
    if daily_fx_vol <= 0.0 or quote_lock_s <= 0.0:
        return 0.0
    atm_option_frac = 0.39894228 * daily_fx_vol * math.sqrt(quote_lock_s / 86400.0)
    risk_multiplier = 2.2 if region_class == "Global-South-CrossBorder" else 1.25
    return round(atm_option_frac * risk_multiplier * 10_000.0, 3)


def _execute_signed_api_call(
    method: str,
    uri: str,
    payload: Dict[str, object],
    key_id: str,
    secret: bytes,
    auth_header: str,
) -> float:
    """Perform real RFC 9421 canonicalization + SHA-512 Content-Digest + verification; return host ms."""
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    t0 = time.perf_counter()
    signed = build_rfc9421_signature(
        method=method,
        target_uri=uri,
        body=body,
        key_id=key_id,
        signing_secret=secret,
        authorization=auth_header,
    )
    ok = verify_rfc9421_signature(signed, body=body, signing_secret=secret, authorization=auth_header)
    if not ok:
        raise RuntimeError("RFC 9421 signature verification invariant violated")
    return (time.perf_counter() - t0) * 1000.0


def _sample_rtt(rng: random.Random, corridor: CorridorSpec) -> float:
    # Log-normal-like positive jitter around base_rtt_ms
    jitter = rng.gauss(0.0, corridor.rtt_jitter_ms)
    return max(corridor.base_rtt_ms * 0.6, corridor.base_rtt_ms + jitter)


def simulate_control_plane(
    corridor: CorridorSpec,
    workload: AgentWorkload,
    strategy: str,
    seed: int = 20270117,
) -> ControlPlaneMetrics:
    """Simulate Open Payments control-plane execution for a full agent session."""
    if strategy not in ("S1_PER_TX_INTERACTIVE", "S2_BOUNDED_RECURRING", "S3_SESSION_STREAM"):
        raise ValueError(f"Unknown strategy: {strategy}")

    rng = random.Random(deterministic_seed(seed, corridor.corridor_id, workload.workload_id, strategy))
    key_id = f"key-{corridor.corridor_id.lower()}"
    secret = f"op-signing-secret-{corridor.corridor_id}".encode("utf-8")
    n_calls = workload.calls_per_session

    total_http_rtts = 0
    signed_requests = 0
    canon_ms_total = 0.0
    per_call_latencies: List[float] = []

    def do_signed_rtt(method: str, endpoint: str, payload: Dict[str, object], token: str) -> float:
        nonlocal total_http_rtts, signed_requests, canon_ms_total
        total_http_rtts += 1
        signed_requests += 1
        canon_ms = _execute_signed_api_call(
            method, f"https://ase.example/{endpoint}", payload, key_id, secret, f"GNAP {token}"
        )
        canon_ms_total += canon_ms
        return _sample_rtt(rng, corridor) + HTTP_TLS_JSON_OVERHEAD_MS + ED25519_SIGN_MS + ED25519_VERIFY_MS + canon_ms

    def do_unsigned_rtt() -> float:
        nonlocal total_http_rtts
        total_http_rtts += 1
        return _sample_rtt(rng, corridor) + HTTP_TLS_JSON_OVERHEAD_MS

    if strategy == "S1_PER_TX_INTERACTIVE":
        for idx in range(n_calls):
            lat = 0.0
            # 1. Wallet address discovery (receiver)
            lat += do_unsigned_rtt()
            # 2. Incoming-payment grant + creation
            lat += do_signed_rtt("POST", "grant", {"type": "incoming-payment", "seq": idx}, "none")
            lat += do_signed_rtt(
                "POST", "incoming-payments", {"value": workload.unit_value_usd}, f"tok-in-{idx}"
            )
            # 3. Quote grant + creation
            lat += do_signed_rtt("POST", "grant", {"type": "quote", "seq": idx}, "none")
            lat += do_signed_rtt(
                "POST", "quotes", {"corridor": corridor.corridor_id, "seq": idx}, f"tok-q-{idx}"
            )
            # 4. Interactive Outgoing-payment grant + consent + continue + creation
            lat += do_signed_rtt(
                "POST",
                "grant",
                {"type": "outgoing-payment", "debitAmount": workload.unit_value_usd},
                "none",
            )
            lat += INTERACTIVE_HUMAN_CONSENT_MS
            lat += do_signed_rtt("POST", f"continue/{idx}", {"interact_ref": f"ref-{idx}"}, f"cont-{idx}")
            lat += do_signed_rtt(
                "POST",
                "outgoing-payments",
                {"quoteId": f"q-{idx}", "idempotencyKey": f"idem-{idx}"},
                f"tok-out-{idx}",
            )
            per_call_latencies.append(lat)

    elif strategy == "S2_BOUNDED_RECURRING":
        # One-time session setup: wallet discovery + 3 grants (incoming, quote, recurring outgoing) + policy consent
        setup_lat = 0.0
        setup_lat += do_unsigned_rtt()  # Wallet address discovery
        setup_lat += do_signed_rtt("POST", "grant", {"type": "incoming-payment"}, "none")
        setup_lat += do_signed_rtt("POST", "grant", {"type": "quote"}, "none")
        session_cap = round(workload.unit_value_usd * n_calls * 1.05, 6)
        setup_lat += do_signed_rtt(
            "POST",
            "grant",
            {
                "type": "outgoing-payment",
                "limits": {"debitAmount": session_cap, "interval": "R/2026-12-28T00:00:00Z/PT1H"},
            },
            "none",
        )
        setup_lat += POLICY_CONSENT_AUTOMATED_MS
        setup_lat += do_signed_rtt("POST", "continue/session", {"interact_ref": "policy-ok"}, "cont-sess")

        grant = GNAPGrant(
            grant_id="g-recurring-1",
            access_token="tok-rec-0",
            resource_type="outgoing-payment",
            interactive=True,
            debit_limit_usd=session_cap,
            interval_iso8601="R/2026-12-28T00:00:00Z/PT1H",
        )

        for idx in range(n_calls):
            lat = setup_lat if idx == 0 else 0.0
            if not grant.can_authorize(workload.unit_value_usd, now_ms=idx * workload.inter_arrival_ms):
                raise RuntimeError("Recurring GNAP grant debit limit exceeded")
            # Rotate access token periodically per RFC 9635 best practice
            if idx > 0 and idx % TOKEN_ROTATION_EVERY_N_CALLS == 0:
                lat += do_signed_rtt("POST", f"token/{grant.grant_id}", {"rotate": True}, grant.access_token)
                grant.token_rotations += 1
                grant.access_token = f"tok-rec-{grant.token_rotations}"
            # Per-call: incoming payment + quote + outgoing payment (3 HTTP RTTs)
            lat += do_signed_rtt(
                "POST", "incoming-payments", {"value": workload.unit_value_usd, "seq": idx}, "tok-in-sess"
            )
            lat += do_signed_rtt(
                "POST", "quotes", {"corridor": corridor.corridor_id, "seq": idx}, "tok-q-sess"
            )
            lat += do_signed_rtt(
                "POST",
                "outgoing-payments",
                {"quoteId": f"q-{idx}", "idempotencyKey": f"idem-{idx}"},
                grant.access_token,
            )
            grant.record_spend(workload.unit_value_usd)
            per_call_latencies.append(lat)

    else:  # S3_SESSION_STREAM
        # One-time session setup: wallet discovery + incoming grant/resource + quote grant/resource +
        # bounded outgoing grant/continue + single open outgoing payment feeding STREAM connection.
        setup_lat = 0.0
        setup_lat += do_unsigned_rtt()
        setup_lat += do_signed_rtt("POST", "grant", {"type": "incoming-payment"}, "none")
        setup_lat += do_signed_rtt(
            "POST",
            "incoming-payments",
            {"value": round(workload.unit_value_usd * n_calls, 6)},
            "tok-in-stream",
        )
        setup_lat += do_signed_rtt("POST", "grant", {"type": "quote"}, "none")
        setup_lat += do_signed_rtt("POST", "quotes", {"corridor": corridor.corridor_id}, "tok-q-stream")
        setup_lat += do_signed_rtt(
            "POST",
            "grant",
            {
                "type": "outgoing-payment",
                "limits": {"debitAmount": round(workload.unit_value_usd * n_calls * 1.05, 6)},
            },
            "none",
        )
        setup_lat += POLICY_CONSENT_AUTOMATED_MS
        setup_lat += do_signed_rtt("POST", "continue/stream", {"interact_ref": "policy-ok"}, "cont-stream")
        setup_lat += do_signed_rtt(
            "POST",
            "outgoing-payments",
            {"quoteId": "q-stream", "idempotencyKey": "idem-stream-session"},
            "tok-out-stream",
        )
        # Amortize setup latency across calls; steady-state per-call control plane overhead is 0 ms
        for idx in range(n_calls):
            per_call_latencies.append(setup_lat if idx == 0 else 0.0)

    sorted_lats = sorted(per_call_latencies)
    mean_lat = sum(per_call_latencies) / len(per_call_latencies)
    p95_idx = min(len(sorted_lats) - 1, int(math.ceil(0.95 * len(sorted_lats))) - 1)
    p95_lat = sorted_lats[p95_idx]
    sla_viol = sum(1 for x in per_call_latencies if x > workload.latency_sla_ms) / len(per_call_latencies)

    # Quote-lock hedging spread depends on hold window (S3 refreshes STREAM dynamic exchange rate on every packet)
    effective_hold_s = workload.quote_hold_s if strategy != "S3_SESSION_STREAM" else 0.5
    hedging_bps = compute_quote_lock_hedging_spread_bps(
        corridor.daily_fx_vol, effective_hold_s, corridor.region_class
    )

    # Cloud/ASE compute + database write cost per signed HTTP API transaction ($0.000045/signed API call)
    infra_cost_total = signed_requests * 0.000045
    infra_cost_per_call = infra_cost_total / n_calls
    infra_pct = (infra_cost_per_call / workload.unit_value_usd) * 100.0

    return ControlPlaneMetrics(
        strategy=strategy,
        corridor_id=corridor.corridor_id,
        workload_id=workload.workload_id,
        calls_per_session=n_calls,
        unit_value_usd=workload.unit_value_usd,
        total_http_rtts=total_http_rtts,
        rtts_per_call=round(total_http_rtts / n_calls, 3),
        rfc9421_signed_requests=signed_requests,
        measured_sig_canon_ms_total=round(canon_ms_total, 3),
        mean_control_latency_per_call_ms=round(mean_lat, 2),
        p95_control_latency_per_call_ms=round(p95_lat, 2),
        sla_violation_rate=round(sla_viol, 4),
        quote_lock_hedging_spread_bps=hedging_bps,
        infra_cost_per_call_usd=round(infra_cost_per_call, 7),
        infra_overhead_pct_of_value=round(infra_pct, 4),
    )
