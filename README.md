# open-payments-agent-bench

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-green.svg)](pyproject.toml)

A zero-dependency, deterministic Python protocol-verification and empirical benchmark suite evaluating **sub-cent to micro-remittance payments for autonomous AI agents** over the **Open Payments** control plane (**GNAP / RFC 9635** + **HTTP Message Signatures / RFC 9421**) and the **Interledger Protocol v4 (ILPv4 / RFC-0027)** + **STREAM (RFC-0029)** packet-switched data plane.

## Motivation

Legacy payment rails impose fixed per-transaction fee floors (e.g., `2.9% + $0.30` on payment cards; `6.36%` global average plus fixed charges on cross-border remittances per World Bank *Remittance Prices Worldwide*) that render sub-dollar cross-border payments economically infeasible. Autonomous AI agents—executing sub-cent API/inference queries, streaming `$0.05` micro-payouts to data verification workers across emerging markets, or procuring cross-border tools—require open, interoperable, packet-switched settlement.

Yet deploying autonomous agents over Open Payments and ILPv4 introduces distinct systems and economic challenges that have not been systematically quantified across heterogeneous Global South corridors:

1. **Control-Plane Amortization**: Per-transaction interactive GNAP grants (`S1`) incur 8 HTTP round-trips plus consent latency per payment, exceeding sub-second agent SLAs and imposing >15% infrastructure overhead on `$0.002` calls.
2. **Packet Sizing & Bilateral Liquidity Contention**: Multi-hop cross-border connectors enforce tight `maxPacketAmount` ceilings (`F08`), bilateral peer liquidity lines (`T04`), and expiry windows (`R00`).
3. **Autonomous Retry Safety**: Unbounded LLM/agent retry loops under ambiguous HTTP commit timeouts create systematic duplicate-debit exposure unless strict idempotency keys and quote-expiry guards are enforced.
4. **Quote-Lock Adverse Selection**: Long-lived fixed-rate Open Payments quotes grant high-frequency agents a free short-dated FX option, forcing connectors in volatile corridors (`USD->KES`, `EUR->NGN`) to widen spreads.

## Architecture & Protocol Fidelity

| Module | Standards Implemented / Modeled | Core Mechanisms |
| :--- | :--- | :--- |
| `benchmark/protocol_specs.py` | ILPv4 (RFC-0027), STREAM (RFC-0029), GNAP (RFC 9635), HTTP Message Signatures (RFC 9421) | `ILPPrepare`/`ILPFulfill`/`ILPReject`, real SHA-256 hashlock preimage derivation & verification, RFC-0027 error codes (`F08`, `T04`, `R00`, `F05`), RFC 9421 canonical signature-base + SHA-512 `Content-Digest`, GNAP debit/interval bounds |
| `benchmark/corridors.py` | Multi-hop topologies & realistic agent workloads | 5 corridors (`USD_USD`, `USD_MXN`, `USD_PHP`, `USD_KES`, `EUR_NGN`) and 4 workloads (`$0.002` API metering, `$0.05` micro-task payouts, `$0.50` agentic tool calls, `$15.00` micro-remittances) |
| `benchmark/op_control_plane.py` | Open Payments API lifecycle | Compares `S1_PER_TX_INTERACTIVE`, `S2_BOUNDED_RECURRING`, and `S3_SESSION_STREAM` + short-maturity Bachelier option-cost FX hedging model |
| `benchmark/ilp_stream_engine.py` | RFC-0027 + RFC-0029 packet switching | Multi-hop connector routing, `F08` ceiling discovery, `T04` bilateral liquidity depletion & async refill backoff, `R00` timeout recovery, strict value conservation |
| `benchmark/settlement_verifier.py` | Failure-mode & inclusion analysis | Ambiguous-timeout idempotency audit, quote-lock sweep, and rail fee-floor / UN SDG 10.c (`<= 3.0%`) crossover computation |

## Quickstart (Zero Runtime Dependencies)

```bash
# 1. Run all 5 deterministic experiments (seed=20270117, completes in <0.5s)
python3 -m benchmark.run_all

# 2. Verify all 28 protocol-invariant and reproducibility tests
pytest -v
```

Generated artifacts are saved to [`results/`](results/):
- `results/exp1_control_plane.csv`
- `results/exp2_ilp_stream.csv`
- `results/exp3_idempotency_audit.csv`
- `results/exp4_quote_lock_fx.csv`
- `results/exp5_rail_fee_comparison.csv`
- `results/benchmark_results.json`
- `results/SUMMARY_TABLES.md`

## Headline Empirical Results (`seed=20270117`, cross-platform SHA-256 deterministic)

- **Control-Plane Speedup (W1: `$0.002` x 200 calls)**: On `USD_KES`, session-amortized STREAM (`S3`) reduces HTTP round-trips from **8.000 -> 0.040 RTTs/call (200x)**, cuts mean control latency from **2,354.91 ms -> 7.51 ms (313x)**, drops SLA violations from **100.0% -> 0.5%**, and reduces infrastructure overhead from **15.75% -> 0.08%** of transaction value.
- **Multi-Hop ILPv4 + STREAM Resilience (`$15.00` transfer)**: Across all 5 corridors—including liquidity-constrained 3-hop `EUR_NGN` triggering `1 F08`, `7 T04`, and `3 R00` rejections (86.9% goodput)—STREAM converges cleanly with **100% value conservation** and **170/170 verified SHA-256 hashlock fulfillments**.
- **Retry Idempotency Invariant**: Under a 5% ambiguous HTTP commit-timeout rate (`n=1,000` trials/corridor), naive agent retries suffer **2.70%–5.70% duplicate debits (`+3.00%` to `+6.20%` excess spend)**, whereas deterministic Open Payments idempotency keys enforce **0.00% duplicate debits** across all 15,000 simulated submissions.
- **Quote-Lock vs. FX Volatility (`EUR_NGN`, 2.80% daily vol)**: Extending fixed quote locks from `5s` to `300s` cuts agent expiry aborts from **84.90% -> 0.00%** at the cost of a **7.7x** increase in adverse-selection hedging spread (`1.87 -> 14.48 bps`).
- **UN SDG 10.c (`<= 3.0%`) Inclusion Crossover**: Legacy cards (`2.9% + $0.30`) require **$300.00** to reach `<= 3.0%`; legacy cross-border MTOs cannot reach `3.0%` at any value in the four Global South corridors; Open Payments + STREAM (`S3`) stays `<= 3.0%` down to **$0.0002–$0.0003**, delivering `$0.05` cross-border micro-payouts at **0.293% (`USD_MXN`)**, **0.764% (`USD_KES`)**, and **1.367% (`EUR_NGN`)**.

## License

Released under the [MIT License](LICENSE).
