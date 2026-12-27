"""FastAPI entrypoint for PaisaWapas backend."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path
import shutil
import tempfile
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.api.audit import router as audit_router
from backend.api.rate_limit import SlidingWindowRateLimiter
from backend.api.voice import router as voice_router
from backend.config import get_settings
from backend.db.catalog import seed_jan_aushadhi_catalog
from backend.db.sqlite import check_db_ready, init_db, purge_expired_sessions
from backend.sarvam.adapters.doc_ai_adapter import SarvamDocumentAIAdapter
from backend.sarvam.adapters.llm_adapter import SarvamLLMAdapter
from backend.sarvam.adapters.prism_adapter import SarvamPrismAdapter
from backend.sarvam.adapters.stt_adapter import SarvamSTTAdapter
from backend.sarvam.adapters.tts_adapter import SarvamTTSAdapter

logger = logging.getLogger("paisawapas")

TEMP_DIR_PREFIX = "paisawapas_"


def sweep_stale_temp_dirs() -> int:
    """Remove leftover temporary directories from interrupted requests."""
    removed = 0
    tmp_root = Path(tempfile.gettempdir())
    for entry in tmp_root.glob(f"{TEMP_DIR_PREFIX}*"):
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
            removed += 1
    return removed


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize SQLite schema, purge expired sessions, and sweep temp artifacts."""
    settings = get_settings()
    sweep_stale_temp_dirs()
    await init_db(settings.database_path)
    await seed_jan_aushadhi_catalog(settings.database_path)
    await purge_expired_sessions(settings.database_path)
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title="PaisaWapas API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.doc_ai_adapter = SarvamDocumentAIAdapter(
        api_key=settings.sarvam_api_key,
        pricing_table_version=settings.pricing_table_version,
    )
    app.state.prism_adapter = SarvamPrismAdapter(
        api_key=settings.sarvam_api_key,
        high_threshold=settings.prism_high_threshold,
        mid_threshold=settings.prism_mid_threshold,
        pricing_table_version=settings.pricing_table_version,
    )
    app.state.llm_adapter = SarvamLLMAdapter(
        api_key=settings.sarvam_api_key,
        pricing_table_version=settings.pricing_table_version,
    )
    app.state.stt_adapter = SarvamSTTAdapter(
        api_key=settings.sarvam_api_key,
        pricing_table_version=settings.pricing_table_version,
    )
    app.state.tts_adapter = SarvamTTSAdapter(
        api_key=settings.sarvam_api_key,
        pricing_table_version=settings.pricing_table_version,
    )
    app.state.rate_limiter = SlidingWindowRateLimiter(
        max_requests=settings.rate_limit_per_minute,
        window_seconds=60,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.get_allowed_origins_list(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "X-Request-ID"],
    )

    @app.middleware("http")
    async def attach_request_id(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
        detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error_code": detail.get("error_code", f"http_{exc.status_code}"),
                "message": detail.get("message", "Request failed."),
                "request_id": request_id,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, _exc: RequestValidationError):
        request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
        return JSONResponse(
            status_code=422,
            content={
                "error_code": "validation_error",
                "message": "Invalid request parameters.",
                "request_id": request_id,
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
        logger.error("Unhandled error [%s]: %s", request_id, type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={
                "error_code": "internal_error",
                "message": "An unexpected error occurred.",
                "request_id": request_id,
            },
        )

    @app.get("/health")
    async def health():
        """Fast liveness check without external calls."""
        return {"status": "ok"}

    @app.get("/health/ready")
    async def health_ready():
        """Readiness check verifying SQLite tables and non-billable config presence."""
        current_settings = get_settings()
        db_ok, missing_tables = await check_db_ready(current_settings.database_path)
        key_configured = current_settings.has_sarvam_api_key()
        payload = {
            "status": "ready" if db_ok else "not_ready",
            "database_ready": db_ok,
            "missing_tables": missing_tables,
            "sarvam_api_key_configured": key_configured,
            "rule_bundle_version": current_settings.rule_bundle_version,
        }
        return JSONResponse(status_code=200 if db_ok else 503, content=payload)

    app.include_router(audit_router)
    app.include_router(voice_router)
    return app


app = create_app()
