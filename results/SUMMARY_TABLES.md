# Empirical Benchmark Summary Tables (`open-payments-agent-bench`)

Deterministic run (`seed=20270117`), completed in **0.253 s**.

## Table 1: Open Payments Control-Plane Amortization (Workload W1: $0.002 x 200 calls)

| Corridor | Strategy | RTTs/Call | Mean Ctrl Latency (ms) | SLA Violation Rate | Infra Overhead (% of $0.002) |
| :--- | :--- | ---: | ---: | ---: | ---: |
| USD_USD | `S1_PER_TX_INTERACTIVE` | 8.000 | 1061.38 | 100.0% | 15.75% |
| USD_USD | `S2_BOUNDED_RECURRING` | 3.040 | 81.10 | 0.0% | 6.83% |
| USD_USD | `S3_SESSION_STREAM` | 0.040 | 1.16 | 0.0% | 0.08% |
| USD_MXN | `S1_PER_TX_INTERACTIVE` | 8.000 | 1548.21 | 100.0% | 15.75% |
| USD_MXN | `S2_BOUNDED_RECURRING` | 3.040 | 263.74 | 0.5% | 6.83% |
| USD_MXN | `S3_SESSION_STREAM` | 0.040 | 3.74 | 0.5% | 0.08% |
| USD_PHP | `S1_PER_TX_INTERACTIVE` | 8.000 | 2020.33 | 100.0% | 15.75% |
| USD_PHP | `S2_BOUNDED_RECURRING` | 3.040 | 453.23 | 17.5% | 6.83% |
| USD_PHP | `S3_SESSION_STREAM` | 0.040 | 6.46 | 0.5% | 0.08% |
| USD_KES | `S1_PER_TX_INTERACTIVE` | 8.000 | 2364.87 | 100.0% | 15.75% |
| USD_KES | `S2_BOUNDED_RECURRING` | 3.040 | 571.20 | 85.5% | 6.83% |
| USD_KES | `S3_SESSION_STREAM` | 0.040 | 8.47 | 0.5% | 0.08% |
| EUR_NGN | `S1_PER_TX_INTERACTIVE` | 8.000 | 2634.07 | 100.0% | 15.75% |
| EUR_NGN | `S2_BOUNDED_RECURRING` | 3.040 | 685.31 | 98.5% | 6.83% |
| EUR_NGN | `S3_SESSION_STREAM` | 0.040 | 9.13 | 0.5% | 0.08% |

## Table 2: ILPv4 + STREAM Packet Sizing & Liquidity Dynamics ($15.00 Transfer)

| Corridor | Hops | Packets Fulfilled | F08 Rejects | T04 Rejects | R00 Rejects | Goodput | Stream Time (ms) | Effective Spread (bps) | Value Conserved |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| USD_USD | 1 | 9 | 0 | 0 | 0 | 100.0% | 82.3 | 5.00 | True |
| USD_MXN | 2 | 10 | 1 | 0 | 0 | 90.9% | 447.1 | 27.99 | True |
| USD_PHP | 2 | 11 | 1 | 0 | 0 | 91.7% | 601.9 | 41.96 | True |
| USD_KES | 3 | 37 | 1 | 3 | 0 | 90.2% | 2474.7 | 74.83 | True |
| EUR_NGN | 3 | 82 | 1 | 10 | 3 | 85.4% | 6580.3 | 134.44 | True |

## Table 3: Autonomous Retry Idempotency Audit (5% Ambiguous HTTP Timeout, n=1,000 trials)

| Corridor | Naive Duplicate Rate | Naive Excess Spend | Idempotent Duplicate Rate | Stale-Quote Aborts Guarded |
| :--- | ---: | ---: | ---: | ---: |
| USD_USD | 4.90% | +5.10% | **0.00%** | 0 |
| USD_MXN | 5.50% | +5.70% | **0.00%** | 0 |
| USD_PHP | 4.90% | +5.30% | **0.00%** | 0 |
| USD_KES | 4.40% | +4.70% | **0.00%** | 0 |
| EUR_NGN | 5.90% | +6.10% | **0.00%** | 0 |

## Table 4: Quote-Lock Window vs. Adverse-Selection FX Spread (`EUR_NGN` & `USD_KES`)

| Corridor | Daily Vol | Quote Lock (s) | Base Spread (bps) | Hedging Spread (bps) | Total Spread (bps) | Expiry Abort Rate |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| USD_KES | 1.40% | 5s | 75.0 | 0.94 | 75.94 | 84.70% |
| USD_KES | 1.40% | 30s | 75.0 | 2.29 | 77.29 | 13.60% |
| USD_KES | 1.40% | 60s | 75.0 | 3.24 | 78.24 | 3.30% |
| USD_KES | 1.40% | 120s | 75.0 | 4.58 | 79.58 | 0.60% |
| USD_KES | 1.40% | 300s | 75.0 | 7.24 | 82.24 | 0.00% |
| EUR_NGN | 2.80% | 5s | 135.0 | 1.87 | 136.87 | 84.80% |
| EUR_NGN | 2.80% | 30s | 135.0 | 4.58 | 139.58 | 16.70% |
| EUR_NGN | 2.80% | 60s | 135.0 | 6.48 | 141.48 | 2.30% |
| EUR_NGN | 2.80% | 120s | 135.0 | 9.16 | 144.16 | 0.30% |
| EUR_NGN | 2.80% | 300s | 135.0 | 14.48 | 149.48 | 0.00% |

## Table 5: Effective Take-Rate (%) & UN SDG 10.c (<=3.0%) Minimum Viable Payment Crossover

| Corridor | Card Rail Min for <=3% | Legacy RPW Min for <=3% | Open Payments S1 Min | Open Payments S2 Min | Open Payments+STREAM S3 Min | S3 Take-Rate at $0.05 | S3 Take-Rate at $15.00 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| USD_USD | $300.0000 | $300.0000 | $0.0107 | $0.0046 | **$0.0002** | 0.061% | 0.050% |
| USD_MXN | $300.0000 | Impossible (>3% floor) | $0.0116 | $0.0050 | **$0.0002** | 0.293% | 0.282% |
| USD_PHP | $300.0000 | Impossible (>3% floor) | $0.0123 | $0.0053 | **$0.0002** | 0.433% | 0.422% |
| USD_KES | $300.0000 | Impossible (>3% floor) | $0.0141 | $0.0061 | **$0.0002** | 0.764% | 0.753% |
| EUR_NGN | $300.0000 | Impossible (>3% floor) | $0.0196 | $0.0084 | **$0.0003** | 1.367% | 1.356% |
