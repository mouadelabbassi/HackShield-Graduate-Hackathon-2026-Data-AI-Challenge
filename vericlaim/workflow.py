from dataclasses import asdict
from time import perf_counter

from .analysis import analyze_batch
from .contracts import ContractError, ContractOptions, load_catalog
from .decisions import report_decision
from .intake import dossier_root_for_manifest
from .pipeline import execute_plan, prepare_claims
from .yolo import MODEL_LIMITS


def process_manifest(manifest, *, root=None, policies=None, official_fixtures=False, plan_only=False,
                     evidence_only=False, analysis_only=False, contract_catalog=None, fraud_config=None,
                     options=ContractOptions(), semantic=None, ocr=None, detector=None, progress=None,
                     specialist_workers=2, profile=None):
    start = perf_counter()
    if progress:
        progress("validating")
    plans = prepare_claims(manifest, dossier_root=root, policy_registry=policies, official_fixtures=official_fixtures)
    rows = [asdict(plan) for plan in plans]
    if profile is not None:
        profile["intake_seconds"] = perf_counter() - start
    if plan_only:
        return rows

    if progress:
        progress("extracting")
    root = dossier_root_for_manifest(manifest, root, official_fixtures)
    executions = []
    if profile is not None:
        profile["claims"] = []
    for plan in plans:
        start = perf_counter()
        stage_seconds = {} if profile is not None else None
        executions.append(execute_plan(plan, root, ocr=ocr, detector=detector, specialist_workers=specialist_workers,
                                       stage_seconds=stage_seconds,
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
            row["decision"] = report_decision(analysis.decision_snapshot, analysis.validated_evidence_store,
                                              authority=analysis.decision_authority)
            if profile is not None:
                profile["claims"][index]["decision_seconds"] = perf_counter() - start
    return rows
