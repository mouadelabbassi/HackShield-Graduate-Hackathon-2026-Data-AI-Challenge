"""Optional loopback-only API for the local prototype."""

import argparse
import json
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import compare_digest

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from .demo import CASE_KEY, MAX_BODY, LocalDemo, reject_constant, unique_members
from .demo_store import serialized
from .letters import settlement_pdf


def create_app(state: Path, **options):
    @asynccontextmanager
    async def lifespan(app):
        demo = await run_in_threadpool(lambda: LocalDemo(state, **options))
        try:
            await run_in_threadpool(demo.seed_official)
            app.state.demo = demo
            yield
        finally:
            await run_in_threadpool(demo.close)

    app = FastAPI(title="VeriClaim local API", lifespan=lifespan)

    @app.middleware("http")
    async def local_requests(request, call_next):
        host = request.headers.get("host", "")
        if host.split(":")[0] != "127.0.0.1":
            return JSONResponse({"detail": "Use the loopback address."}, 403)
        if request.method == "POST":
            if (request.headers.get("origin") != "http://" + host or
                not compare_digest(request.headers.get("x-vericlaim-token", ""), request.app.state.demo.token)):
                return JSONResponse({"detail": "A local origin and session token are required."}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def detail(key):
        if not CASE_KEY.fullmatch(key):
            raise HTTPException(404, "Unknown claim.")
        try:
            return app.state.demo.detail(key)
        except KeyError as error:
            raise HTTPException(404, "Unknown claim.") from error

    async def payload(request):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415, "Use JSON.")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_BODY:
                raise HTTPException(413, "Request exceeds the limit.")
            data.extend(chunk)
        try:
            obj = json.loads(data, object_pairs_hook=unique_members, parse_constant=reject_constant)
            if type(obj) is not dict:
                raise ValueError("Expected an object.")
            return obj
        except (ValueError, RecursionError) as error:
            raise HTTPException(400, "Invalid JSON payload.") from error

    @app.get("/health")
    def health():
        return {"status": "ready"}

    @app.get("/session")
    def session():
        return app.state.demo.info()

    @app.get("/metrics")
    def metrics():
        stats = app.state.demo.stats()
        return {key: value for key, value in stats.items() if key != "claims"}

    @app.post("/claims", status_code=202, openapi_extra={"requestBody": {"required": True,
              "content": {"application/json": {"schema": {"type": "object", "required": ["claim", "files", "authorized_test_data"]}}}}})
    async def submit(request: Request):
        obj = await payload(request)
        try:
            key = await run_in_threadpool(app.state.demo.submit, obj)
        except (ValueError, TypeError, OSError) as error:
            raise HTTPException(400, "Claim validation failed.") from error
        except OverflowError as error:
            raise HTTPException(429, "The local queue is full.") from error
        return {"id": key, "phase": "queued"}

    @app.get("/claims/{key}")
    def claim_status(key: str):
        record = detail(key)
        return {field: record[field] for field in ("id", "claim_id", "phase", "error", "reviews")}

    @app.get("/claims/{key}/evidence")
    def evidence(key: str):
        return ((detail(key)["data"] or {}).get("analysis") or {}).get("validated_evidence_store")

    @app.get("/claims/{key}/decision")
    def decision(key: str):
        return (detail(key)["data"] or {}).get("decision")

    @app.get("/claims/{key}/fraud")
    def fraud(key: str):
        return (decision(key) or {}).get("fraud")

    @app.get("/claims/{key}/report")
    def report(key: str):
        detail(key)
        try:
            return Response(serialized(app.state.demo.audit_report(key)), media_type="application/json",
                            headers={"Content-Disposition": 'attachment; filename="vericlaim-decision.json"'})
        except KeyError as error:
            raise HTTPException(409, "Report unavailable.") from error

    @app.get("/claims/{key}/letter/{language}")
    def letter(key: str, language: str):
        detail(key)
        if language not in ("en", "fr"):
            raise HTTPException(404, "Language unavailable.")
        try:
            pdf = settlement_pdf(app.state.demo.audit_report(key), language)
        except ImportError as error:
            raise HTTPException(503, "Install the optional letters dependency.") from error
        except KeyError as error:
            raise HTTPException(409, "Report unavailable.") from error
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="vericlaim-draft-{language}.pdf"'})

    @app.post("/claims/{key}/reviews", status_code=201)
    async def review(key: str, request: Request):
        await run_in_threadpool(detail, key)
        obj = await payload(request)
        try:
            if set(obj) != {"outcome", "justification"}:
                raise ValueError("Expected an outcome and justification.")
            await run_in_threadpool(app.state.demo.store.save_review, key, obj["outcome"], obj["justification"])
        except (TypeError, ValueError) as error:
            raise HTTPException(400, "Invalid review.") from error
        return await run_in_threadpool(claim_status, key)

    return app


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    uvicorn.run(create_app(args.state), host="127.0.0.1", port=args.port, workers=1, proxy_headers=False)
