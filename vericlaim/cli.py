import argparse
import json
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .analysis import analyze_batch
from .contracts import ContractError, ContractOptions, load_catalog
from .decisions import report_decision
from .fraud import load_fraud_config
from .intake import dossier_root_for_manifest
from .pipeline import execute_plan, prepare_claims
from .semantic import E5Retriever
from .specialists.ocr import local_ocr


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
    args = parser.parse_args(argv)

    plans = prepare_claims(
        args.manifest, dossier_root=args.root, policy_registry=args.policies,
        official_fixtures=args.official_fixtures,
    )
    results = [asdict(plan) for plan in plans]
    if not args.plan_only:
        root = dossier_root_for_manifest(args.manifest, args.root, args.official_fixtures)
        ocr = local_ocr(args.ocr_language) if args.ocr else None
        executions = tuple(execute_plan(plan, root, ocr=ocr) for plan in plans)
        for result, execution in zip(results, executions):
            result["execution"] = asdict(execution)
        if not args.evidence_only:
            catalog = None
            catalog_invalid = False
            if args.contract_catalog is not None:
                try:
                    catalog = load_catalog(args.contract_catalog, root)
                except ContractError:
                    catalog_invalid = True
            fraud_config = None
            if args.fraud_config is not None:
                try:
                    if args.fraud_config.resolve().is_relative_to(root.resolve()):
                        raise ValueError("Fraud settings must be outside the upload root.")
                    fraud_config = load_fraud_config(args.fraud_config)
                except (OSError, ValueError) as error:
                    parser.error(f"Invalid fraud configuration: {error}")
            semantic = None
            if args.retrieval_engine != "lexical" and args.embedding_model is not None:
                try:
                    semantic = E5Retriever(args.embedding_model)
                except Exception:
                    semantic = None
            analyses = analyze_batch(
                plans, executions, catalog=catalog, options=ContractOptions(args.retrieval_engine),
                fraud_config=fraud_config, semantic=semantic, catalog_invalid=catalog_invalid,
            )
            for result, analysis in zip(results, analyses):
                materialized = asdict(analysis)
                materialized.pop("decision_snapshot")
                materialized.pop("decision_authority")
                result["analysis"] = materialized
                if not args.analysis_only:
                    result["decision"] = report_decision(analysis.decision_snapshot, analysis.validated_evidence_store,
                                                         authority=analysis.decision_authority)
    print(json.dumps({"claims": results}, indent=2, default=encode_json))
    return 1 if any(plan.state == "invalid_input" for plan in plans) else 0
