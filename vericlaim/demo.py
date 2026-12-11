import argparse
import base64
import binascii
import hashlib
import json
import math
import os
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlsplit
from uuid import uuid4

from .arbiter import read_json
from .attachments import read_verified_attachment
from .contracts import DECISION_RULES, FIXTURE_TOPICS
from .demo_store import DemoStore, now, serialized
from .intake import DEMO_MANIFEST, FIXTURE_ROOT, PACK_MANIFEST, dossier_root_for_manifest
from .letters import settlement_pdf
from .models import Attachment
from .pipeline import MAX_SPECIALIST_WORKERS
from .specialists.ocr import local_ocr
from .specialists.audio import local_whisper
from .telemetry import execution_trace
from .workflow import process_manifest
from .yolo import configure_detector


WEB = Path(__file__).parent / "web"
MAX_BODY = 15 * 1024 * 1024
MAX_FILE = 4 * 1024 * 1024
MAX_UPLOAD = 10 * 1024 * 1024
MAX_EVALUATION_BYTES = 512 * 1024
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,99}\.(?:txt|pdf|png|jpe?g|wav)", re.I)
DEVICE_NAME = re.compile(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", re.I)
CASE_KEY = re.compile(r"[a-z0-9-]{1,48}")
DEMO_POLICY = "POL-LOCAL-AUTO-001"


def local_model_settings(path: Path) -> dict:
    try:
        with path.open("rb") as source:
            settings = read_json(source.read(4097), 4096)
    except FileNotFoundError:
        return {}
    fields = {"model_manifest", "model_sha256", "audio_model", "audio_sha256"}
    if not isinstance(settings, dict) or settings.keys() - fields:
        raise ValueError("Invalid model settings; expected paths and SHA-256 checksums.")
    for name, digest in (("model_manifest", "model_sha256"), ("audio_model", "audio_sha256")):
        if name not in settings and digest not in settings:
            continue
        value = settings.get(name)
        hash_value = settings.get(digest)
        if not isinstance(value, str) or not value.strip() or not isinstance(hash_value, str) or not re.fullmatch(r"[a-f0-9]{64}", hash_value):
            raise ValueError("Each configured model needs a path and its SHA-256 checksum.")
        settings[name] = path.parent / value
    return settings


def unique_members(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field.")
    return result


def reject_constant(_):
    raise ValueError("Expected finite JSON values.")


def read_evaluation(path: Path) -> dict | None:
    try:
        with path.open("rb") as source:
            raw = source.read(MAX_EVALUATION_BYTES + 1)
        if len(raw) > MAX_EVALUATION_BYTES:
            raise ValueError("Evaluation artifact exceeds the size limit.")
        result = json.loads(raw, object_pairs_hook=unique_members, parse_constant=reject_constant)
        if isinstance(result, dict) and "suites" not in result and "official_development" in result:
            sample = result["official_development"]
            result = {"suites": result, "revision": "operator artifact", "runs": len(sample.get("cli_seconds", []))}
        return result if isinstance(result, dict) and isinstance(result.get("suites"), dict) and all(
            isinstance(row, dict) and isinstance(row.get("metrics"), dict)
            and all(type(row.get(key)) in (float, int) and math.isfinite(row[key]) and row[key] >= 0
                    for key in ("median_cli_seconds", "p95_cli_seconds")) for row in result["suites"].values()
        ) else None
    except (OSError, ValueError, AttributeError, RecursionError):
        return None


class LocalDemo:
    def __init__(self, state: Path, *, model_manifest=None, model_sha256=None, device="cpu", ocr=None,
                 evaluation=WEB / "evaluation.json", hourly_cost=None, specialist_workers=2, audio_model=None, audio_sha256=None,
                 domain_model=None, advisor=None):
        self.state = state.resolve()
        if self.state.is_relative_to(FIXTURE_ROOT.resolve()):
            raise ValueError("Keep the local state directory outside the official datasets.")
        self.state.mkdir(parents=True, exist_ok=True)
        self.uploads = self.state / "uploads"
        self.uploads.mkdir(exist_ok=True)
        trusted = self.state / "operator"
        trusted.mkdir(exist_ok=True)
        if any(directory.resolve() != directory for directory in (self.uploads, trusted)):
            raise ValueError("Local upload and operator directories must not redirect elsewhere.")
        if model_manifest is not None and model_manifest.resolve().is_relative_to(self.uploads):
            raise ValueError("Keep model bundles outside upload storage.")
        if hourly_cost is not None and (not math.isfinite(hourly_cost) or hourly_cost < 0):
            raise ValueError("Use a finite non-negative compute rate.")
        database = self.state / "demo.sqlite3"
        if database.is_symlink():
            raise ValueError("Keep the local audit database in its designated directory.")
        self.store = DemoStore(database)
        self.registry, self.catalog = self.configure_local_policy(trusted)
        self.local_policy, = json.loads(self.registry.read_text(encoding="utf-8"))
        self.detector, self.damage_model = configure_detector(model_manifest, model_sha256, device)
        self.specialist_workers = specialist_workers
        self.ocr = ocr
        if any(path is not None and path.resolve().is_relative_to(self.state) for path in (audio_model, domain_model, advisor)):
            raise ValueError("Keep optional models outside the demo state.")
        try:
            self.audio = local_whisper(audio_model)
            if audio_sha256 is not None and (self.audio is None or self.audio.revision != audio_sha256):
                self.audio = None
                self.audio_status = "verification_failed"
            else:
                self.audio_status = "configured" if self.audio else "not_configured"
            if self.audio and find_spec("faster_whisper") is None:
                self.audio = None
                self.audio_status = "runtime_unavailable"
        except (ValueError, OSError):
            self.audio = None
            self.audio_status = "verification_failed"
        self.domain_model = domain_model
        self.advisor = advisor
        self.evaluation = read_evaluation(evaluation)
        self.hourly_cost = hourly_cost
        self.token = secrets.token_urlsafe(32)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vericlaim-claim")
        self.slots = threading.BoundedSemaphore(4)

    @staticmethod
    def configure_local_policy(trusted):
        contract = trusted / "demo-contract.md"
        registry = trusted / "policies.json"
        catalog = trusted / "catalog.json"
        source = (FIXTURE_ROOT / "synthetic-dataset/contracts/auto-policy-synthetic.md").read_bytes()
        legacy_policy = {"policy_id": DEMO_POLICY, "policy_version": "local-demo-v1", "coverage": ["collision_damage"],
                  "deductible_eur": 300, "effective_from": "2026-01-01", "effective_to": "2026-12-31"}
        policy = dict(legacy_policy, policy_version="local-demo-v2", deductible_eur=150)
        legacy_bytes = serialized([legacy_policy]).encode("utf-8")
        if not registry.is_symlink() and registry.is_file() and registry.stat().st_size == len(legacy_bytes):
            if registry.read_bytes() == legacy_bytes:
                policy = legacy_policy
        binding = {"policy_id": policy["policy_id"], "policy_version": policy["policy_version"],
                   "contract_path": contract.name, "sha256": hashlib.sha256(source).hexdigest(),
                   "clause_topics": FIXTURE_TOPICS,
                   "clause_decision_rules": {key: DECISION_RULES[topic] for key, topic in FIXTURE_TOPICS.items()}}
        for path, content in ((contract, source), (registry, serialized([policy]).encode("utf-8")),
                              (catalog, serialized({"policies": [binding]}).encode("utf-8"))):
            try:
                with path.open("xb") as file:
                    file.write(content)
            except FileExistsError:
                if path.is_symlink() or path.read_bytes() != content:
                    raise ValueError("An existing local demo policy differs from the verified policy.")
        return registry, catalog

    def seed_official(self):
        existing = {item["id"] for item in self.store.list_claims()}
        for prefix, path, count in (("official-demo-", DEMO_MANIFEST, 1), ("official-pack-", PACK_MANIFEST, 4)):
            if all(f"{prefix}{index}" in existing for index in range(count)):
                continue
            forms = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(forms, dict):
                forms = [forms]
            start = perf_counter()
            rows = process_manifest(path, official_fixtures=True, ocr=self.ocr, detector=self.detector,
                                    specialist_workers=self.specialist_workers)
            if len(rows) != len(forms):
                raise ValueError("Official input coverage did not match the supplied cases.")
            elapsed = round(perf_counter() - start, 3)
            self.store.seed((f"{prefix}{i}", row["claim_id"], now(), serialized(row), serialized(form), elapsed)
                            for i, (row, form) in enumerate(zip(rows, forms)))

    def info(self):
        return {"token": self.token, "damage_model": self.damage_model, "demo_policy": {**self.local_policy, "currency": "EUR"},
                "letters_available": find_spec("reportlab") is not None,
                "audio_model": self.audio.revision if self.audio else None, "audio_status": self.audio_status}

    def prepare_upload(self, payload, key):
        if type(payload) is not dict or set(payload) != {"authorized_test_data", "claim", "files"}:
            raise ValueError("Expected a test claim and its attachment list.")
        if payload["authorized_test_data"] is not True:
            raise ValueError("Confirm that the upload contains authorized synthetic or test data only.")
        claim, supplied = payload["claim"], payload["files"]
        if type(claim) is not dict or set(claim) != {"incident", "estimated_amount_eur"}:
            raise ValueError("Expected incident and estimated amount fields.")
        incident, amount = claim["incident"], claim["estimated_amount_eur"]
        if type(incident) is not dict or set(incident) != {"date", "type", "description"} or any(
            type(incident[key]) is not str or len(incident[key]) > maximum
            for key, maximum in (("date", 10), ("type", 40), ("description", 2000))
        ) or (amount is not None and (type(amount) not in (int, float) or not math.isfinite(amount))):
            raise ValueError("Invalid incident or amount fields.")
        if type(supplied) is not list or len(supplied) > 6:
            raise ValueError("A dossier accepts up to six attachments.")
        files = {}
        for entry in supplied:
            if type(entry) is not dict or set(entry) != {"name", "data"} or type(entry["name"]) is not str:
                raise ValueError("Invalid attachment entry.")
            name = entry["name"]
            if (not FILE_NAME.fullmatch(name) or ".." in name or DEVICE_NAME.fullmatch(name.split(".", 1)[0].strip())
                    or name.casefold() in files):
                raise ValueError("Use unique local TXT, PDF, JPEG, PNG or WAV filenames.")
            if type(entry["data"]) is not str or not 0 < len(entry["data"]) <= (MAX_FILE + 2) // 3 * 4:
                raise ValueError("An attachment is empty or exceeds the 4 MiB limit.")
            try:
                body = base64.b64decode(entry["data"], validate=True)
            except (ValueError, binascii.Error) as error:
                raise ValueError("An attachment is not valid encoded file data.") from error
            if not 0 < len(body) <= MAX_FILE:
                raise ValueError("An attachment is empty or exceeds the 4 MiB limit.")
            files[name.casefold()] = (name, body)
        if sum(len(body) for _, body in files.values()) > MAX_UPLOAD:
            raise ValueError("The total decoded attachment size exceeds 10 MiB.")
        form = {**claim, "claim_id": "TEST-" + key[:10].upper(), "domain": "auto", "policy_id": DEMO_POLICY,
                "attachments": [name for name, _ in files.values()]}
        return form, files.values()

    def submit(self, payload):
        key = uuid4().hex
        form, files = self.prepare_upload(payload, key)
        if not self.slots.acquire(blocking=False):
            raise OverflowError("The local processing queue is full. Wait for an active dossier to finish.")
        try:
            root = self.uploads / key
            root.mkdir()
            for name, content in files:
                with (root / name).open("xb") as file:
                    file.write(content)
            manifest = root / "claim.json"
            manifest.write_text(serialized(form), encoding="utf-8")
            self.store.enqueue(key, form["claim_id"], form)
            self.executor.submit(self.process_upload, key, manifest)
        except Exception:
            self.slots.release()
            raise
        return key

    def process_upload(self, key, manifest):
        start = perf_counter()
        try:
            profile = {}
            row, = process_manifest(manifest, policies=self.registry, contract_catalog=self.catalog, ocr=self.ocr,
                                    detector=self.detector, progress=lambda phase: self.store.phase(key, phase),
                                    specialist_workers=self.specialist_workers, audio=self.audio, profile=profile,
                                    domain_model=self.domain_model, advisor=self.advisor)
            row["damage_model"] = {key: self.damage_model.get(key) for key in
                                   ("status", "model_id", "revision", "manifest_sha256", "device")}
            profile["wall_seconds"] = round(perf_counter() - start, 3)
            row["telemetry"] = execution_trace(profile, row, self.hourly_cost)
            self.store.complete(key, row, profile["wall_seconds"])
        except Exception:
            self.store.fail(key)
        finally:
            self.slots.release()

    def detail(self, key):
        record = self.store.detail(key)
        claim = ((record["data"] or {}).get("claim") or {})
        record["sources"] = [{"name": Path(item["source_ref"]).name, "media_type": item["media_type"],
                              "role": item["role"], "locator": quote(item["source_ref"]),
                              "url": f"/api/claims/{key}/sources/{index}"}
                             for index, item in enumerate(claim.get("attachments", []))]
        return record

    def original_source(self, key, index):
        record = self.store.detail(key)
        claim = ((record["data"] or {}).get("claim") or {})
        attachments = tuple(Attachment(**item) for item in claim.get("attachments", []))
        if not 0 <= index < len(attachments):
            raise KeyError("source")
        asset = attachments[index]
        if record["fixture"]:
            manifest = DEMO_MANIFEST if key.startswith("official-demo-") else PACK_MANIFEST
            root = dossier_root_for_manifest(manifest, None, True)
        else:
            root = self.uploads / key
        contents = read_verified_attachment(SimpleNamespace(attachments=attachments), asset.source_ref, root)
        return contents, asset.media_type

    def audit_report(self, key):
        record = self.detail(key)
        data = record["data"] or {}
        if not data.get("decision"):
            raise KeyError("report")
        return {
            "claim_id": record["claim_id"], "automated_decision": data["decision"],
            "validated_evidence_store": (data.get("analysis") or {}).get("validated_evidence_store"),
            "original_source_references": {"form": data.get("form_ref"), "attachments": record["sources"]},
            "specialist_stages": (data.get("execution") or {}).get("stages", ()),
            "damage_model_at_processing": data.get("damage_model"),
            "telemetry": data.get("telemetry"),
            "domain_classification": data.get("domain_classification"),
            "advisor": data.get("advisor"),
            "review_history": record["reviews"],
        }

    def stats(self):
        rows = self.store.list_claims()
        costs = {key: row["median_cli_seconds"] / 3600 * self.hourly_cost
                 for key, row in (self.evaluation or {}).get("suites", {}).items()} if self.hourly_cost is not None else {}
        from .worker import WorkerLimits
        from .yolo import MODEL_LIMITS

        limits = MODEL_LIMITS if self.detector is not None else WorkerLimits()
        return {"claims": rows, "evaluation": self.evaluation, "model": self.damage_model,
                "cost": {"hourly_eur": self.hourly_cost, "estimated_batch_eur": costs, "external_api_eur": 0},
                "resources": {"requested_inference_device": self.damage_model.get("device"),
                              "image_worker_memory_mib": limits.memory_bytes // (1024 ** 2),
                              "image_worker_deadline_seconds": limits.wall_seconds,
                              "audit_store_bytes": self.store.path.stat().st_size,
                              "arbiter_deadline_seconds": 5, "processing_workers": 1,
                              "specialist_workers_per_claim": self.specialist_workers}}

    def close(self):
        self.executor.shutdown()


class DemoHttpServer(ThreadingHTTPServer):
    def __init__(self, port, app):
        super().__init__(("127.0.0.1", port), DemoHandler)
        self.app = app
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"


class DemoHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, format, *args):
        pass

    def send_body(self, data, media_type, status=HTTPStatus.OK, *, attachment=None, source=False):
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if source else "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox" if source else
                         "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, value, status=HTTPStatus.OK, *, attachment=None):
        self.send_body(serialized(value).encode("utf-8"), "application/json; charset=utf-8", status,
                       attachment=attachment)

    def handle_error_response(self, message, status):
        self.send_json({"error": message}, status)

    def allowed(self):
        if self.headers.get_all("Host") != [self.server.host]:
            self.handle_error_response("Use the local VeriClaim address.", HTTPStatus.FORBIDDEN)
            return False
        return True

    def claim_path(self, path):
        parts = path.strip("/").split("/")
        if len(parts) >= 3 and parts[:2] == ["api", "claims"] and CASE_KEY.fullmatch(parts[2]):
            return parts[2], parts[3:]
        raise KeyError("path")

    def do_GET(self):
        if not self.allowed():
            return
        assets = {"/": ("index.html", "text/html"), "/app.css": ("app.css", "text/css"),
                  "/app.js": ("app.js", "text/javascript")}
        try:
            url = urlsplit(self.path)
            if url.scheme or url.netloc:
                raise ValueError("Expected a local URL path.")
            path, app = url.path, self.server.app
            if path in assets:
                name, media = assets[path]
                self.send_body((WEB / name).read_bytes(), media + "; charset=utf-8")
            elif path == "/api/info":
                self.send_json(app.info())
            elif path == "/api/dashboard":
                self.send_json(app.stats())
            else:
                key, route = self.claim_path(path)
                if not route:
                    self.send_json(app.detail(key))
                elif route == ["report"]:
                    self.send_json(app.audit_report(key), attachment="vericlaim-decision.json")
                elif len(route) == 2 and route[0] == "letter" and route[1] in {"en", "fr"}:
                    if find_spec("reportlab") is None:
                        self.handle_error_response("Install the optional letters dependency.", HTTPStatus.SERVICE_UNAVAILABLE)
                        return
                    self.send_body(settlement_pdf(app.audit_report(key), route[1]), "application/pdf",
                                   attachment=f"vericlaim-draft-{route[1]}.pdf", source=True)
                elif len(route) == 2 and route[0] == "sources" and re.fullmatch(r"[0-9]{1,2}", route[1]):
                    data, media = app.original_source(key, int(route[1]))
                    suffix = {"application/pdf": "pdf", "text/plain": "txt", "image/png": "png",
                              "image/jpeg": "jpg", "image/svg+xml": "svg", "audio/wav": "wav"}[media]
                    download = "download" in parse_qs(url.query)
                    self.send_body(data, media, attachment=f"source.{suffix}" if download else None, source=True)
                else:
                    raise KeyError("route")
        except (KeyError, FileNotFoundError):
            self.handle_error_response("This claim, report or source is unavailable.", HTTPStatus.NOT_FOUND)
        except (OSError, ValueError):
            self.handle_error_response("The source could not be safely verified.", HTTPStatus.CONFLICT)

    def request_json(self):
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length") or []) != 1:
            raise ValueError("Provide a single bounded request body.")
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,9}", length) or int(length) < 1:
            raise ValueError("Invalid request length.")
        if int(length) > MAX_BODY:
            raise OverflowError("The request exceeds the local upload limit.")
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Use a JSON request.")
        return json.loads(self.rfile.read(int(length)).decode("utf-8"), object_pairs_hook=unique_members,
                          parse_constant=reject_constant)

    def do_POST(self):
        if not self.allowed():
            return
        if (self.headers.get("Origin") != self.server.origin or not secrets.compare_digest(
            self.headers.get("X-VeriClaim-Token", "").encode("latin-1"), self.server.app.token.encode("ascii")
        )):
            self.handle_error_response("The local request origin or session token is invalid.", HTTPStatus.FORBIDDEN)
            return
        app = self.server.app
        try:
            if self.path == "/api/claims":
                key = app.submit(self.request_json())
                self.send_json({"id": key, "phase": "queued"}, HTTPStatus.ACCEPTED)
                return
            key, route = self.claim_path(self.path)
            if route != ["reviews"]:
                raise KeyError("route")
            payload = self.request_json()
            if type(payload) is not dict or set(payload) != {"outcome", "justification"}:
                raise ValueError("Provide an outcome and written justification.")
            app.store.save_review(key, payload["outcome"], payload["justification"])
            self.send_json(app.detail(key), HTTPStatus.CREATED)
        except OverflowError as error:
            status = HTTPStatus.TOO_MANY_REQUESTS if "queue" in str(error) else HTTPStatus.REQUEST_ENTITY_TOO_LARGE
            self.handle_error_response(str(error), status)
        except (ValueError, RecursionError, TypeError):
            self.handle_error_response("The claim or review payload is invalid. Check the fields and attachment limits.",
                                       HTTPStatus.BAD_REQUEST)
        except KeyError:
            self.handle_error_response("This claim or review endpoint does not exist.", HTTPStatus.NOT_FOUND)
        except OSError:
            self.handle_error_response("The local request could not be saved or read.", HTTPStatus.SERVICE_UNAVAILABLE)


def main():
    parser = argparse.ArgumentParser(description="Run the loopback-only VeriClaim demonstration.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--state", type=Path, default=Path(".vericlaim-demo"))
    parser.add_argument("--evaluation", type=Path, default=WEB / "evaluation.json")
    parser.add_argument("--model-manifest", type=Path)
    parser.add_argument("--model-sha256")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--ocr", action="store_true")
    parser.add_argument("--ocr-language", default="eng")
    parser.add_argument("--audio-model", type=Path)
    parser.add_argument("--core", action="store_true", help="Ignore the saved local model configuration.")
    parser.add_argument("--domain-model", type=Path)
    parser.add_argument("--advisor-gguf", type=Path)
    parser.add_argument("--compute-eur-hour", type=float)
    parser.add_argument("--specialist-workers", type=int, choices=range(1, MAX_SPECIALIST_WORKERS + 1), default=2)
    args = parser.parse_args()
    model_settings = {}
    if not args.core:
        app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config")
        try:
            model_settings = local_model_settings(app_data / "VeriClaim" / "models.json")
        except (OSError, ValueError, RecursionError):
            parser.error("Local VeriClaim models.json is invalid. Correct it or use --core.")
    if args.model_manifest is not None or args.model_sha256 is not None:
        model_settings.update(model_manifest=args.model_manifest, model_sha256=args.model_sha256)
    if args.audio_model is not None:
        model_settings.update(audio_model=args.audio_model, audio_sha256=None)
    app = LocalDemo(args.state, device=args.device,
                    ocr=local_ocr(args.ocr_language) if args.ocr else None, evaluation=args.evaluation,
                    hourly_cost=args.compute_eur_hour, specialist_workers=args.specialist_workers,
                    domain_model=args.domain_model, advisor=args.advisor_gguf, **model_settings)
    try:
        app.seed_official()
        with DemoHttpServer(args.port, app) as server:
            print(f"VeriClaim available at {server.origin}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()


if __name__ == "__main__":
    main()
