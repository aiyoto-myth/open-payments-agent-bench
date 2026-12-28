"""Authentic protocol data structures and cryptographic primitives for:
- ILPv4 (Interledger RFC-0027): Prepare, Fulfill, Reject packets and standard error codes.
- STREAM (Interledger RFC-0029): Multiplexed money/data frames with SHA-256 hashlock derivation.
- Open Payments Control Plane: Wallet Addresses, GNAP grants (RFC 9635), Quotes,
  Incoming/Outgoing Payments, and HTTP Message Signature canonicalization (RFC 9421).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Optional, Tuple


class ILPErrorCode(str, Enum):
    """Standard ILPv4 Reject error codes per Interledger RFC-0027."""

    # Final errors (Fxx) — do not retry unchanged
    F00_BAD_REQUEST = "F00"
    F02_UNREACHABLE = "F02"
    F05_WRONG_CONDITION = "F05"
    F06_UNEXPECTED_PAYMENT = "F06"
    F08_AMOUNT_TOO_LARGE = "F08"
    F99_APPLICATION_ERROR = "F99"

    # Temporary errors (Txx) — may retry with backoff / smaller amount
    T00_INTERNAL_ERROR = "T00"
    T01_PEER_UNREACHABLE = "T01"
    T03_CONNECTOR_BUSY = "T03"
    T04_INSUFFICIENT_LIQUIDITY = "T04"
    T05_RATE_LIMITED = "T05"

    # Relative errors (Rxx) — sender/receiver relative faults
    R00_TRANSFER_TIMED_OUT = "R00"
    R01_INSUFFICIENT_SOURCE_AMOUNT = "R01"
    R02_INSUFFICIENT_TIMEOUT = "R02"


@dataclass(frozen=True)
class ILPPrepare:
    """ILPv4 Prepare packet (RFC-0027 Section 3.1)."""

    packet_id: int
    destination: str
    amount_minor: int  # integer minor units (e.g., 10^-6 USD = micro-USD)
    expires_at_ms: float
    execution_condition: bytes  # 32-byte SHA-256 hash of fulfillment
    data: bytes = b""


@dataclass(frozen=True)
class ILPFulfill:
    """ILPv4 Fulfill packet (RFC-0027 Section 3.2)."""

    packet_id: int
    fulfillment: bytes  # 32-byte preimage where SHA-256(fulfillment) == execution_condition
    delivered_minor: int
    data: bytes = b""


@dataclass(frozen=True)
class ILPReject:
    """ILPv4 Reject packet (RFC-0027 Section 3.3)."""

    packet_id: int
    code: ILPErrorCode
    triggered_by: str
    message: str
    received_amount_minor: int = 0
    maximum_amount_minor: int = 0  # Populated on F08 (Amount Too Large) per RFC-0027


def deterministic_seed(base_seed: int, *parts: object) -> int:
    """Derive a cross-process deterministic PRNG seed independent of PYTHONHASHSEED."""
    h = hashlib.sha256()
    h.update(str(base_seed).encode("utf-8"))
    for p in parts:
        h.update(b"|")
        h.update(str(p).encode("utf-8"))
    return int.from_bytes(h.digest()[:8], "big")


def derive_stream_fulfillment_and_condition(
    shared_secret: bytes, sequence: int, payload: bytes = b""
) -> Tuple[bytes, bytes]:
    """Derive deterministic 32-byte STREAM fulfillment and SHA-256 execution condition (RFC-0029)."""
    msg = sequence.to_bytes(8, "big") + payload
    fulfillment = hmac.new(shared_secret, msg, hashlib.sha256).digest()
    condition = hashlib.sha256(fulfillment).digest()
    return fulfillment, condition


def verify_ilp_fulfillment(condition: bytes, fulfillment: bytes) -> bool:
    """Verify RFC-0027 cryptographic hashlock: SHA-256(fulfillment) == execution_condition."""
    if len(condition) != 32 or len(fulfillment) != 32:
        return False
    return hmac.compare_digest(hashlib.sha256(fulfillment).digest(), condition)


@dataclass
class GNAPGrant:
    """Open Payments GNAP access grant (RFC 9635) with optional recurring spending limits."""

    grant_id: str
    access_token: str
    resource_type: str  # "incoming-payment", "quote", "outgoing-payment"
    interactive: bool
    debit_limit_usd: Optional[float] = None
    interval_iso8601: Optional[str] = None  # e.g., "R/2026-12-28T00:00:00Z/PT1H"
    spent_usd: float = 0.0
    created_at_ms: float = 0.0
    expires_at_ms: float = 3_600_000.0
    token_rotations: int = 0

    def can_authorize(self, amount_usd: float, now_ms: float) -> bool:
        if now_ms > self.expires_at_ms:
            return False
        if self.debit_limit_usd is None:
            return True
        return (self.spent_usd + amount_usd) <= self.debit_limit_usd + 1e-12

    def record_spend(self, amount_usd: float) -> None:
        self.spent_usd += amount_usd


@dataclass
class OpenPaymentsQuote:
    """Open Payments Quote locking debitAmount, receiveAmount, and FX rate until expiresAt."""

    quote_id: str
    corridor_id: str
    debit_amount_usd: float
    receive_amount_dest: float
    quoted_fx_rate: float
    fx_spread_bps: float
    created_at_ms: float
    expires_at_ms: float
    idempotency_key: str

    def is_expired(self, now_ms: float) -> bool:
        return now_ms > self.expires_at_ms


@dataclass
class RFC9421SignedRequest:
    """Canonicalized HTTP Message Signature (RFC 9421) metadata for Open Payments API calls."""

    method: str
    target_uri: str
    content_digest: str
    signature_base: str
    signature_b64: str
    key_id: str
    created_unix: int


def build_rfc9421_signature(
    method: str,
    target_uri: str,
    body: bytes,
    key_id: str,
    signing_secret: bytes,
    authorization: Optional[str] = None,
    created_unix: int = 1798440000,
) -> RFC9421SignedRequest:
    """Construct an authentic RFC 9421 signature base and SHA-512 Content-Digest header.

    Open Payments mandates RFC 9421 HTTP Message Signatures (using Ed25519 keys published via
    wallet address JWKS). To keep this reference benchmark zero-dependency on standard Python,
    canonicalization and SHA-512 Content-Digest are computed verbatim while the final signature
    bytes use HMAC-SHA256 as a deterministic stand-in; Ed25519 sign/verify latency is accounted
    explicitly in control-plane timing models.
    """
    digest_b64 = base64.b64encode(hashlib.sha512(body).digest()).decode("ascii")
    content_digest = f"sha-512=:{digest_b64}:"

    covered = ["@method", "@target-uri"]
    lines = [
        f'"@method": {method.upper()}',
        f'"@target-uri": {target_uri}',
    ]
    if body:
        covered.extend(["content-digest", "content-length"])
        lines.append(f'"content-digest": {content_digest}')
        lines.append(f'"content-length": {len(body)}')
    if authorization:
        covered.append("authorization")
        lines.append(f'"authorization": {authorization}')

    covered_str = " ".join(f'"{c}"' for c in covered)
    sig_params = f'({covered_str});created={created_unix};keyid="{key_id}";alg="ed25519"'
    lines.append(f'"@signature-params": {sig_params}')
    signature_base = "\n".join(lines)

    sig_raw = hmac.new(signing_secret, signature_base.encode("utf-8"), hashlib.sha256).digest()
    sig_b64 = base64.b64encode(sig_raw).decode("ascii")
    return RFC9421SignedRequest(
        method=method.upper(),
        target_uri=target_uri,
        content_digest=content_digest,
        signature_base=signature_base,
        signature_b64=sig_b64,
        key_id=key_id,
        created_unix=created_unix,
    )


def verify_rfc9421_signature(
    req: RFC9421SignedRequest,
    body: bytes,
    signing_secret: bytes,
    authorization: Optional[str] = None,
) -> bool:
    """Verify RFC 9421 Content-Digest and signature base integrity."""
    rebuilt = build_rfc9421_signature(
        method=req.method,
        target_uri=req.target_uri,
        body=body,
        key_id=req.key_id,
        signing_secret=signing_secret,
        authorization=authorization,
        created_unix=req.created_unix,
    )
    return hmac.compare_digest(req.content_digest, rebuilt.content_digest) and hmac.compare_digest(
        req.signature_b64, rebuilt.signature_b64
    )
