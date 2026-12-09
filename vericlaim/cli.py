import argparse
import json
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .pipeline import prepare_claims


def encode_json(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Cannot encode {type(value).__name__} in JSON.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate auto claims and prepare specialist steps.")
    parser.add_argument("manifest", type=Path, help="Single-claim or batch JSON manifest.")
    parser.add_argument("--root", type=Path, help="Dossier root. Defaults to the manifest directory.")
    parser.add_argument("--policies", type=Path, help="Operator-supplied policy registry outside the upload root.")
    parser.add_argument("--official-fixtures", action="store_true", help="Use the repository's trusted demo inputs.")
    args = parser.parse_args(argv)

    plans = prepare_claims(
        args.manifest, dossier_root=args.root, policy_registry=args.policies,
        official_fixtures=args.official_fixtures,
    )
    print(json.dumps({"claims": [asdict(plan) for plan in plans]}, indent=2, default=encode_json))
    return 1 if any(plan.state == "invalid_input" for plan in plans) else 0
