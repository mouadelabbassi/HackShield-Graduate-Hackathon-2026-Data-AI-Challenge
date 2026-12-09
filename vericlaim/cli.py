import argparse
import json
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .intake import dossier_root_for_manifest
from .pipeline import execute_plan, prepare_claims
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
    parser.add_argument("--ocr", action="store_true", help="Enable local OCR when Tesseract and PDFium are available.")
    parser.add_argument("--ocr-language", default="eng", help="Installed Tesseract language, for example fra+eng.")
    args = parser.parse_args(argv)

    plans = prepare_claims(
        args.manifest, dossier_root=args.root, policy_registry=args.policies,
        official_fixtures=args.official_fixtures,
    )
    results = [asdict(plan) for plan in plans]
    if not args.plan_only:
        root = dossier_root_for_manifest(args.manifest, args.root, args.official_fixtures)
        ocr = local_ocr(args.ocr_language) if args.ocr else None
        for result, plan in zip(results, plans):
            result["execution"] = asdict(execute_plan(plan, root, ocr=ocr))
    print(json.dumps({"claims": results}, indent=2, default=encode_json))
    return 1 if any(plan.state == "invalid_input" for plan in plans) else 0
