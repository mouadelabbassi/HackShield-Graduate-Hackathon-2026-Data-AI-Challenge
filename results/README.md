# Evaluation artifacts

- [evaluation.json](evaluation.json) records all decision suites with three complete executions, per-class metrics, claim-level decisions, risk signals and batch timings. `citation_validity_rate` measures structural citation checks. `report_checks_pass_rate` adds checks of routing, confidence, amounts, and label agreement where specified. The [manual citation audit](citation-audit.md) separately compares claims with source material.
- [operational-metrics.json](operational-metrics.json) records single-claim stage latency, extraction field checks, schema and handoff probes, cost assumptions, specialist statuses and concurrency measurements.
- [example-decision.json](example-decision.json) is the actual CLM-SYN-001 CLI report.
- [contract-retrieval.json](contract-retrieval.json) and [narrative-ranking.json](narrative-ranking.json) are separate lexical/E5 experiments. They contain no vision results.
- [damage-type-comparison.json](damage-type-comparison.json) measures type agreement on synthetic accepted observations. It does not measure detector precision or recall on images.

Reproduce from the repository root on the same machine with the phases and artifacts in [FINAL_VERIFICATION.md](../FINAL_VERIFICATION.md).

```powershell
python -m evaluation.final_checks --runs 5 --eur-hour 0.10 --output-dir results --dashboard-artifact vericlaim/web/evaluation.json
python -m evaluation.damage_type_benchmark
python -m vericlaim.retrieval_benchmark --embedding-model C:/models/e5
python -m evaluation.narrative_semantics_benchmark --embedding-model C:/models/e5
```

The operational rerun used Windows, Python 3.12.16 and an Intel Core i5-1135G7. The final-check command writes the complete results and returns code 1 when outcome agreement is below 100%. The release rerun returned 1 for three conservative abstentions against expected approvals. The optional `psutil` sampler measures combined process-tree RSS at 15 ms intervals. It is subject to sampling error and shared-page duplication. RSS was unavailable for this no-vision benchmark run.

Repetitions check repeatability. Unique case counts below are per run. The published group comprises the original five labeled suites plus 28 earlier semantic stress and control cases. The extra official demo is unlabeled. The 13 release-audit examples retain their original labels. The separate 18-case synthetic challenge was frozen before execution and left untuned. Both label digests are recorded in the artifact. The cases share a small policy template and structured quotes. Their results estimate performance on these synthetic scenarios.

The six [payment regressions](../evaluation/payment_regression_cases.json) have a separate denominator. A reconciled quote with an unrelated priced mirror supports an €825 eligible subtotal and €675 net after the €150 deductible. Removing the priced fender from the declared scope produces review without an estimate in English and French. The reverse mismatch and an unreconciled total also require review. Two separately priced operations on a single declared fender can both be eligible when the amount and incident linkage agree. The fixed three-class macro F1 includes the absent denial class.

| Group | Decision accuracy | Macro F1 | Automatic precision and coverage | Review recall and rate | Structural citations |
| --- | ---: | ---: | ---: | ---: | ---: |
| Published | 100/102 (98.04%) | 0.980 | 100%, 36/102 | 100%, 66/102 | 100% |
| Original release audit | 13/13 | 1.000 | 100%, 3/13 | 100%, 10/13 | 100% |
| Frozen release challenge | 17/18 (94.44%) | 0.920 | 100%, 5/18 | 100%, 13/18 | 100% |
| Payment reconciliation regressions | 6/6 | 0.667 | 100%, 2/6 | 100%, 4/6 | 100% |

| Group and outcome | Label support | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: |
| Published, covered | 23 | 100% | 91.30% | 0.955 |
| Published, not covered | 15 | 100% | 100% | 1.000 |
| Published, human review | 64 | 96.97% | 100% | 0.985 |
| Original audit, covered | 2 | 100% | 100% | 1.000 |
| Original audit, not covered | 1 | 100% | 100% | 1.000 |
| Original audit, human review | 10 | 100% | 100% | 1.000 |
| Frozen challenge, covered | 3 | 100% | 66.67% | 0.800 |
| Frozen challenge, not covered | 3 | 100% | 100% | 1.000 |
| Frozen challenge, human review | 12 | 92.31% | 100% | 0.960 |

There were zero unsupported approvals and zero unsupported denials across the three runs of each group under the case labels and report checks. Raw CLI output hashes agreed within each suite. The original 74-case subset now has 28 automatic outcomes and 46 reviews. Its sole decision mismatch is CLM-SYN-001. The other published mismatch, `semantic-05`, also supplies a side without linking a particular part to the incident. The frozen challenge mismatch, `release-11`, is a multi-part French assertion with the directional adjective `droit`, which the current parser leaves unresolved. The challenge results retain this abstention.

The extraction set produced 35/35 exact fields across scopes, totals, quote dates and line items. Four document stages lacked a document and one of ten attempted document stages was partial after a deliberately corrupt attachment. The form specialist completed 14/14. There were zero image attempts in this holdout. The separate parallel benchmark exercised a raster and degraded PDF. Three malformed schema records, one schema-valid cross-claim record and four malformed worker proposals were rejected.

| Final holdout single-claim latency | Mean | Median | p95 |
| --- | ---: | ---: | ---: |
| CLI end to end | 3,317 ms | 3,071 ms | 5,395 ms |
| Intake | 76 ms | 72 ms | 138 ms |
| Specialist extraction wall time | 64 ms | 63 ms | 112 ms |
| Form | 32 ms | 29 ms | 43 ms |
| Document | 51 ms | 60 ms | 108 ms |
| Analysis and validation | 42 ms | 39 ms | 62 ms |
| Arbiter and report | 427 ms | 407 ms | 607 ms |

Cold startup and imports account for most of the measured CLI time on these lightweight dossiers. The PDF/raster benchmark took 6.486 s median with one specialist worker, 4.805 s with two and 4.633 s with three. It preserved report and EvidenceStore identity across configurations. At an assumed €0.10 compute-hour, the measured single-claim mean costs about €0.000092 and incurs zero external API charges. Training, storage, staff time and model inference use separate cost scopes.

CLM-SYN-001 and CLM-SYN-004 now return unknown against the two official low labels. The first lacks incident linkage for its quote. The second offers bodywork amounts and dates for an engine failure. CLM-SYN-003 retains a 0.75 risk score from two cited signals and routes to fraud review. The labels contain no confirmed-fraud cases.

On the four official risk labels, accuracy and observed-tier macro F1 were both 50%. Precision and recall were 100% each for high, 0% each for low, and 33.33% and 100% for unknown. Each run returned one 0.75 score and three unknowns. There were zero false high signals against these four labels.

On 18 production-topic retrieval queries, both engines resolved 17/17 expected mandatory clauses. E5 supplemental Recall@3 and MRR were 0.958 and 0.833, compared with 0.167 and 0.167 for BM25. E5 returned hits on 3/6 negative queries, compared with 0/6 for BM25, and had 14 irrelevant supplemental hits in total compared with 2. Median query time was 7.71 ms versus 0.244 ms after setup. This trade-off supports optional E5 ranking for supplemental clauses only. The rerun of prototype E5 narrative ranking classified 6/15 examples correctly, compared with 11/15 for the conservative rules. Arabic remains review-only.

## Earlier semantic reliability experiment

The six supplied reproductions all yielded €1,050 with valid citations at `f8e9be2`. The [12-case stress replay](../evaluation/semantic_stress_cases.json) combines those six with six authored cases because the other six independent audit cases were unavailable. The separate [16-case control set](../evaluation/semantic_controls_cases.json) contains supported coverage, supported exclusions, unrelated damage and date conflicts. Both authored sets were labeled before the code changes. They serve as development regressions and controls.

The parser now requires a recognized English or French event assertion and extracts panel scope from the predicate's target or a recognized event-summary location. Matching an event noun and body-part words anywhere in a sentence supplies no event proof. Unsupported phrasing and distinct event assertions abstain. ISO dates attached to an assertion are checked against the structured incident date in consistency and arbitration. Relative historical references trigger human review. Recognized lateral summaries still rely on the quote and the other existing policy and evidence checks.

| Set | Accuracy before → after | Automatic outcomes after | Review after | Unsupported approvals before → after |
| --- | ---: | ---: | ---: | ---: |
| 12-case reconstructed stress replay | 3/12 → 12/12 | 2/12 | 10/12 | 9 → 0 |
| 16 separate controls, before the corrective sprint | 12/16 → 16/16 | 7/16 | 9/16 | 4 → 0 |

The historical table preserves the earlier comparison. In the corrective sprint the controls scored 15/16 and macro F1 0.945 after the side-only quote moved to review. The stress replay remains 12/12 with macro F1 0.667 because the fixed three-class average includes the absent denial class.

The synthetic damage-type experiment recognized all seven explicitly reported, matching types on accepted detector records, up from zero acknowledgments with the previous zone-only comparison. It produced zero advisories on nine negative controls. An agreement cites the form and image observations and leaves part, side, age, chronology and cause unresolved. It contributes neither a fraud signal nor a repair entitlement. A different class, a low score, an SVG caption or an empty result establishes no contradiction or absence of damage.

## Real vehicle image model

[vehide-benchmark.json](vehide-benchmark.json) records the frozen Kaggle holdout metrics and the separate local CPU verification. The download identifies a scratch-trained YOLO11m-seg at 768 px. Kaggle reported ONNX parity across 16 images, with 22 matched detections and zero failures. VeriClaim used the verified ONNX export for the CPU tests.

The original CPU smoke recorded official decisions before the repair-grounding correction. Current official decisions are in [evaluation.json](evaluation.json). CLM-SYN-001 now abstains without an estimate; that change applies in both CPU vision and core modes.

| VehiDE holdout, 2,322 images | Boxes | Segmentation |
| --- | ---: | ---: |
| mAP@50 | 41.8256% | 37.4503% |
| mAP@50–95 | 26.0371% | 19.9930% |
| Precision at the operating threshold | 46.2045% | 42.6942% |
| Recall at the operating threshold | 34.9254% | 32.2720% |

The development precision/recall gate failed. The holdout audit excluded two images and flagged 86 residual near-duplicates. Those flags limit conclusions about independent generalization. The local integration sample consists of targeted development images and a corrupted control. Its purpose is to check data flow, provenance, geometry and the advisory decision boundary. It supplies no additional holdout accuracy estimate.

After converting the release as instructed in [Final verification](../FINAL_VERIFICATION.md#vehide-handoff), run the following with the same authorized VehiDE v1 JPEGs. Keep images outside Git. The filenames select a bounded integration sample, and the JSON records their SHA-256 digests for verification.

```powershell
$vehideImages = 'C:/authorized-vehide-images'
$sampleNames = @('16012020_090013image436281.jpg', '09012020_140416image596332.jpg',
                 '02012020_084040image706039.jpg', '22012020_084750image645165.jpg',
                 '02012020_093546image233752.jpg', '17102020_102201image352471.jpg')
$samplePaths = $sampleNames | ForEach-Object { Join-Path $vehideImages $_ }
python -m evaluation.vision_smoke @veriModelArgs --compute-eur-hour 0.10 @samplePaths
```

The standalone warm probe reuses the loaded ONNX session. Production uses a fresh bounded process per raster for isolation. Its end-to-end time includes worker startup and the full decision pipeline. Compute cost uses an assumed €0.10 per hour, with zero external API charges.

On the local Windows CPU, the first standalone inference including setup took 11.35 s. The median of five subsequent calls in the same session was 1.43 s. The median end-to-end CLI time for six real images was 14.04 s, with a maximum of 16.07 s. Peak sampled process-tree RSS was 857 MiB. The existing worker limits were sufficient. The mean compute estimate was €0.00039 per real-image claim at the stated rate. These measures describe the local ONNX runtime and the selected images. The Kaggle hardware timings are stored independently in the benchmark.

The six real images yielded nine accepted detections covering all seven canonical classes, with 176 below-threshold candidates filtered out. One real image completed with zero detections, and the truncated JPEG returned `input_rejected`. Both CLI passes agreed on decision, citation-validation status, inference status, accepted scores, boxes, contour counts and evidence IDs. With either no configured model or a missing CUDA provider, the probe reported `unavailable` and still produced a valid review result. The browser workflow displayed model output and provenance, downloaded the original source, recorded a reviewer request and downloaded an audit retaining the original proposal.

In two separate decision controls, the same three-detection JPEG was attached to a synthetic covered collision with matching repair evidence and a synthetic mechanical exclusion. Enabling the detector preserved both outcomes, financial amounts, fraud assessments and decision reasons. Both reports had valid citations.

The corrective sprint reconverted the real export on the pinned offline Windows CPU installation and obtained the same runtime manifest digest. The first browser attempt ran during concurrent tests and hit the vision worker deadline at 60.86 s. It returned human review. The serial retry completed in 31.65 s and reproduced all three detections, contour overlays, evidence, source download and preserved review history. The device remains CPU and the worker deadline is unchanged.
