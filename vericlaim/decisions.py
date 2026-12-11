import hashlib
import os
import subprocess
import sys
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryFile
from threading import Thread
from time import monotonic

from .analysis import decision_authority, prepare_decision_snapshot, safe_decision_attributes
from .arbiter import (
    MAX_PROPOSAL_BYTES, OUTCOMES, DecisionError, decide, evidence_index, freeze, load_context, read_json,
)
from .contracts import COVERAGE_CODES, clause_evidence_id, decision_policy_edition_id
from .fraud import FraudConfig


REASONS = {
    "collision_covered": "The supported collision occurred during the policy period and the repair evidence is consistent.",
    "estimate_less_deductible": "Subtracting the registered deductible from the supported repair subtotal gives the estimated net amount.",
    "event_support_unverified": "The available narrative does not establish the event required for an automatic decision.",
    "collision_policy_in_force": "The policy lists collision coverage and was active on the reported date.",
    "mechanical_exclusion": "The declared mechanical failure without an insured collision falls within the cited exclusion.",
    "outside_policy_period": "The reported collision date is outside the registered policy period.",
    "collision_coverage_absent": "The registered coverage list does not include collision damage.",
    "contract_applicability_unresolved": "The contract edition, mandatory terms or conditions could not be resolved.",
    "unsupported_policy_rule": "A mandatory clause lacks a supported decision rule for this edition.",
    "exclusion_conditions_unverified": "The facts required to apply the exclusion are incomplete.",
    "elevated_fraud_indicators": "The verified fraud indicators meet the review threshold.",
    "contradictory_evidence": "Verified evidence contains a material contradiction.",
    "incomplete_evidence": "A material evidence requirement or comparison remains unresolved.",
    "fraud_assessment_incomplete": "The available evidence is insufficient to complete the fraud assessment.",
    "repair_amount_unverified": "A single supported repair total could not be reconciled with the declaration.",
    "invalid_decision_context": "The validated handoff was missing or could not be interpreted safely.",
    "arbiter_unavailable": "The isolated decision worker timed out or could not be started.",
    "arbiter_output_limit": "The isolated decision worker exceeded its response size limit.",
    "report_construction_failed": "A verified decision report could not be constructed.",
    "invalid_decision_proposal": "The worker proposal was malformed or disagreed with the verified decision facts.",
    "citation_invalid": "A proposed citation was missing, out of scope or did not support the conclusion.",
    "outside_domain": "The written statement appears to concern another insurance domain. A reviewer must confirm the scope.",
}
SUPPORTING_REASONS = {"collision_covered", "estimate_less_deductible", "collision_policy_in_force"}
ARBITER_TIMEOUT = 5


def read_worker_output(stream, responses):
    try:
        responses.put(stream.read(MAX_PROPOSAL_BYTES + 1))
    except (OSError, ValueError):
        responses.put(None)


def run_arbiter(snapshot: bytes) -> bytes:
    executable = Path(sys.executable).resolve()
    script = Path(__file__).resolve().with_name("arbiter.py")
    environment = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    deadline = monotonic() + ARBITER_TIMEOUT
    process = None
    reader = None
    try:
        with TemporaryFile() as request:
            request.write(snapshot)
            request.seek(0)
            process = subprocess.Popen(
                [str(executable), "-I", "-S", "-B", str(script)], stdin=request,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=executable.parent, env=environment,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            responses = Queue(1)
            reader = Thread(target=read_worker_output, args=(process.stdout, responses), daemon=True)
            reader.start()
            response = responses.get(timeout=max(0, deadline - monotonic()))
            if response is not None and len(response) > MAX_PROPOSAL_BYTES:
                raise DecisionError("arbiter_output_limit")
            if process.wait(timeout=max(0, deadline - monotonic())) or not response:
                raise DecisionError("invalid_decision_proposal")
            return response
    except (OSError, Empty, subprocess.TimeoutExpired) as error:
        raise DecisionError("arbiter_unavailable") from error
    finally:
        if process is not None:
            try:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if reader is not None:
                reader.join(timeout=0.2)
            if reader is None or not reader.is_alive():
                process.stdout.close()


def validate_proposal(payload: bytes, context, expected: dict) -> dict:
    try:
        proposed = read_json(payload, MAX_PROPOSAL_BYTES)
        if type(proposed) is not dict or proposed.keys() != {"outcome", "reasons", "amounts"}:
            raise ValueError("Invalid proposal fields.")
        if proposed["outcome"] not in OUTCOMES or type(proposed["reasons"]) is not list or not proposed["reasons"]:
            raise ValueError("Invalid decision or empty reasons.")
        money = proposed["amounts"]
        if money is not None and (type(money) is not dict or money.keys() != {
            "currency", "documented_repair_cents", "eligible_repair_cents", "deductible_cents", "estimated_net_after_deductible_cents",
        } or money["currency"] != "EUR" or any(type(value) is not int or value < 0
                                               for key, value in money.items() if key != "currency")):
            raise ValueError("Invalid financial amounts.")
        if any(type(row) is not dict or row.keys() != {"code", "evidence_ids"} or row["code"] not in REASONS
               or type(row["evidence_ids"]) is not list or any(type(ref) is not str for ref in row["evidence_ids"])
               for row in proposed["reasons"]):
            raise ValueError("Invalid reason format.")
    except (ValueError, TypeError, UnicodeError, RecursionError) as error:
        raise DecisionError("invalid_decision_proposal") from error

    by_id = evidence_index(context)
    support_by_code = {row["code"]: row["evidence_ids"] for row in expected["reasons"]}
    for row in proposed["reasons"]:
        cited = row["evidence_ids"]
        supported = support_by_code.get(row["code"])
        if any(ref not in by_id for ref in cited) or (supported is not None and cited != supported):
            raise DecisionError("citation_invalid")
    if proposed != expected:
        raise DecisionError("invalid_decision_proposal")
    return proposed


def audit_sources(context, audit_store: dict) -> dict:
    claim_id = audit_store["claim_id"]
    if "claim:" + hashlib.sha256(claim_id.encode("utf-8")).hexdigest() != context["claim_id"]:
        raise DecisionError("citation_invalid")
    approved = evidence_index(context)
    contract = audit_store["contract"]
    raw_policy = contract["policy"]
    policy = context["contract"]["policy"]
    if (raw_policy is None) != (policy is None):
        raise DecisionError("citation_invalid")
    if policy is not None:
        edition = decision_policy_edition_id(raw_policy, contract.get("contract_sha256"))
        if policy["edition_id"] != edition or policy["evidence_ids"] != contract["policy_evidence_ids"]:
            raise DecisionError("citation_invalid")
    result = {}
    for row in audit_store["evidences"]:
        ref = row["evidence_id"]
        projected = approved.get(ref)
        source = "source:" + hashlib.sha256(row["source_ref"].encode("utf-8")).hexdigest()
        if projected is None or ref in result or row["claim_id"] != claim_id or source != projected["source_ref"] or any(
            row.get(key) != projected.get(key) for key in (
                "producer", "source_type", "extraction_method", "confidence_basis", "confidence", "attachment_sha256",
            )
        ):
            raise DecisionError("citation_invalid")
        if row["source_type"] == "contract" and ref != clause_evidence_id(claim_id, row["source_ref"], row["attributes"]):
            raise DecisionError("citation_invalid")
        attributes = safe_decision_attributes(row, row["attributes"])
        if row["producer"] == "policy_registry":
            field = attributes["policy_field"]
            value = row["attributes"]["policy_value"]
            if field == "coverage":
                labels = [item.strip().casefold() for item in value]
                value = [COVERAGE_CODES[item] for item in labels if item in COVERAGE_CODES]
            attributes["policy_value"] = value
        if freeze(attributes) != projected["attributes"]:
            raise DecisionError("citation_invalid")
        result[ref] = row
    if result.keys() != approved.keys():
        raise DecisionError("citation_invalid")
    return result


def build_report(proposal: dict, context, sources: dict, validation: str) -> dict:
    reasons = [{**row, "explanation": REASONS[row["code"]]} for row in proposal["reasons"]]
    fraud = None
    findings = []
    contract_status = None
    if context is not None:
        contract = context["contract"]
        contract_status = {key: contract[key] for key in ("status", "applicability_status", "missing_topics",
                                                         "policy_condition_issues")}
        contract_status["binding_issues"] = dict(contract["binding_issues"])
        risk = context["fraud"]
        fraud = {key: risk[key] for key in (
            "risk_level", "assessment_status", "decision_risk_score", "confirmed_fraud", "review_threshold",
            "assessed_dimensions", "unassessed_dimensions", "contribution_total",
        )}
        fraud["signal_details"] = [{key: row[key] for key in ("code", "weight", "contribution", "evidence_ids")}
                                   for row in risk["signal_details"]]
        findings = [{**{key: row[key] for key in ("code", "kind", "material", "evidence_ids")},
                     "details": dict(row["details"])}
                    for row in context["consistency"]["findings"] if row["kind"] != "contract_condition"]
    cited = {ref for row in reasons for ref in row["evidence_ids"]}
    report_refs = dict.fromkeys(ref for row in reasons for ref in row["evidence_ids"])
    for row in [*findings, *(fraud["signal_details"] if fraud else [])]:
        report_refs.update(dict.fromkeys(row["evidence_ids"]))
    clauses = []
    if sources:
        for ref in context["contract"]["mandatory_evidence_ids"]:
            row = sources[ref]
            attrs = row["attributes"]
            clauses.append({"evidence_id": ref, "clause_id": attrs["clause_id"], "topic": attrs["topic"],
                            "policy_version": attrs["policy_version"], "source_ref": row["source_ref"],
                            "policy_edition_id": context["contract"]["policy"]["edition_id"],
                            "applicability_status": context["contract"]["applicability_status"],
                            "used_in_decision": ref in cited})
            report_refs.setdefault(ref)
    manual = proposal["outcome"] == "human_review"
    route = "automatic" if not manual else ("fraud_review" if any(row["code"] == "elevated_fraud_indicators"
                                                                 for row in reasons) else "human_review")
    return {
        "outcome": proposal["outcome"], "explanation": reasons[0]["explanation"], "reasons": reasons,
        "route": route, "decision_confidence": {"level": "insufficient" if manual else "established",
                                                 "basis": "required_policy_and_evidence_checks"},
        "applicable_clauses": clauses,
        "supporting_evidence": [
            {key: sources[ref][key] for key in ("evidence_id", "source_type", "source_ref", "producer",
                                               "extraction_method", "confidence", "confidence_basis")}
            for ref in report_refs if ref in sources
        ],
        "fraud": fraud, "contract_status": contract_status,
        "unresolved_issues": [row for row in findings if row["kind"] in {"contradiction", "missing", "uncertain"}],
        "advisory_findings": [row for row in findings if row["kind"] in {"irrelevant", "advisory"}],
        "amounts": proposal["amounts"],
        "review_reasons": [row["code"] for row in reasons if row["code"] not in SUPPORTING_REASONS]
        if proposal["outcome"] == "human_review" else [],
        "citation_validation": validation,
    }


def verify_canonical_snapshot(snapshot: bytes, audit_store: dict, authority) -> None:
    if authority is None:
        clauses = [row for row in audit_store["evidences"] if row["source_type"] == "contract"]
        records = [row for row in audit_store["evidences"] if row["source_type"] != "contract"]
        rebuilt = prepare_decision_snapshot(audit_store, FraudConfig(), None, (audit_store["contract"], clauses), records)
        if rebuilt == snapshot:
            return
    elif decision_authority(snapshot, audit_store) == authority:
        return
    raise DecisionError("citation_invalid")


def fallback_report(code: str) -> dict:
    return {
        "outcome": "human_review", "explanation": REASONS[code],
        "route": "human_review", "decision_confidence": {"level": "unverified", "basis": "decision_validation_failed"},
        "reasons": [{"code": code, "evidence_ids": [], "explanation": REASONS[code]}],
        "applicable_clauses": [], "supporting_evidence": [], "fraud": None, "contract_status": None,
        "unresolved_issues": [], "advisory_findings": [], "amounts": None, "review_reasons": [code],
        "citation_validation": "invalid" if code == "citation_invalid" else "not_validated",
    }


def report_decision(snapshot: bytes | None, audit_store: dict | None, *, authority=None) -> dict:
    try:
        context = load_context(snapshot)
        verify_canonical_snapshot(snapshot, audit_store, authority)
        expected = decide(context)
        sources = audit_sources(context, audit_store)
    except DecisionError as error:
        return fallback_report(error.code)
    except Exception:
        return fallback_report("invalid_decision_context")
    try:
        report = build_report(expected, context, sources, "valid")
    except Exception:
        return fallback_report("report_construction_failed")
    try:
        validate_proposal(run_arbiter(snapshot), context, expected)
    except DecisionError as error:
        return fallback_report(error.code)
    except Exception:
        return fallback_report("arbiter_unavailable")
    return report
