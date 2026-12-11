import argparse
import json
import re
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from evaluation.evaluate_decisions import independent_command
from evaluation.final_checks import distribution
from vericlaim.advisor import advise
from vericlaim.claim_semantics import interpret_narrative, normalized
from vericlaim.domain import classify_domain
from vericlaim.specialists.audio import AUDIO_LIMITS, audio_output, local_whisper, read_audio
from vericlaim.worker import WorkerError, run_worker
from vericlaim.workflow import process_manifest


SPEECH = [
    ("en-impact", "en", "A truck struck the left front door.", "affirmed"),
    ("en-denial", "en", "There was no collision.", "denied"),
    ("en-ambiguous", "en", "The mechanic thinks a crash may have happened.", "uncertain"),
    ("fr-impact", "fr", "Un camion a heurté la portière avant gauche.", "affirmed"),
    ("fr-denial", "fr", "Il n’y a pas eu de collision.", "denied"),
    ("fr-ambiguous", "fr", "Le garage ne sait pas si un accrochage a eu lieu.", "uncertain"),
]
DOMAINS = [
    ("auto", "The rear bumper cracked when a van backed into me."),
    ("auto", "Le pare-chocs arrière est fissuré après un accrochage."),
    ("auto", "A truck struck the left front door."),
    ("auto", "Mon véhicule est tombé en panne pendant le trajet."),
    ("home", "The ceiling and furniture were ruined by a burst pipe in my apartment."),
    ("home", "Une fuite a endommagé les meubles de mon appartement."),
    ("home", "Hail broke the roof tiles."),
    ("health", "Reimbursement requested for prescribed medication."),
    ("health", "The hospital invoice includes surgery and inpatient care."),
    ("health", "Remboursement demandé après une intervention à la clinique."),
    ("liability", "Our dog injured a pedestrian and the pedestrian is seeking damages."),
    ("liability", "Un tiers réclame une indemnisation après une chute chez moi."),
    ("liability", "Civil liability for damage to a neighbour's belongings."),
    ("unknown", "The file contains no incident details."),
    ("unknown", "Un événement a été signalé, sans autre précision."),
    ("unknown", "Please call me regarding our agreement."),
]


def edit_distance(first, second):
    row = list(range(len(second) + 1))
    for index, left in enumerate(first, 1):
        updated = [index]
        for column, right in enumerate(second, 1):
            updated.append(min(row[column] + 1, updated[-1] + 1, row[column - 1] + (left != right)))
        row = updated
    return row[-1]


def words(text):
    return re.findall(r"[a-z0-9]+", normalized(text))


def speech_bench(model, assets):
    audio = local_whisper(model)
    rows = []
    for key, language, expected, assertion in SPEECH:
        start = perf_counter()
        try:
            result = run_worker(read_audio, (assets / f"{key}.wav").read_bytes(), audio, limits=AUDIO_LIMITS)
            audio_output(result, audio)
        except WorkerError as error:
            result = {"status": error.code, "segments": []}
        except ValueError:
            result = {"status": "invalid_segments", "segments": []}
        text = " ".join(segment["text"] for segment in result["segments"])
        truth_words, heard_words = words(expected), words(text)
        truth, heard = " ".join(truth_words), " ".join(heard_words)
        rows.append({"case": key, "reference": expected, "transcript": text,
                     "expected_language": language, "language_correct": bool(result["segments"])
                     and result["segments"][0]["language"] == language,
                     "expected_collision": assertion, "collision": interpret_narrative(text).collision,
                     "status": result["status"], "seconds": perf_counter() - start,
                     "word_errors": edit_distance(truth_words, heard_words), "character_errors": edit_distance(truth, heard),
                     "words": len(truth_words), "characters": len(truth)})
        print("speech", key, result["status"], flush=True)
    return {"scope": "Six synthetic text-to-speech recordings. No claim production data.", "model_revision": audio.revision,
            "WER": sum(row["word_errors"] for row in rows) / sum(row["words"] for row in rows),
            "CER": sum(row["character_errors"] for row in rows) / sum(row["characters"] for row in rows),
            "assertion_accuracy": sum(row["collision"] == row["expected_collision"] for row in rows) / len(rows),
            "language_accuracy": sum(row["language_correct"] for row in rows) / len(rows),
            "seconds": distribution([row["seconds"] for row in rows]), "rows": rows}


def domain_bench(model):
    rows = []
    for expected, narrative in DOMAINS:
        start = perf_counter()
        result = classify_domain(narrative, model)
        model_elapsed = perf_counter() - start
        start = perf_counter()
        classify_domain(narrative)
        rows.append({**result, "expected": expected, "description": narrative, "seconds": model_elapsed,
                     "lexical_seconds": perf_counter() - start})
        print("domain", expected, result["predicted"], result["status"], flush=True)
    metrics = {}
    for key in ("baseline", "predicted"):
        confusion = Counter((row["expected"], row[key]) for row in rows)
        f1 = []
        for label in {row["expected"] for row in rows}:
            count = sum(n * ((left == label) + (right == label)) for (left, right), n in confusion.items())
            f1.append(2 * confusion[label, label] / count)
        metrics[key] = {"accuracy": sum(n for (a, b), n in confusion.items() if a == b) / len(rows),
                        "macro_f1": sum(f1) / len(f1),
                        "abstention": sum(row[key] == "unknown" for row in rows) / len(rows),
                        "confusion": [[a, b, n] for (a, b), n in sorted(confusion.items())]}
    return {"metrics": metrics, "nli_successes": sum(row["backend"] == "nli" for row in rows),
            "seconds": distribution([row["seconds"] for row in rows]),
            "lexical_seconds": distribution([row["lexical_seconds"] for row in rows]), "rows": rows}


def arbitration_bench(model):
    examples = [
        {"id": "A1", "description": "A truck struck the left front door.", "outcome": "covered"},
        {"id": "A2", "description": "The engine failed. There was no impact.", "event": "mechanical_failure",
         "no_estimate": True, "outcome": "not_covered"},
        {"id": "A3", "description": "I narrowly avoided a collision in the street.", "outcome": "human_review"},
        {"id": "A4", "description": "Un camion a heurté la portière avant gauche.", "scope": "aile arrière gauche",
         "outcome": "human_review"},
    ]
    with TemporaryDirectory(prefix="vericlaim-advisor-") as folder:
        manifest, _, registry, _, catalog = independent_command(Path(folder), examples)
        records = process_manifest(Path(manifest), policies=Path(registry), contract_catalog=Path(catalog))
        results = []
        for example, row in zip(examples, records, strict=True):
            decision = row["decision"]
            result = advise(model, row["analysis"]["decision_context"], decision)
            results.append({"case": example["id"], "expected": example["outcome"], "deterministic": decision["outcome"],
                            "advisor": result, "controlled": decision["outcome"]})
            print("advisor", example["id"], result, flush=True)
    count = len(results)
    return {"cases": results,
            "advisor_status_counts": dict(Counter(row["advisor"]["status"] for row in results)),
            "advisor_seconds": distribution([row["advisor"]["seconds"] for row in results if "seconds" in row["advisor"]]),
            "external_api_cost_eur": 0, "decision_accuracy": {
        "deterministic": sum(row["expected"] == row["deterministic"] for row in results) / count,
        "standalone_advice": sum(row["expected"] == row["advisor"].get("outcome") for row in results) / count,
        "controlled": sum(row["expected"] == row["controlled"] for row in results) / count,
    }}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("speech", "domain", "advisor"))
    parser.add_argument("model", type=Path)
    parser.add_argument("--audio-assets", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "speech":
        result = speech_bench(args.model, args.audio_assets)
    else:
        result = {"domain": domain_bench, "advisor": arbitration_bench}[args.mode](args.model)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
