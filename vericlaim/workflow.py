from dataclasses import asdict
from time import perf_counter

from .analysis import analyze_batch
from .contracts import ContractError, ContractOptions, load_catalog
from .decisions import fallback_report, report_decision
from .domain import classify_domain, corroborated_outside
from .intake import dossier_root_for_manifest
from .pipeline import ClaimExecution, execute_plan, prepare_claims
from .yolo import MODEL_LIMITS


def process_manifest(manifest, *, root=None, policies=None, official_fixtures=False, plan_only=False,
                     evidence_only=False, analysis_only=False, contract_catalog=None, fraud_config=None,
                     options=ContractOptions(), semantic=None, ocr=None, detector=None, progress=None,
                     specialist_workers=2, profile=None, audio=None, domain_model=None, advisor=None):
    start = perf_counter()
    if progress:
        progress("validating")
    plans = prepare_claims(manifest, dossier_root=root, policy_registry=policies, official_fixtures=official_fixtures)
    rows = [asdict(plan) for plan in plans]
    if profile is not None:
        profile["intake_seconds"] = perf_counter() - start
    if plan_only:
        return rows
    start = perf_counter()
    if domain_model is not None:
        for row, plan in zip(rows, plans):
            if plan.claim:
                classification = classify_domain(plan.claim.incident.description, domain_model)
                row["domain_classification"] = {**classification, "declared": plan.claim.domain,
                                                "outside_scope": corroborated_outside(classification)}
    if profile is not None:
        profile["domain_seconds"] = perf_counter() - start

    if progress:
        progress("extracting")
    root = dossier_root_for_manifest(manifest, root, official_fixtures)
    executions = []
    if profile is not None:
        profile["claims"] = []
    for row, plan in zip(rows, plans):
        start = perf_counter()
        stage_seconds = {} if profile is not None else None
        if row.get("domain_classification", {}).get("outside_scope"):
            executions.append(ClaimExecution("outside_domain", None))
        else:
            executions.append(execute_plan(plan, root, ocr=ocr, detector=detector, specialist_workers=specialist_workers,
                                           stage_seconds=stage_seconds, audio=audio,
                                           detector_limits=MODEL_LIMITS if detector is not None else None))
        if profile is not None:
            profile["claims"].append({"claim_id": plan.claim_id, "extraction_seconds": perf_counter() - start,
                                      "specialist_seconds": stage_seconds})
    for row, execution in zip(rows, executions):
        row["execution"] = asdict(execution)
    if evidence_only:
        return rows

    if progress:
        progress("analyzing")
    start = perf_counter()
    catalog, catalog_invalid = None, False
    if contract_catalog is not None:
        try:
            catalog = load_catalog(contract_catalog, root)
        except ContractError:
            catalog_invalid = True
    analyses = analyze_batch(plans, tuple(executions), catalog=catalog, options=options,
                             fraud_config=fraud_config, semantic=semantic, catalog_invalid=catalog_invalid)
    if profile is not None:
        profile["analysis_seconds"] = perf_counter() - start
    if progress:
        progress("deciding")
    for index, (row, analysis) in enumerate(zip(rows, analyses)):
        row["analysis"] = {
            "status": analysis.status, "validated_evidence_store": analysis.validated_evidence_store,
            "issues": tuple(asdict(issue) for issue in analysis.issues), "decision_context": analysis.decision_context,
        }
        if not analysis_only:
            start = perf_counter()
            if row.get("domain_classification", {}).get("outside_scope"):
                row["decision"] = fallback_report("outside_domain")
            else:
                row["decision"] = report_decision(analysis.decision_snapshot, analysis.validated_evidence_store,
                                                  authority=analysis.decision_authority)
                if advisor is not None and row["decision"]["citation_validation"] == "valid":
                    from .advisor import advise
                    row["advisor"] = advise(advisor, analysis.decision_context, row["decision"])
            if profile is not None:
                profile["claims"][index]["decision_seconds"] = perf_counter() - start
    return rows
