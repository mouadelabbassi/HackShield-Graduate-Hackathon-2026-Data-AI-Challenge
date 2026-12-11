# VeriClaim final verification

## Run locally

Run these commands from the repository root. Python 3.12 is the clean-environment target. The core project declares Python 3.11 or newer.

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[test,ocr]"
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m vericlaim data/sample-claim/claim.json --official-fixtures
.venv/Scripts/python.exe -m vericlaim data/synthetic-dataset/claims.json --official-fixtures
$veriState = Join-Path ([System.IO.Path]::GetTempPath()) ("vericlaim-jury-" + [guid]::NewGuid().ToString("N"))
.venv/Scripts/python.exe -B -m vericlaim.demo --core --port 0 --state $veriState --compute-eur-hour 0.10
```

Open the loopback address printed in the terminal. The command assigns a fresh state path and an available port on every launch. The local delivery ZIP contains source, official fixtures, and evaluation artifacts. Unpack it into a new folder and run from that folder. Existing state retains its original automated reports and reviewer history. On POSIX, use `python -B -m vericlaim.demo --core --port 0 --state "$(mktemp -d)" --compute-eur-hour 0.10` from the unpacked checkout.

The core launch shows **Unavailable** for the model and explains that automated photo analysis is off. Reviewers can still upload, open and zoom originals. The fictional local policy in a fresh state uses EUR and a €150 deductible. An existing verified local edition with a €300 deductible retains its original terms. Both official input formats and their evaluation labels remain in EUR. MAD needs a verified policy currency, currency-aware document fields and provenance, an arbiter/report migration and mixed-currency validation. This release processes claims in EUR.

To reopen a claim after restarting, pass the same `$veriState` value and open its dossier from Overview. The available port can change between launches.

The final Windows Python 3.12.16 suite passed 338 tests in 151.51 seconds with vision and the optional extension runtimes present. Both fresh core and CPU vision environments installed from the offline wheelhouse and passed `pip check`. The CPU environment imported ONNX 1.23.2, ONNX Runtime 1.32.0 and protobuf 7.37.0. An earlier compatibility run using ONNX 1.17.0 with protobuf 4.25.9 reproduced the runtime manifest and passed 34 adapter tests. The regular-file intake regression passed on WSL Ubuntu with Python 3.14.4 during the earlier release check.

For offline use, transfer both the repository checkout and a wheelhouse for the same Python version, OS, and architecture. The checkout supplies the official fixtures and contract catalog. Run the demo from that checkout. The BM25 fallback, assessment, arbiter and portal work without API credentials. OCR also needs local Tesseract with the requested language packs.

```powershell
# Connected machine, from the checkout
python -m pip wheel ".[test,ocr]" -w ../vericlaim-wheelhouse
# Include the optional Windows CPU vision packages if needed
python -m pip wheel ".[test,ocr,vision]" psutil -c training/vision-constraints.txt -w ../vericlaim-wheelhouse

# Offline machine, from the transferred checkout
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install --no-index --find-links ../vericlaim-wheelhouse "vericlaim[test,ocr]"
# For the optional vision environment use this command instead
.venv/Scripts/python.exe -m pip install --no-index --find-links ../vericlaim-wheelhouse -c training/vision-constraints.txt "vericlaim[test,ocr,vision]" psutil
.venv/Scripts/python.exe -m pip check
$veriState = Join-Path ([System.IO.Path]::GetTempPath()) ("vericlaim-jury-" + [guid]::NewGuid().ToString("N"))
.venv/Scripts/python.exe -B -m vericlaim.demo --core --port 0 --state $veriState
```

For supplemental contract search, install `.[semantic]` and supply the pinned quantized multilingual E5 artifacts from the repository's documented model revision. Place `tokenizer.json` and `model_quantized.onnx` in an operator-owned directory. The adapter checks the artifact hashes. Use `--retrieval-engine lexical` to force BM25 or `--embedding-model C:/models/e5` to enable the optional backend. Mandatory clauses are resolved deterministically under either setting. [Pinned E5 setup](README.md#contrats-et-recherche).

## VehiDE handoff

The [versioned Kaggle output](https://www.kaggle.com/code/mouadelabbassi/vericlaim-vehide-yolo-fine-tuning/output?scriptVersionId=381009255) identifies `scriptVersionId=381009255` and run `20261210-230255-03c269`. Keep the authorized export outside Git and the upload root. The converter checks the original checkpoint, release lock, class mapping, preprocessing, inference profile, ONNX graph and parity record. Jury access and redistribution rights are pending.

```powershell
python -m pip install -e ".[test,vision]" psutil -c training/vision-constraints.txt
$veriExport = Read-Host "Local path to the authorized Kaggle bundle directory"
$veriModels = Join-Path $env:LOCALAPPDATA 'VeriClaim'
New-Item -ItemType Directory -Force $veriModels | Out-Null
$veriBundle = python -m vericlaim.model_bundle $veriExport "$veriModels/vehide-runtime" --onnx --export-sha256 20b3085f5fc61d744379e95538c1bafba94b6baf07420e8b01d8147881ac2b1e --checkpoint-sha256 7727756f1a6df803e366a94d59ef74e1a1b4a1d7b91a2d4c956f7c05f7aa9541 | ConvertFrom-Json
if ($veriBundle.sha256 -ne 'f6fb8de8c61b16e6ed3f49919e22fae611e6cf90e30aa641969a793273152c4a') { throw 'Unexpected runtime manifest digest' }
$veriModelArgs = @('--model-manifest', $veriBundle.manifest, '--model-sha256', $veriBundle.sha256, '--device', 'cpu')
python -m vericlaim data/sample-claim/claim.json --official-fixtures @veriModelArgs
python -m vericlaim data/synthetic-dataset/claims.json --official-fixtures @veriModelArgs
$veriState = Join-Path ([System.IO.Path]::GetTempPath()) ("vericlaim-jury-" + [guid]::NewGuid().ToString("N"))
python -B -m vericlaim.demo --port 0 --state $veriState --compute-eur-hour 0.10 @veriModelArgs
```

- The verified `best.onnx` digest is `7ffd291a532ba6dbb955b4d342a16b437ddd279cea0de2e3718d5809d9a7f770`. The converter retains the evaluated 768 px square FP32 profile, NMS IoU 0.70, candidate floor 0.01, seven 0.20 class thresholds, masks and 100-instance limit. The Windows CPU configuration pins ONNX, ONNX Runtime, protobuf and the matching vision stack. GPU execution remains unverified locally.
- Submit an authorized JPEG through the UI. Select its thumbnail in Overview and use **Show model suggestions** to inspect the boxes, contours and scores. The original stays available without suggestions. An empty run explains that the model did not flag damage and that damage may still be present. Use the [CLI vision smoke](results/README.md#real-vehicle-image-model) to repeat the positive, empty and corrupt cases. A CUDA run additionally requires compatible CUDA builds of PyTorch and ONNX Runtime, with only one ONNX Runtime distribution in the environment. CUDA performance and parity still need measurement on the target GPU.
- The dashboard verifies the bundle at startup. Previous runs retain their original decision and evidence, and the source preview suppresses overlays from another bundle. Submit the raster again after switching releases to show current detections.

If the authorized runtime bundle has already been prepared, launch it directly from the extracted source:

```powershell
$manifest = Read-Host "Absolute path to the authorized ONNX runtime manifest.json"
$veriState = Join-Path ([System.IO.Path]::GetTempPath()) ("vericlaim-jury-vision-" + [guid]::NewGuid().ToString("N"))
.venv/Scripts/python.exe -B -m vericlaim.demo --port 0 --state $veriState --model-manifest $manifest --model-sha256 f6fb8de8c61b16e6ed3f49919e22fae611e6cf90e30aa641969a793273152c4a --device cpu
```

**Enabled** confirms bundle verification. **Bundle verification failed** gives the configuration error. Invalid outputs, execution failures, timeouts and completed analyses with no detections appear on the individual photo. A completed analysis with no detections leaves the presence of damage unresolved.
- CPU and GPU worker limits still apply. Linux uses process resource limits. Windows uses Job Object wall, CPU and host memory controls with bounded worker output. These controls do not provide a GPU VRAM quota or a public upload sandbox. Workers fail closed on unsupported platforms or when limits cannot be attached.

The Chrome verification submitted two authorized JPEGs through the real form with the verified CPU bundle. The completed dossier took 91.921 seconds. The first photo showed three suggestions with bounded contours and scores of 68.2%, 30.4% and 25.7%. The second displayed the empty-result notice. The overlay toggle painted the actual boxes and contours. A prior execution reached a worker deadline and still opened the original. A separate historical-snapshot check suppressed overlays for a mismatched model digest. These checks measure integration behavior. The vision holdout metrics remain in [the vision benchmark](results/vehide-benchmark.json).

## Six-minute demonstration

| Time | Action |
| --- | --- |
| 0:00–0:45 | Open the dashboard on the loopback address. Show a claim form, a repair estimate and an image source. Identify the official SVG as a synthetic illustration. |
| 0:45–1:55 | Open CLM-SYN-001. Read the recommendation and next step. Open the claimant’s statement, synthetic door illustration and cited line of the €1,850 quote for the door and fender. Show the absent payment estimate, the requested itemization, and the difference from the published expectation. |
| 1:55–3:05 | Show CLM-SYN-002 in the review queue. Open its sources and record a request for information. Print the summary and download the audit report. The overview and the report show the original automated proposal and the separate reviewer outcome. |
| 3:05–4:05 | Show CLM-SYN-003. Open the evidence behind the 0.40 chronology and 0.35 amount signals. Explain why the score routes to fraud review. |
| 4:05–4:55 | Show CLM-SYN-004 and its explicit denial of collision. Compare with an authorized synthetic collision whose narrative and estimate specify the same part. |
| 4:55–6:30 | Show the independent decision and vision results. Open a completed authorized-raster dossier and inspect its detections and review history. Explain the failed development gate and the residual near-duplicate flags. |

## Requirement traceability and submission checklist

| Official criterion | Implementation and verification | Status or limitation |
| --- | --- | --- |
| Functionality and completeness (25) | `intake.py`, `attachments.py`, `workflow.py` and `demo.py`. `test_intake.py` and `test_demo.py` cover both official input formats, degraded inputs, the review queue and the audit download. | CLM-SYN-001 intentionally abstains. Supported synthetic dossiers still demonstrate automatic approvals. |
| Multimodal integration (20) | `specialists/`, `pipeline.py`, `worker.py` and `yolo.py`. `test_specialists.py`, `test_execution.py` and `test_yolo.py` cover form, TXT/PDF and image evidence, deterministic merge and the CPU ONNX path. | OCR is optional. Vision is advisory and GPU execution remains unverified locally. |
| Fraud and decision (15) | `contracts.py`, `fraud.py`, `consistency.py`, `claim_semantics.py` and `arbiter.py`. `test_phase3.py`, `test_phase4.py`, `test_semantic_reliability.py` and `test_payment_reconciliation.py` cover trusted editions, exclusions, quote reconciliation, incident linkage and cited risk signals. | Unknown risk is distinct from low risk. Conflicting or missing payment evidence requires review. Fresh portal states and the payment probes use a €150 deductible. |
| Evaluation (15) | `evaluation/evaluate_decisions.py`, `evaluation/final_checks.py`, `evaluation/vision_smoke.py`, `results/` and the dashboard. | Published synthetic, audit, and frozen challenge groups are separate. Real-image accuracy and runtime have separate denominators. |
| Traceability and explainability (10) | `contracts/evidence-store.schema.json`, `specialist_evidence.py`, `analysis.py`, `decisions.py` and `demo_store.py`. Verification in `test_evidence.py`, `test_phase4.py` and `test_demo.py`. | Unchanged schema, isolated snapshot, provenance, structured citation checks and preserved reviewer history. [Source-level review](results/citation-audit.md). |
| Code and documentation (10) | README, this guide, `pyproject.toml`, `training/vision-constraints.txt`. | Offline demo requires the checkout plus wheelhouse. Keep weights, downloaded data, secrets and caches out of Git. |
| Presentation (5) | Six-and-a-half-minute walkthrough above and the actual dashboard. | Rehearse the CPU demonstration on the jury machine with a fresh state directory. |
| Organizer-required PDF | `evaluation/technical_report.py` renders the technical report from the measured artifacts. | Technical PDF prepared as a separate deliverable. Send registration details through the approved submission channel. |
| Team fork and branch | Local branch `BRANCH_Winners`. | Publication awaits approval. Authorized model delivery and jury access remain pending. |

## Organizer outputs and optional extensions

| Requirement | Implementation and checks | Result and limit |
| --- | --- | --- |
| Operable base and intermediate tiers | `intake.py`, `pipeline.py`, `evidence.py`, `contracts.py`, `fraud.py`, `workflow.py`; `test_intake.py`, `test_evidence.py`, `test_phase3.py`, `test_phase4.py`. | Both official CLI inputs and the portal use the same operation. Deterministic mandatory-clause binding is independent of supplemental retrieval. The official automatic approval differs for CLM-SYN-001 because the full quote cannot be attributed to the incident. |
| Advanced tier, isolation and perturbations | `analysis.py`, `worker.py`, `arbiter.py`, `decisions.py`, `demo.py`, `demo_store.py`; `test_execution.py`, `test_phase4.py`, `test_demo.py`, `test_payment_reconciliation.py`. | Reports include the claim ID, route, categorical confidence, reasons, risk contributions, clauses and supported integer-cent amounts. Degraded claims retain a review decision and original sources where usable. The adjudication history is independent of the automated result. |
| Projects de lettres | `letters.py`, `demo.py`, `api.py`; `test_extensions.py`. | English/French templates for recommendation, exclusion, review and requests. Verified against evidence and money fields. Human validation is required. |
| Audio and vision | `specialists/audio.py`, `specialists/image.py`, `yolo.py`, `consistency.py`; `test_extensions.py`, `test_yolo.py`; `results/whisper-synthetic.json`, `results/vehide-benchmark.json`. | Real Whisper on six French/English synthetic utterances. WER 6.52%, CER 2.27%, incident assertion accuracy 4/6. Vision results are the unchanged VehiDE benchmark. These models provide supporting observations. |
| Local tracing and optional HTTP API | `telemetry.py`, `api.py`, `web/app.js`; `test_extensions.py`. | Trace and report reuse the existing pipeline. Langfuse export is opt-in and allowlisted. Live cloud delivery was not exercised. The demo is local and processes authorized test data. |
| Experimental routing and adviser | `domain.py`, `advisor.py`, `evaluation/extension_models.py`, `results/zero-shot.json`, `results/advisor.json`. | NLI inferred 16 times with 100% abstention, 18.75% accuracy versus 75% lexical. GGUF was correct on the outcome in 1/4 cases and agreed with the cited deterministic decision in 0/4. The controlled result was correct in 4/4. Both adapters are disabled by default. |
| Evaluation and cost | `evaluation/evaluate_decisions.py`, `evaluation/extended_benchmark.py`, `evaluation/extension_dashboard.py`, `results/`. | Decision re-run reproduced 136/139 labels, including 3/4 official. Frozen extensions set: 193/200, macro F1 0.9645, 73/73 correct automatic decisions, review recall 120/120. The sample is synthetic and developer-authored. Independent semantic adjudication of the full set and confirmed fraud labels are unavailable. |

The 200-dossier run recorded median extraction plus decision time of 0.256 s and p95 of 0.625 s. Total measured pipeline time was 81.40 s, with a sampled combined RSS peak of 104.1 MiB. At an assumed €0.10/hour, the average estimated pipeline cost was €0.0000113 per dossier. Model loading times and training costs are outside that run. See [extension commands and model revisions](EXTENSIONS.md).

The extracted-source Chrome check exercised the €675 payment control, currency mismatch, unreadable images, original images without a model, and audit persistence after restart. A separate upload used real Whisper, traced the conflict to its recording, routed to review without a payment and downloaded both PDF drafts. The official CLI decisions matched with and without vision configured. The optional model assets and local state stay external. Jury access to the authorized runtime ONNX bundle still needs to be arranged for the live vision demonstration.
