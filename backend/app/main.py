"""FastAPI application."""
import time
import uuid
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import documents, evaluation, research, system
from app.core.config import settings
from app.core.errors import AppError, IngestionError, ModelUnavailable
from app.core.logging import get_logger
from app.services.lifecycle import running_app

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    async with running_app():
        yield


app = FastAPI(title=settings.app_name, version="2.0.0", lifespan=lifespan,
              description="Plans research, retrieves from files, SQL and the web, grades evidence, retries weak "
                          "searches, and returns answers whose claims are checked against their citations. "
                          "All models run locally.")
ORIGINS = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["GET", "POST", "DELETE"],
                   allow_headers=["Content-Type"])
app.add_middleware(TrustedHostMiddleware,
                   allowed_hosts=[h.strip() for h in settings.allowed_hosts.split(",") if h.strip()])


@app.middleware("http")
async def reject_cross_site_writes(request: Request, call_next):
    """There is no login, so another web site open in the same browser must not be able to change anything."""
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin not in ORIGINS \
            and urlsplit(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Requests from other web sites are not allowed."}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id, started = uuid.uuid4().hex[:12], time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    logger.info("request", extra={"request_id": request_id, "method": request.method, "path": request.url.path,
                                  "status": response.status_code,
                                  "ms": int((time.perf_counter() - started) * 1000)})
    return response


@app.exception_handler(AppError)
async def handle_app_error(_request: Request, exc: AppError):
    status = 503 if isinstance(exc, ModelUnavailable) else 422 if isinstance(exc, IngestionError) else 409
    return JSONResponse({"detail": str(exc)}, status_code=status)


for module in (research, documents, evaluation, system):
    app.include_router(module.router)


if (settings.frontend_dist / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=settings.frontend_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def web_app(path: str):
        """Serve the built web app. Unknown paths return index.html because routing happens in the browser."""
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if path == "favicon.svg":
            return FileResponse(settings.frontend_dist / path)
        return FileResponse(settings.frontend_dist / "index.html", headers={"Cache-Control": "no-cache"})
