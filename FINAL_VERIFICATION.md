# VeriClaim final verification

## Run locally

Run these commands from the repository root. Python 3.12 is the clean-environment target. The core project declares Python 3.11 or newer.

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[test,ocr]"
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m vericlaim data/sample-claim/claim.json --official-fixtures
.venv/Scripts/python.exe -m vericlaim data/synthetic-dataset/claims.json --official-fixtures
.venv/Scripts/python.exe -m vericlaim.demo --state .vericlaim-demo/final --evaluation results/evaluation.json --compute-eur-hour 0.10
```

For an offline machine, prepare a wheelhouse on a connected machine with the same supported Python and OS. The BM25 fallback, assessment, arbiter and portal work without API credentials. The optional OCR path needs PDFium and a local Tesseract installation with the requested language packs.

```powershell
python -m pip wheel ".[test,ocr]" -w C:/local-wheelhouse
python -m pip install --no-index --find-links C:/local-wheelhouse "vericlaim[test,ocr]"
```

For supplemental contract search, install `.[semantic]` and supply the pinned quantized multilingual E5 artifacts from the repository's documented model revision. Place `tokenizer.json` and `model_quantized.onnx` in an operator-owned directory. The adapter checks the artifact hashes. Use `--retrieval-engine lexical` to force BM25 or `--embedding-model C:/models/e5` to enable the optional backend. Mandatory clauses are resolved deterministically under either setting. [Pinned E5 setup](README.md#contrats-et-recherche).

## VehiDE handoff

The local training and fine-tuning notebook export code writes `model_manifest.json`, `best.pt`, `class_mapping.json`, `preprocessing.json`, `inference_config.json` and `metrics.json`. Keep the files from one release together. Confirm dataset and model distribution rights before sharing anything. Obtain the manifest hash from the trusted release channel and keep the bundle outside Git and the upload root.

```powershell
python -m pip install -e ".[vision]"
$veriExportSha = Read-Host "Trusted export manifest SHA-256"
$veriBundle = python -m vericlaim.model_bundle C:/models/vehide-kaggle-export C:/models/vehide-runtime --export-sha256 $veriExportSha | ConvertFrom-Json
python -m vericlaim C:/test-dossier/claim.json --evidence-only --model-manifest $veriBundle.manifest --model-sha256 $veriBundle.sha256 --device cpu
python -m vericlaim.demo --state .vericlaim-demo/final --evaluation results/evaluation.json --model-manifest $veriBundle.manifest --model-sha256 $veriBundle.sha256 --device cpu
```

- The converter verifies the manifest and all artifacts used in the runtime bundle. It requires the fixed seven-class VehiDE ordering and retains the evaluated image size, NMS IoU, score floor, per-class thresholds and maximum detections. It accepts the plain, square FP32 profile. If Kaggle selects flip or tile inference, this converter stops. Deployment needs implementation and parity validation for that exact profile.
- Confirm `completed` on an authorized positive PNG or JPEG and check the model ID, revision, source locator, score and overlay against the Kaggle backend on the same image. Repeat with a second valid raster. If it yields zero detections, record it as a successful empty run and keep the absence of visible damage unresolved. Repeat on GPU with `--device 0` if the target supports CUDA. Compare scores, classes, pixel boxes, mask alignment, latency and peak memory. Keep evaluation metrics from the frozen release separate from the runtime smoke results.
- The dashboard verifies the bundle at startup. Previous runs retain their original decision and evidence, and the source preview suppresses overlays from another bundle. Submit the raster again after switching releases to show current detections.
- CPU and GPU worker limits still apply. Linux uses process resource limits. Windows uses Job Object wall, CPU and host memory controls with bounded worker output. These controls do not provide a GPU VRAM quota or a public upload sandbox. Workers fail closed on unsupported platforms or when limits cannot be attached.

## Six-minute demonstration

| Time | Action |
| --- | --- |
| 0:00–0:45 | Open the dashboard on the loopback address. Show a claim form, a repair estimate and an image source. Identify the official SVG as a synthetic illustration. |
| 0:45–1:55 | Open CLM-SYN-001. Follow a citation to the policy and the estimate. Show the €1,850 estimate, €300 deductible and €1,550 net estimate. |
| 1:55–3:05 | Show CLM-SYN-002 in the review queue. Open its sources and record a request for information. Download the audit report and show the original automated proposal beside the review entry. |
| 3:05–4:05 | Show CLM-SYN-003. Open the evidence behind the 0.40 chronology and 0.35 amount signals. Explain why the score routes to fraud review. |
| 4:05–4:55 | Show CLM-SYN-004 and the mechanical exclusion. Upload a test claim that denies collision damage and show the review route and absence of a payment estimate. |
| 4:55–6:30 | Show the measured results and explain the synthetic denominator and parallel latency trade-off. Show a verified raster run if the checkpoint passed the smoke test. Otherwise show the unavailable-model state and intact form/document workflow. |

## Submission checklist

| Requirement | Verification or status |
| --- | --- |
| Readable repository, install and launch commands | README and local protocol above. |
| Intake and complete dossier, including degraded run | Both official manifest shapes, authorization, hash verification, malformed inputs and missing documents tested. |
| One or two modalities, validated EvidenceStore | Form, TXT/PDF and image source processing with provenance. The official schema and fixtures are unchanged. OCR is local and optional. |
| Advanced multimodal, deterministic parallel orchestration | Bounded independent specialist execution with deterministic merging. Real VehiDE inference remains unverified. |
| Contract retrieval and applicable clauses | Trusted edition, approved clause topics, mandatory checks and citation validation. E5, BM25 and retrieval measurements documented. |
| Explainable fraud risk and routing | Scores, weighted contributions and evidence pointers. Unknown stays distinct from low and fraud indicators trigger review. |
| Blind arbiter and citation validation | Snapshot-only worker, previously tested with raw sources unavailable. Structural and source-based checks plus a separate manual citation sample. |
| Decision output and demonstrable review | All three outcomes, exact cents where supported, categorical decision confidence, proof links, review history and downloaded audit report. |
| Measurable evaluation | Official development, synthetic regression, two separate evaluation sets, batch repeats, extraction and operational metrics in `results/`. |
| Limits, cost, latency and safety | Measured on local synthetic cases, explicit cost assumptions, disclosed OCR/model/sandbox limitations. |
| 5–8 minute presentation | Six-minute plan above. Rehearse on the presentation machine. |
| No secrets, private data or unapproved datasets | Keep only starter and generated synthetic cases. Check the final index before an authorized submission. |
| Organizer-required PDF | Pending. Confirm the registered team name (workspace name is **Winners**), member names and contact emails for the PDF, actual training and holdout results, inference hardware/runtime and cost assumptions. Include architecture, evaluation, limitations and the fork link. |
| Fork and BRANCH_Winners | Working branch is `BRANCH_Winners`. Submission through the team fork and any push remain pending approval. |

Optional organizer items include the decision letter, audio and extension beyond motor insurance. The downloadable JSON is the prototype decision and audit artifact.
