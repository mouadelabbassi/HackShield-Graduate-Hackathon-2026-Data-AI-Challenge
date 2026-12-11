import argparse
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .contracts import ContractOptions
from .fraud import load_fraud_config
from .intake import dossier_root_for_manifest
from .pipeline import MAX_SPECIALIST_WORKERS
from .semantic import E5Retriever
from .specialists.ocr import local_ocr
from .specialists.audio import local_whisper
from .workflow import process_manifest
from .yolo import configure_detector


def encode_json(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Cannot encode {type(value).__name__} in JSON.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate auto claims and extract specialist evidence.")
    parser.add_argument("manifest", type=Path, help="Single-claim or batch JSON manifest.")
    parser.add_argument("--root", type=Path, help="Dossier root. Defaults to the manifest directory.")
    parser.add_argument("--policies", type=Path, help="Operator-supplied policy registry outside the upload root.")
    parser.add_argument("--official-fixtures", action="store_true", help="Use the repository's trusted demo inputs.")
    parser.add_argument("--plan-only", action="store_true", help="Stop after Phase 1 intake and planning.")
    parser.add_argument("--evidence-only", action="store_true", help="Stop after Phase 2 specialist extraction.")
    parser.add_argument("--analysis-only", action="store_true", help="Stop after Phase 3 validated analysis.")
    parser.add_argument("--ocr", action="store_true", help="Enable local OCR when Tesseract and PDFium are available.")
    parser.add_argument("--ocr-language", default="eng", help="Installed Tesseract language, for example fra+eng.")
    parser.add_argument("--contract-catalog", type=Path, help="Trusted catalog outside the upload root.")
    parser.add_argument("--fraud-config", type=Path, help="Trusted fraud settings outside the upload root.")
    parser.add_argument("--retrieval-engine", choices=("auto", "lexical", "semantic", "hybrid"), default="auto")
    parser.add_argument("--embedding-model", type=Path, help="Directory with the pinned optional embedding artifacts.")
    parser.add_argument("--model-manifest", type=Path, help="Operator-owned YOLO segmentation bundle manifest.")
    parser.add_argument("--model-sha256", help="Trusted SHA-256 of the model manifest.")
    parser.add_argument("--device", default="cpu", help="CPU or one GPU index for the damage model.")
    parser.add_argument("--specialist-workers", type=int, choices=range(1, MAX_SPECIALIST_WORKERS + 1), default=2)
    parser.add_argument("--profile", action="store_true", help="Emit stage timing separately from deterministic results.")
    parser.add_argument("--audio-model", type=Path, help="Optional local faster-whisper directory outside the dossier.")
    parser.add_argument("--domain-model", type=Path, help="Optional local ONNX NLI directory outside the dossier.")
    parser.add_argument("--advisor-gguf", type=Path, help="Optional local GGUF advisory model outside the dossier.")
    args = parser.parse_args(argv)

    root = dossier_root_for_manifest(args.manifest, args.root, args.official_fixtures)
    fraud_config, semantic = None, None
    if not args.plan_only and not args.evidence_only:
        if args.fraud_config is not None:
            try:
                if args.fraud_config.resolve().is_relative_to(root.resolve()):
                    raise ValueError("Fraud settings must be outside the upload root.")
                fraud_config = load_fraud_config(args.fraud_config)
            except (OSError, ValueError) as error:
                parser.error(f"Invalid fraud configuration: {error}")
        if args.retrieval_engine != "lexical" and args.embedding_model is not None:
            try:
                semantic = E5Retriever(args.embedding_model)
            except Exception:
                pass
    if args.model_manifest is not None and args.model_manifest.resolve().is_relative_to(root.resolve()):
        parser.error("Keep trusted model bundles outside the dossier root.")
    detector, model = configure_detector(args.model_manifest, args.model_sha256, args.device)
    if any(path is not None and path.resolve().is_relative_to(root.resolve())
           for path in (args.audio_model, args.domain_model, args.advisor_gguf)):
        parser.error("Keep optional models outside the dossier root.")
    try:
        audio = local_whisper(args.audio_model)
    except (OSError, ValueError):
        audio = None
    profile = {} if args.profile else None
    results = process_manifest(
        args.manifest, root=args.root, policies=args.policies, official_fixtures=args.official_fixtures,
        plan_only=args.plan_only, evidence_only=args.evidence_only, analysis_only=args.analysis_only,
        contract_catalog=args.contract_catalog, fraud_config=fraud_config, options=ContractOptions(args.retrieval_engine),
        semantic=semantic, ocr=local_ocr(args.ocr_language) if args.ocr and not args.plan_only else None, detector=detector,
        specialist_workers=args.specialist_workers, profile=profile, audio=audio, domain_model=args.domain_model,
        advisor=args.advisor_gguf,
    )
    output = {"claims": results}
    if profile is not None:
        output["telemetry"] = profile
    if args.model_manifest is not None or args.model_sha256 is not None:
        output["damage_model"] = model
    print(json.dumps(output, indent=2, default=encode_json))
    return int(any(row["state"] == "invalid_input" for row in results))
