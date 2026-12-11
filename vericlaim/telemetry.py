import re
from math import isfinite
from uuid import uuid4


def execution_trace(profile, row, hourly_rate=None):
    execution = row.get("execution") or {}
    decision = row.get("decision") or {}
    claim = (profile.get("claims") or [{}])[0]
    elapsed = profile["wall_seconds"]
    analysis = row.get("analysis") or {}
    validated = analysis.get("validated_evidence_store") or {}
    references = {ref for reason in decision.get("reasons", ()) for ref in reason["evidence_ids"]}
    available = {item["evidence_id"] for item in validated.get("evidences", ())}
    return {
        "run_id": uuid4().hex,
        "wall_seconds": elapsed,
        "intake_seconds": profile.get("intake_seconds"),
        "domain_seconds": profile.get("domain_seconds"),
        "analysis_seconds": profile.get("analysis_seconds"),
        "decision_seconds": claim.get("decision_seconds"),
        "stages": [
            {"stage": stage["specialist"], "status": stage["status"], "accepted_evidence": stage["evidence_count"],
             "seconds": (claim.get("specialist_seconds") or {}).get(stage["specialist"]),
             "errors": [issue["code"] for issue in stage["issues"]],
             "model_revisions": sorted({item["outcome"]["revision"] for item in stage["inferences"] if item["outcome"]["revision"]})}
            for stage in execution.get("stages", ())
        ],
        "rejected_evidence_count": None,
        "citation_validation": decision.get("citation_validation"),
        "valid_reference_count": len(references & available),
        "missing_reference_count": len(references - available),
        "review_reasons": decision.get("review_reasons", []),
        "fallback": decision.get("citation_validation") != "valid",
        "advisor_status": (row.get("advisor") or {}).get("status"),
        "memory_peak_bytes": None,
        "compute_cost_eur": round(elapsed * hourly_rate / 3600, 8) if hourly_rate is not None else None,
    }


def safe_trace_metrics(trace):
    result = {}
    for name in ("wall_seconds", "intake_seconds", "domain_seconds", "analysis_seconds", "decision_seconds",
                 "valid_reference_count", "missing_reference_count", "compute_cost_eur"):
        value = trace.get(name)
        if type(value) in (int, float) and 0 <= value <= 1e12 and isfinite(value):
            result[name] = value
    for stage in trace.get("stages", ()):
        name = stage["stage"]
        if name in {"form", "document", "image", "audio"}:
            count = stage.get("accepted_evidence")
            errors = stage.get("errors")
            if type(count) is int and 0 <= count <= 2048:
                result[name + "_evidence_count"] = count
            if isinstance(errors, list):
                result[name + "_error_count"] = len(errors)
    run_id = trace.get("run_id")
    if isinstance(run_id, str) and re.fullmatch(r"[0-9a-f]{32}", run_id):
        result["run_id"] = run_id
    return result


def export_trace(trace):
    import os
    from urllib.parse import urlsplit

    from langfuse import Langfuse

    url = os.environ.get("LANGFUSE_BASE_URL", "")
    endpoint = urlsplit(url)
    if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username or endpoint.password
            or endpoint.query or endpoint.fragment or not os.environ.get("LANGFUSE_PUBLIC_KEY")
            or not os.environ.get("LANGFUSE_SECRET_KEY")):
        raise ValueError("Configure an explicit HTTPS Langfuse endpoint and its two keys.")
    client = Langfuse(base_url=url, public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
                      secret_key=os.environ["LANGFUSE_SECRET_KEY"])
    with client.start_as_current_observation(name="vericlaim-run-metrics", metadata=safe_trace_metrics(trace)):
        pass
    client.flush()


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    from .arbiter import read_json

    parser = argparse.ArgumentParser(description="Export numeric telemetry from an authorized local audit.")
    parser.add_argument("audit", type=Path)
    parser.add_argument("--send", action="store_true", required=True)
    args = parser.parse_args()
    limit = 16 * 1024 * 1024
    with args.audit.open("rb") as file:
        trace = read_json(file.read(limit + 1), limit)["telemetry"]
    export_trace(trace)
