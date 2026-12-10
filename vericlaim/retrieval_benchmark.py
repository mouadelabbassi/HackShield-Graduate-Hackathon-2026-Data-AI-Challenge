import argparse
import json
import statistics
import time
from pathlib import Path

from .contracts import TOPIC_QUERIES, ContractOptions, fixture_corpus, mandatory_bindings, read_corpus, supplemental_ranking
from .retrieval import fuse_ranks, rank_lexical
from .semantic import E5Retriever


def metrics(runs: list[tuple[set[str], list[str], float]]) -> dict:
    if not runs or any(not relevant for relevant, _, _ in runs):
        raise ValueError("Metrics require queries with a relevance set.")
    hits = {
        k: sum(len(relevant.intersection(ranking[:k])) / len(relevant) for relevant, ranking, _ in runs) / len(runs)
        for k in (1, 3)
    }
    reciprocal_ranks = [
        next((1 / rank for rank, clause in enumerate(ranking, start=1) if clause in relevant), 0)
        for relevant, ranking, _ in runs
    ]
    return {
        "queries": len(runs), "recall_at_1": round(hits[1], 6), "recall_at_3": round(hits[3], 6),
        "mrr": round(statistics.mean(reciprocal_ranks), 6),
        "median_query_ms": round(statistics.median(ms for _, _, ms in runs), 3),
    }


def development_benchmark(queries: list, model_path: Path) -> dict:
    passages = fixture_corpus().passages()
    if any(not set(entry["relevant"]) <= passages.keys() for entry in queries):
        raise ValueError("Query set cites an unknown clause.")
    started = time.perf_counter()
    semantic = E5Retriever(model_path)
    semantic.rank("warm up the clause index", passages)
    setup_seconds = time.perf_counter() - started
    runs = {name: [] for name in ("lexical", "semantic", "hybrid")}
    for entry in queries:
        query, relevant = entry["query"], set(entry["relevant"])
        start = time.perf_counter()
        lexical = rank_lexical(query, passages)
        lexical_ms = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        dense = semantic.rank(query, passages)
        semantic_ms = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        hybrid = fuse_ranks(lexical, dense)
        hybrid_ms = (time.perf_counter() - start) * 1000 + lexical_ms + semantic_ms
        for name, ranking, elapsed in (
            ("lexical", lexical, lexical_ms), ("semantic", dense, semantic_ms), ("hybrid", hybrid, hybrid_ms)
        ):
            runs[name].append((relevant, [hit.clause_id for hit in ranking], elapsed))
    return {
        "clauses": len(passages), "model": semantic.model_id, "revision": semantic.revision,
        "model_and_index_setup_seconds": round(setup_seconds, 3),
        "metrics": {key: metrics(value) for key, value in runs.items()},
    }


def evaluate_scoped(queries: list, editions: dict, engine: str, semantic, *, operational_queries: bool) -> dict:
    runs = []
    complete, expected_clauses, found_clauses, negative_hits, false_hits, returned = 0, 0, 0, 0, 0, 0
    unresolved_queries, negative_queries = 0, 0
    options = ContractOptions(engine)
    for entry in queries:
        topics = tuple(entry["topics"])
        query = " ".join(TOPIC_QUERIES[topic] for topic in topics) if operational_queries else entry["query"]
        relevant, expected = set(entry["relevant"]), set(entry["mandatory"])
        started = time.perf_counter()
        corpus = editions.get(entry["edition"])
        if corpus is None:
            bindings, issues, matches = [], topics, []
        else:
            bindings, issues = mandatory_bindings(corpus, topics)
            matches, backend = supplemental_ranking(query, corpus, topics, options, semantic)
            if engine == "semantic" and backend not in {"semantic", "no_approved_candidates"}:
                raise ValueError("Semantic benchmark unexpectedly fell back to lexical ranking.")
        ranking = [item.clause_id for item in matches[:3]]
        elapsed_ms = (time.perf_counter() - started) * 1000
        if corpus is not None and not (expected | relevant) <= corpus.passages().keys():
            raise ValueError("Benchmark label is outside the selected policy edition.")
        mandatory = {row.clause_id for row in bindings}
        complete += mandatory == expected and set(issues) == set(entry.get("unresolved", []))
        expected_clauses += len(expected)
        found_clauses += len(expected & mandatory)
        unresolved_queries += bool(issues)
        negative_queries += not relevant
        negative_hits += not relevant and bool(ranking)
        returned += len(ranking)
        false_hits += len(set(ranking) - relevant)
        runs.append((relevant, ranking, elapsed_ms))
    positives = [(truth, ranking, elapsed) for truth, ranking, elapsed in runs if truth]
    elapsed = sorted(ms for _, _, ms in runs)
    return {
        "queries": len(runs), "exact_mandatory_and_unresolved": complete,
        "expected_mandatory_clauses_found": found_clauses, "expected_mandatory_clauses": expected_clauses,
        "unresolved_queries": unresolved_queries, "negative_queries": negative_queries,
        "negative_queries_with_hits": negative_hits, "false_supplemental_at_3": false_hits,
        "supplemental_results_at_3": returned, "positive_supplemental_metrics": metrics(positives),
        "median_query_ms": round(statistics.median(elapsed), 3),
        "p95_query_ms": round(statistics.quantiles(elapsed, n=20, method="inclusive")[18], 3),
        "total_query_ms": round(sum(elapsed), 3),
    }


def heldout_benchmark(data: dict, root: Path, model_path: Path | None) -> dict:
    started = time.perf_counter()
    editions = {
        key: read_corpus(root, root / entry["file"], entry["mandatory"], supplemental=entry["supplemental"])
        for key, entry in data["editions"].items()
    }
    catalog_ms = (time.perf_counter() - started) * 1000
    semantic = None
    model_seconds = None
    if model_path is not None:
        started = time.perf_counter()
        semantic = E5Retriever(model_path)
        model_seconds = round(time.perf_counter() - started, 3)
    queries = data["queries"]
    engines = ["lexical", "semantic"] if semantic else ["lexical"]
    return {
        "editions": len(editions), "clauses": sum(len(item.clauses) for item in editions.values()),
        "catalog_ms": round(catalog_ms, 3), "model_setup_seconds": model_seconds,
        "model_revision": semantic.revision if semantic else None,
        "authored_queries": {name: evaluate_scoped(queries, editions, name, semantic, operational_queries=False)
                             for name in engines},
        "production_topic_queries": {name: evaluate_scoped(queries, editions, name, semantic, operational_queries=True)
                                      for name in engines},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate edition-scoped mandatory binding and supplemental clause ranking.")
    parser.add_argument("--queries", type=Path, default=Path("evaluation/heldout_contract_queries.json"))
    parser.add_argument("--embedding-model", type=Path)
    args = parser.parse_args()
    data = json.loads(args.queries.read_text(encoding="utf-8"))
    if isinstance(data, list):
        if args.embedding_model is None:
            parser.error("The development benchmark requires --embedding-model.")
        result = development_benchmark(data, args.embedding_model)
    else:
        result = heldout_benchmark(data, args.queries.resolve().parent, args.embedding_model)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
