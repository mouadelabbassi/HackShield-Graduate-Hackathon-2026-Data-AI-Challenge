import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from .attachments import resolve_attachment
from .evidence import encode_evidence_json
from .files import open_regular_file
from .intake import FIXTURE_ROOT, InputError, read_json
from .models import Claim, Policy
from .retrieval import fuse_ranks, rank_lexical


TOPIC_QUERIES = {
    "collision_coverage": "collision damage covered policy effective dates incident consistent declared event",
    "mechanical_exclusion": "mechanical failure without insured collision excluded coverage",
    "evidence_requirement": "claimant missing evidence of damage description incident human review",
    "fraud_review": "material contradictions declared date damage description repair estimate fraud review",
    "deductible": "deductible stated in policy subtracted eligible repair amount",
}
COVERAGE_CODES = {
    "collision_damage": "collision_damage", "dommages collision": "collision_damage",
    "third_party_liability": "third_party_liability", "theft": "theft", "glass": "glass",
}
FIXTURE_TOPICS = {
    "C-01": "collision_coverage", "C-02": "mechanical_exclusion", "C-03": "evidence_requirement",
    "C-04": "fraud_review", "C-05": "deductible",
}
DECISION_RULES = {
    "collision_coverage": "collision_within_policy_period",
    "mechanical_exclusion": "mechanical_without_collision_exclusion",
    "evidence_requirement": "incident_and_damage_evidence_required",
    "fraud_review": "material_contradictions_require_review",
    "deductible": "deductible_from_eligible_repair",
}
CLAUSE_HEADER = re.compile(r"^##\s+Clause\s+([A-Za-z0-9][A-Za-z0-9._-]{0,63})\s+-\s+(.{1,240})$")
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_CONTRACT_BYTES = 64 * 1024


class ContractError(ValueError):
    pass


@dataclass(frozen=True)
class Clause:
    clause_id: str
    title: str
    text: str
    source_ref: str
    topic: str | None
    supplemental: bool = False
    decision_rule: str | None = None


@dataclass(frozen=True)
class Corpus:
    digest: str
    clauses: tuple[Clause, ...]

    def passages(self) -> dict[str, str]:
        return {item.clause_id: f"{item.title}\n{item.text}" for item in self.clauses}


@dataclass(frozen=True)
class ContractOptions:
    engine: str = "auto"
    semantic_minimum: float = 0.65


def read_corpus(
    root: Path, path: Path, topics: dict, expected_digest: str | None = None, supplemental: dict | None = None,
    decision_rules: dict | None = None,
) -> Corpus:
    supplemental = supplemental or {}
    decision_rules = decision_rules or {}
    if set(topics) & set(supplemental):
        raise ContractError("A clause cannot be both mandatory and supplemental.")
    if any(key not in topics or rule != DECISION_RULES.get(topics[key]) or type(rule) is not str
           for key, rule in decision_rules.items()):
        raise ContractError("Decision rules require matching approved mandatory clauses.")
    with open_regular_file(root, path) as (file, _):
        raw = file.read(MAX_CONTRACT_BYTES + 1)
    if path.suffix.lower() != ".md" or len(raw) > MAX_CONTRACT_BYTES:
        raise ContractError("Expected a bounded Markdown contract.")
    digest = hashlib.sha256(raw).hexdigest()
    if expected_digest is not None and digest != expected_digest:
        raise ContractError("Contract bytes do not match the catalog SHA-256.")
    lines = raw.decode("utf-8-sig").splitlines()
    headers = []
    fence = ""
    for index, line in enumerate(lines):
        marker = re.match(r"^ {0,3}(\x60{3,}|~{3,})(.*)$", line)
        if marker:
            token, rest = marker.groups()
            if not fence:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not rest.strip():
                fence = ""
            continue
        if not fence and re.match(r"^##(?:\s|$)", line):
            heading = CLAUSE_HEADER.fullmatch(line)
            if heading is None:
                raise ContractError("All second-level contract sections require a supported clause header.")
            headers.append((index, heading))
    clauses = []
    seen = set()
    relative = quote(path.relative_to(root).as_posix())
    for position, (index, heading) in enumerate(headers):
        clause_id, title = heading.groups()
        if clause_id in seen:
            raise ContractError("Contract has a duplicate clause ID.")
        seen.add(clause_id)
        end = headers[position + 1][0] if position + 1 < len(headers) else len(lines)
        while end > index + 1 and not lines[end - 1].strip():
            end -= 1
        body = "\n".join(lines[index + 1:end]).strip("\n")
        if not body.strip() or len(body) > 4000:
            raise ContractError("A contract clause is empty or exceeds the supported length.")
        clauses.append(Clause(clause_id, title, body, f"{relative}#L{index + 1}-L{end}",
                              topics.get(clause_id, supplemental.get(clause_id)), clause_id in supplemental,
                              decision_rules.get(clause_id)))
    annotated = set(topics) | set(supplemental)
    if not clauses or len(clauses) > 100 or not annotated <= {item.clause_id for item in clauses}:
        raise ContractError("Contract clause inventory does not match its catalog.")
    return Corpus(digest, tuple(clauses))


def fixture_corpus() -> Corpus:
    root = FIXTURE_ROOT.resolve()
    return read_corpus(root, root / "synthetic-dataset/contracts/auto-policy-synthetic.md", FIXTURE_TOPICS,
                       decision_rules={key: DECISION_RULES[topic] for key, topic in FIXTURE_TOPICS.items()})


def load_catalog(path: Path, upload_root: Path) -> dict[tuple[str, str], Corpus]:
    try:
        root = path.absolute().parent.resolve()
        upload_root = upload_root.resolve()
        if root.is_relative_to(upload_root):
            raise ContractError("Keep the contract catalog outside the upload root.")
        document, _ = read_json(path, root, "contracts")
        entries = document["policies"]
        if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
            raise ContractError("Expected a bounded list of versioned policy bindings.")
        catalog = {}
        for entry in entries:
            policy_id = entry["policy_id"]
            version = entry["policy_version"]
            reference = entry["contract_path"]
            digest = entry["sha256"]
            topics = entry["clause_topics"]
            supplemental = entry.get("supplemental_clause_topics", {})
            decision_rules = entry.get("clause_decision_rules", {})
            if (
                any(type(value) is not str or not value.strip() or len(value) > 256
                    for value in (policy_id, version, reference, digest))
                or DIGEST.fullmatch(digest) is None or not isinstance(topics, dict)
                or not topics or not all(type(topic) is str and topic in TOPIC_QUERIES for topic in topics.values())
                or not isinstance(supplemental, dict)
                or not isinstance(decision_rules, dict)
                or not all(type(topic) is str and topic in TOPIC_QUERIES for topic in supplemental.values())
            ):
                raise ContractError("A policy binding is invalid or uses an unsupported topic.")
            key = (policy_id, version)
            if key in catalog:
                raise ContractError("Policy and version are bound more than once.")
            resolved = resolve_attachment(reference, root, root)
            if resolved.is_relative_to(upload_root):
                raise ContractError("Contract files must be outside the upload root.")
            catalog[key] = read_corpus(root, resolved, topics, digest, supplemental, decision_rules)
        return catalog
    except ContractError:
        raise
    except (InputError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        raise ContractError("Trusted contract catalog could not be loaded.") from error


def policy_context(policy: Policy, fixture: bool) -> dict:
    context = {
        "policy_id": policy.policy_id,
        "policy_source_ref": policy.source_ref,
        "coverage": list(policy.coverage),
        "deductible_eur": str(policy.deductible_eur),
        "effective_from": policy.effective_from.isoformat() if policy.effective_from else None,
        "effective_to": policy.effective_to.isoformat() if policy.effective_to else None,
        "policy_version": policy.policy_version,
        "version_basis": "registry",
    }
    if fixture:
        terms = encode_evidence_json(context, sort_keys=True)
        context["policy_version"] = "sha256:" + hashlib.sha256(terms.encode("utf-8")).hexdigest()
        context["version_basis"] = "synthetic_policy_fingerprint"
    return context


def unresolved_policy_conditions(context: dict) -> list[str]:
    issues = []
    if not context["effective_from"] or not context["effective_to"]:
        issues.append("missing_effective_dates")
    if any(label.strip().casefold() not in COVERAGE_CODES for label in context["coverage"]):
        issues.append("unsupported_coverage_code")
    return issues


def clause_evidence_id(claim_id: str, source_ref: str, attributes: dict) -> str:
    identity = encode_evidence_json([claim_id, source_ref, attributes], sort_keys=True)
    return "ev-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def decision_policy_edition_id(policy: dict, contract_sha256: str | None) -> str:
    binding = encode_evidence_json([policy, contract_sha256], sort_keys=True)
    return hashlib.sha256(binding.encode("utf-8")).hexdigest()


POLICY_FIELDS = ("coverage", "deductible_eur", "effective_from", "effective_to")


def policy_evidence(claim_id: str, context: dict, fixture: bool) -> list[dict]:
    records = []
    for field in POLICY_FIELDS:
        if context[field] is None:
            continue
        source_ref = context["policy_source_ref"] + "/" + field
        attrs = {
            "policy_id": context["policy_id"], "policy_version": context["policy_version"],
            "policy_field": field, "policy_value": context[field],
        }
        records.append({
            "evidence_id": clause_evidence_id(claim_id, source_ref, attrs),
            "claim_id": claim_id, "source_type": "contract", "source_ref": source_ref,
            "claim": "Policy field read from its registered source.",
            "producer": "policy_registry", "confidence": 1.0, "confidence_basis": "literal_observation",
            "extraction_method": "synthetic_policy_field" if fixture else "policy_registry_field",
            "attributes": attrs,
        })
    return records


def mandatory_bindings(corpus: Corpus, topics: tuple[str, ...]) -> tuple[list[Clause], dict[str, str]]:
    clauses, unresolved = [], {}
    for topic in topics:
        matches = [clause for clause in corpus.clauses if clause.topic == topic and not clause.supplemental]
        if len(matches) != 1:
            unresolved[topic] = "conflicting_bindings" if matches else "missing_or_unsupported_binding"
        else:
            clauses.append(matches[0])
    return clauses, unresolved


def supplemental_ranking(
    query: str, corpus: Corpus, topics: tuple[str, ...], options: ContractOptions, semantic,
) -> tuple[list, str]:
    passages = {row.clause_id: f"{row.title}\n{row.text}" for row in corpus.clauses
                if row.supplemental and row.topic in topics}
    if not passages:
        return [], "no_approved_candidates"
    if options.engine == "lexical":
        return rank_lexical(query, passages), "lexical"
    try:
        if semantic is None:
            raise ContractError("Semantic backend unavailable.")
        dense = semantic.rank(query, passages)
        if (
            any(not math.isfinite(hit.score) or not -1.000001 <= hit.score <= 1.000001
                or hit.clause_id not in passages for hit in dense)
            or len({hit.clause_id for hit in dense}) != len(dense)
        ):
            raise ContractError("Semantic backend returned an invalid result.")
        dense = [hit for hit in dense if hit.score >= options.semantic_minimum]
        if options.engine == "hybrid":
            return fuse_ranks(rank_lexical(query, passages), dense), "hybrid"
        return dense, "semantic"
    except Exception:
        return rank_lexical(query, passages), "lexical_fallback"


def contract_records(
    claim: Claim, evidence_topics: tuple[str, ...], options: ContractOptions, *, official_fixture: bool,
    catalog: dict[tuple[str, str], Corpus], fixture: Corpus | None, semantic,
    configuration_error: bool = False,
    event_resolved: bool = True,
) -> tuple[list[dict], dict]:
    result = {"status": "unavailable", "applicability_status": "unresolved", "policy": None,
              "requested_engine": options.engine, "retrieval": [], "missing_topics": list(evidence_topics),
              "required_topics": list(evidence_topics), "binding_issues": {}, "policy_evidence_ids": {}, "notes": [],
              "supplemental_status": "not_run", "event_resolved": event_resolved, "policy_condition_issues": []}
    if claim.policy is None or claim.policy_authority not in {"registry", "synthetic_fixture"}:
        result["status"] = "conflicting_policy_terms" if claim.policy_authority == "conflict" else "unresolved_policy"
        return [], result
    trusted_source = "inline" if official_fixture and claim.policy_authority == "synthetic_fixture" else "registry"
    if claim.policy.source != trusted_source or claim.policy.policy_id != claim.policy_id:
        result["status"] = "unresolved_policy"
        return [], result
    context = policy_context(claim.policy, official_fixture)
    result["policy"] = context
    result["policy_condition_issues"] = unresolved_policy_conditions(context)
    records = policy_evidence(claim.claim_id, context, official_fixture)
    result["policy_evidence_ids"] = {row["attributes"]["policy_field"]: row["evidence_id"] for row in records}
    if configuration_error:
        result["status"] = "catalog_invalid"
        return records, result
    if official_fixture:
        corpus = fixture
    elif context["policy_version"] is None:
        result["status"] = "policy_version_missing"
        return records, result
    else:
        corpus = catalog.get((claim.policy_id, context["policy_version"]))
    if corpus is None:
        result["status"] = "no_matching_contract_version"
        return records, result
    if (
        options.engine not in {"auto", "lexical", "semantic", "hybrid"}
        or not math.isfinite(options.semantic_minimum) or not -1 <= options.semantic_minimum <= 1
    ):
        result["status"] = "retrieval_configuration_invalid"
        return records, result
    result["contract_sha256"] = corpus.digest
    result["unsupported_clause_ids"] = [clause.clause_id for clause in corpus.clauses if clause.topic is None]
    if semantic is not None and options.engine != "lexical":
        result["semantic_model"] = {"model_id": semantic.model_id, "revision": semantic.revision}
    mandatory, unresolved = mandatory_bindings(corpus, evidence_topics)
    result["missing_topics"] = list(unresolved)
    result["binding_issues"] = unresolved
    query = " ".join(TOPIC_QUERIES[topic] for topic in evidence_topics)
    ranked, engine = supplemental_ranking(query, corpus, evidence_topics, options, semantic)
    result["supplemental_status"] = engine
    clause_index = {clause.clause_id: clause for clause in corpus.clauses}
    selected = [(clause, "catalog_binding", None) for clause in mandatory]
    selected.extend((clause_index[hit.clause_id], engine, round(hit.score, 6)) for hit in ranked[:3])
    for clause, method, score in selected:
        attrs = {
            "clause_id": clause.clause_id, "clause_title": clause.title, "clause_text": clause.text,
            "topic": clause.topic, "policy_id": claim.policy_id, "policy_version": context["policy_version"],
            "contract_sha256": corpus.digest, "policy_source_ref": context["policy_source_ref"],
            "binding": "supplemental" if clause.supplemental else "mandatory",
            "decision_rule": clause.decision_rule,
        }
        evidence_id = clause_evidence_id(claim.claim_id, clause.source_ref, attrs)
        records.append({
            "evidence_id": evidence_id, "claim_id": claim.claim_id, "source_type": "contract",
            "source_ref": clause.source_ref, "claim": "Clause retrieved from the applicable contract edition.",
            "producer": "contract_rag", "extraction_method": "contract_clause",
            "confidence": 1.0, "confidence_basis": "literal_observation", "attributes": attrs,
        })
        result["retrieval"].append({
            "topic": clause.topic, "clause_id": clause.clause_id, "evidence_id": evidence_id,
            "binding": attrs["binding"], "engine": method, "score": score,
        })
    if (unresolved or not evidence_topics or not event_resolved or result["unsupported_clause_ids"]
            or result["policy_condition_issues"]):
        result["status"] = "unresolved_applicability"
    else:
        result["status"] = "retrieved"
        result["applicability_status"] = "bound"
    return records, result
