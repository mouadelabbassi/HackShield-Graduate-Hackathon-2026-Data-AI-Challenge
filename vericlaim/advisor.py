import hashlib
import json
from pathlib import Path

from .arbiter import OUTCOMES, read_json
from .worker import WorkerError, WorkerLimits, run_worker


LIMITS = WorkerLimits(wall_seconds=45, cpu_seconds=35, memory_bytes=4 * 1024**3)


def projection(context):
    policy = context["contract"]
    return {
        "event": context["incident"]["event"],
        "policy_status": policy["applicability_status"],
        "coverage": (policy["policy"] or {}).get("coverage", []),
        "mandatory_clauses": [
            {"id": row["evidence_id"], "topic": row["attributes"]["topic"]}
            for row in context["evidences"] if row["evidence_id"] in policy["mandatory_evidence_ids"]
        ],
        "findings": [
            {key: row[key] for key in ("code", "kind", "evidence_ids")}
            for row in context["consistency"]["findings"] if row["material"]
        ][:10],
        "risk": context["fraud"]["risk_level"],
        "deductible_eur": (policy["policy"] or {}).get("deductible_eur"),
        "supported_quote": bool(context["repair_proofs"]),
        "quote_amounts_eur": [
            {"id": row["evidence_id"], "total": row["attributes"]["repair_total_eur"]}
            for row in context["evidences"] if "repair_total_eur" in row["attributes"]
        ][:6],
    }


def propose(model_path: Path, facts, allowed_ids):
    from llama_cpp import Llama

    aliases = {reference: f"E{index}" for index, reference in enumerate(allowed_ids, 1)}
    by_alias = {alias: reference for reference, alias in aliases.items()}
    fact_json = json.dumps(facts, ensure_ascii=True)
    for reference, alias in aliases.items():
        fact_json = fact_json.replace('"' + reference + '"', '"' + alias + '"')
    schema = {"type": "object", "additionalProperties": False,
              "properties": {"outcome": {"type": "string", "enum": sorted(OUTCOMES)},
                             "evidence_ids": {"type": "array", "maxItems": min(len(aliases), 16),
                                              "items": {"type": "string", "enum": list(by_alias)}},
                             "net_cents": {"anyOf": [{"type": "integer"}, {"type": "null"}]}},
              "required": ["outcome", "evidence_ids", "net_cents"]}
    runtime = Llama(model_path=str(model_path), n_ctx=4096, n_threads=1, n_threads_batch=1, verbose=False,
                    chat_format="chatml", seed=17, use_mmap=False)
    result = runtime.create_chat_completion(messages=[
        {"role": "system", "content": "You advise an insurance reviewer. Use the supplied structured data only. "
         "Select human_review for contradictions or incomplete facts. A risk indicator is not proof of fraud. "
         "Never guess an amount. Cite evidence IDs from the list. Return the specified JSON."},
        {"role": "user", "content": fact_json},
    ], response_format={"type": "json_object", "schema": schema}, temperature=0, max_tokens=180)
    with model_path.open("rb") as file:
        revision = hashlib.file_digest(file, "sha256").hexdigest()
    content = result["choices"][0]["message"]["content"]
    try:
        proposal = read_json(content.encode("utf-8"), 24_000)
        if type(proposal["evidence_ids"]) is not list:
            raise ValueError("Expected a list of aliases.")
        proposal["evidence_ids"] = [by_alias[alias] for alias in proposal["evidence_ids"]]
        content = json.dumps(proposal)
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"proposal": "", "revision": revision}
    return {"proposal": content, "revision": revision}


def validate_advice(raw, decision, allowed):
    proposal = read_json(raw.encode("utf-8"), 24_000)
    if (set(proposal) != {"outcome", "evidence_ids", "net_cents"} or proposal["outcome"] not in OUTCOMES
            or type(proposal["evidence_ids"]) is not list or len(proposal["evidence_ids"]) > 32
            or not all(type(ref) is str and ref in allowed for ref in proposal["evidence_ids"])
            or len(set(proposal["evidence_ids"])) != len(proposal["evidence_ids"])
            or (proposal["net_cents"] is not None and type(proposal["net_cents"]) is not int)):
        raise ValueError("Invalid model proposal.")
    required = {ref for reason in decision["reasons"] for ref in reason["evidence_ids"]}
    net = (decision.get("amounts") or {}).get("estimated_net_after_deductible_cents")
    agrees = (proposal["outcome"] == decision["outcome"] and proposal["net_cents"] == net
              and required <= set(proposal["evidence_ids"]))
    return "agrees" if agrees else "disagrees", proposal["outcome"]


def advise(path, context, decision):
    from time import perf_counter

    start = perf_counter()
    facts = projection(context)
    allowed = {row["id"] for row in facts["mandatory_clauses"]}
    allowed.update(ref for row in facts["findings"] for ref in row["evidence_ids"])
    allowed.update(ref for ref in context["incident"].values() if isinstance(ref, str) and ref.startswith("ev-"))
    allowed.update(ref for reason in decision["reasons"] for ref in reason["evidence_ids"])
    if not allowed:
        return {"status": "insufficient_projection", "attempts": 0}
    facts["allowed_evidence_ids"] = sorted(allowed)
    revision = None
    try:
        output = run_worker(propose, path, facts, sorted(allowed), limits=LIMITS)
        revision = output["revision"]
        status, outcome = validate_advice(output["proposal"], decision, allowed)
        return {"status": status, "outcome": outcome, "revision": revision, "attempts": 1,
                "seconds": perf_counter() - start}
    except WorkerError as error:
        status = error.code
    except (ValueError, TypeError, KeyError, AttributeError):
        status = "invalid_proposal"
    return {"status": status, "revision": revision, "attempts": 1, "seconds": perf_counter() - start}
