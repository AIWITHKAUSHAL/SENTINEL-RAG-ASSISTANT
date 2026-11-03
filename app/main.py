"""FastAPI entry point; external resources are created only at application startup."""

import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi import Path as PathParameter
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import Settings
from app.models import DependencyFailure, ExplainRequest, ExplainResponse, GroundingFailure
from app.service import ExplainService

ROOT = Path(__file__).resolve().parent.parent


def create_app(service=None, settings=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.settings = settings or Settings()
        app.state.service = service or ExplainService(app.state.settings)
        yield
        if service is None:
            app.state.service.close()

    app = FastAPI(title="SENTINEL · Fraud investigation API", version="1.0.0", lifespan=lifespan)

    def authenticate(request: Request, authorization: str | None = Header(default=None)):
        token = request.app.state.settings.api_token.get_secret_value()
        if token and not secrets.compare_digest(authorization or "", "Bearer " + token):
            raise HTTPException(status_code=401, detail="Valid bearer token required")

    @app.exception_handler(DependencyFailure)
    async def unavailable(request, exc):
        return JSONResponse(
            status_code=503,
            content={"detail": "Required dependency unavailable", "service": exc.service},
        )

    @app.exception_handler(GroundingFailure)
    async def ungrounded(request, exc):
        return JSONResponse(
            status_code=502,
            content={
                "detail": "LLM response failed evidence validation. Retry or investigate manually."
            },
        )

    @app.get("/health")
    def health():
        return {"status": "ok", "check": "liveness", "dependencies_checked": False}

    @app.post("/explain", response_model=ExplainResponse, dependencies=[Depends(authenticate)])
    def explain(body: ExplainRequest, request: Request):
        result = request.app.state.service.explain(body.transaction_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Transaction not found")
        return result

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(Path(__file__).parent / "static/index.html")

    @app.get("/examples", dependencies=[Depends(authenticate)], include_in_schema=False)
    def examples():
        path = ROOT / "outputs/transaction_evaluation.json"
        if not path.exists():
            return {"cases": []}
        return json.loads(path.read_text())

    @app.get(
        "/examples/{transaction_id}", dependencies=[Depends(authenticate)], include_in_schema=False
    )
    def example(transaction_id: str = PathParameter(pattern=r"^TX_\d{10}$")):
        validated = ExplainRequest(transaction_id=transaction_id)
        path = ROOT / f"outputs/explanations/{validated.transaction_id}.json"
        if not path.exists():
            raise HTTPException(404, "Saved example not found")
        return json.loads(path.read_text())

    @app.get("/retrieval-report", dependencies=[Depends(authenticate)], include_in_schema=False)
    def retrieval_report():
        path = ROOT / "outputs/retrieval_evaluation.json"
        if not path.exists():
            return {"questions": 0}
        report = json.loads(path.read_text())
        return {key: report[key] for key in ("questions", "hits", "hit_at_5", "executed_at")}

    app.mount(
        "/static",
        StaticFiles(directory=Path(__file__).parent / "static", check_dir=False),
        name="static",
    )
    return app


app = create_app()
