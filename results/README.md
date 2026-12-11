# Evaluation artifacts

- [evaluation.json](evaluation.json) records all decision suites with three complete executions, per-class metrics, claim-level decisions, risk signals and batch timings. `semantic_support_rate` is a legacy field for **automatic report checks** including routing, confidence, amounts, expected clauses and structural citation validity. Direct source validation is reported separately in the [manual citation audit](citation-audit.md).
- [operational-metrics.json](operational-metrics.json) records single-claim stage latency, extraction field checks, schema and handoff probes, cost assumptions, specialist statuses and concurrency measurements.
- [example-decision.json](example-decision.json) is the actual CLM-SYN-001 CLI report.
- [contract-retrieval.json](contract-retrieval.json) and [narrative-ranking.json](narrative-ranking.json) are separate lexical/E5 experiments. They contain no vision results.

Reproduce from the repository root on the same machine with the phases and artifacts in [FINAL_VERIFICATION.md](../FINAL_VERIFICATION.md).

```powershell
python -m evaluation.final_checks --runs 5 --eur-hour 0.10 --output-dir results
python -m vericlaim.retrieval_benchmark --embedding-model C:/models/e5
python -m evaluation.narrative_semantics_benchmark --embedding-model C:/models/e5
```

The measurements used Windows and Python 3.14 on an Intel Core i5-1135G7 with four cores and eight logical processors. The optional `psutil` benchmark sampler records combined process-tree resident memory at 15 ms intervals. Its result may count shared pages more than once and miss a spike between samples. Without it, RSS is unavailable and the same benchmark still runs.

The five labeled suites comprise 74 unique synthetic scenarios. The extra demo is unlabeled and reported separately. Repetitions check repeatability and do not add independent cases. The final 14 labels were recorded before parser changes and kept as authored, with SHA-256 `8f7841d39ca65c9fa9adefff200a402793edf0a74e6641d355f8c0fc97a9eb98`. The same implementation agent authored the holdout labels. The cases share a small trusted policy template and deliberately structured quotes, so they do not establish real-world insurer accuracy, generalized repair-estimate extraction or population fraud performance.

| Set | Unique cases | Accuracy and macro F1 | Review rate | Automatic coverage |
| --- | ---: | ---: | ---: | ---: |
| Official development | 4 | 100% | 50.0% | 50.0% |
| Published synthetic | 18 | 100% | 55.6% | 44.4% |
| Audit regressions | 22 | 100% | 63.6% | 36.4% |
| Prior holdout | 16 | 100% | 62.5% | 37.5% |
| Final prospective holdout | 14 | 100% | 64.3% | 35.7% |

All labeled suites had 100% per-class precision and recall, 100% structural citation validity and no unsupported automatic decisions across three runs. Raw CLI output hashes agreed within each suite. The final holdout includes three covered, two excluded and nine review cases. The operational split counted 8/8 correct on intact inputs and 6/6 on missing, corrupt or conflicting attachment cases. That split groups by source integrity rather than narrative ambiguity.

The extraction set produced 35/35 exact fields across scopes, totals, quote dates and line items. Four document stages lacked a document and one of ten attempted document stages was partial after a deliberately corrupt attachment. The form specialist completed 14/14. There were zero image attempts in this holdout. The separate parallel benchmark exercised a raster and degraded PDF. Three malformed schema records, one schema-valid cross-claim record and four malformed worker proposals were rejected.

| Final holdout single-claim latency | Mean | Median | p95 |
| --- | ---: | ---: | ---: |
| CLI end to end | 1,450 ms | 1,439 ms | 1,643 ms |
| Intake | 34 ms | 34 ms | 44 ms |
| Specialist extraction wall time | 37 ms | 39 ms | 60 ms |
| Form | 18 ms | 19 ms | 21 ms |
| Document | 30 ms | 37 ms | 58 ms |
| Analysis and validation | 20 ms | 21 ms | 26 ms |
| Arbiter and report | 168 ms | 169 ms | 193 ms |

The cold Python process and imports contribute most of the measured CLI time on these lightweight dossiers. In the PDF/raster benchmark, two specialists reduced median extraction from 1.487 s to 0.798 s, with sampled median combined RSS rising from 105.0 MiB to 138.3 MiB. Three workers provided no median extraction improvement. The benchmark preserved report and EvidenceStore identity across configurations. At an assumed €0.10 compute-hour, the measured single-claim mean costs about €0.000040 per claim and incurs zero external API charges. Training, storage, staff time and real image inference are outside that estimate.

CLM-SYN-004 is the official fraud disagreement. The supplied label is low. The model records unknown because the dossier's bodywork quote does not support a relevant amount or chronology comparison for engine failure. This counts as a low-class false negative against the supplied labels, and it does not change the contract-based exclusion. There are no labeled confirmed-fraud cases. CLM-SYN-003's 0.75 risk score is a sum of two explainable signals and supports review.

On the four official risk labels, accuracy was 75% and observed-tier macro F1 was 0.778. Precision and recall were 1.0 and 1.0 for high, 1.0 and 0.5 for low, and 0.5 and 1.0 for unknown. The official score distribution was one 0.00, one 0.75 and two unknowns. These four unique cases had zero false high signals against the available labels.

On 18 production-topic retrieval queries, both engines resolved 17/17 expected mandatory clauses. E5 supplemental Recall@3 and MRR were 0.958 and 0.833, compared with 0.167 and 0.167 for BM25. E5 returned hits on 3/6 negative queries, compared with 0/6 for BM25, and had 14 irrelevant supplemental hits in total compared with 2. Median query time was 7.71 ms versus 0.244 ms after setup. This trade-off supports optional E5 ranking for supplemental clauses only. Prototype E5 narrative ranking classified 6/15 examples correctly, compared with 11/15 for the conservative rules. Arabic remains review-only.
