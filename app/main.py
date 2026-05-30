import time
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError

from app.core.config import settings
from app.core.logging import setup_logging, logger, trace_id_var
from app.routers import health, events, stores, dashboard

# Setup logging immediately
setup_logging(log_level=settings.LOG_LEVEL, env=settings.ENV)

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle events management (startup / shutdown actions)."""
    logger.info("application_startup_triggered", env=settings.ENV, log_level=settings.LOG_LEVEL)
    yield
    logger.info("application_shutdown_triggered")

app = FastAPI(
    title="Apex Retail Store Intelligence API",
    version="1.0.0",
    description="Production-grade store tracking intelligence and conversion analytics system.",
    lifespan=lifespan
)

# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def trace_and_log_middleware(request: Request, call_next):
    """HTTP middleware setting request-scoped trace_id and logging timing analytics."""
    # Obtain or generate trace ID
    trace_id = request.headers.get("X-Trace-ID") or str(uuid.uuid4())
    token = trace_id_var.set(trace_id)
    
    start_time = time.perf_counter()
    
    # Process request
    try:
        response: Response = await call_next(request)
    except Exception as e:
        # Capture unhandled exceptions, log with trace, and return 500
        latency_ms = int((time.perf_counter() - start_time) * 1000)
        logger.error(
            "unhandled_exception",
            method=request.method,
            endpoint=request.url.path,
            latency_ms=latency_ms,
            error=str(e),
            status_code=500
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "internal_server_error",
                "message": "An unexpected error occurred. Please contact system support.",
                "trace_id": trace_id
            }
        )
    finally:
        latency_ms = int((time.perf_counter() - start_time) * 1000)
        
    # Log requests
    logger.info(
        "request_processed",
        method=request.method,
        endpoint=request.url.path,
        latency_ms=latency_ms,
        status_code=response.status_code
    )
    
    # Inject trace ID into response headers
    response.headers["X-Trace-ID"] = trace_id
    
    # Reset contextvar
    trace_id_var.reset(token)
    return response

# Custom Validation Error Handler to match requirements
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    trace_id = trace_id_var.get()
    logger.warn("request_validation_failed", errors=exc.errors())
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": exc.errors()}
    )

# Standard HTTP error handler for global graceful degradation
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    trace_id = trace_id_var.get()
    logger.error("global_exception_handler_caught", error=str(exc))
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "internal_server_error",
            "message": "An unexpected global system error occurred.",
            "trace_id": trace_id
        }
    )

# Include routers
app.include_router(health.router)
app.include_router(events.router)
app.include_router(stores.router)
app.include_router(dashboard.router)
