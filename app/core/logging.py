import contextvars
import logging
import sys
import structlog
from structlog.types import EventDict, WrappedLogger

# Context variables for request tracing
trace_id_var = contextvars.ContextVar("trace_id", default=None)
store_id_var = contextvars.ContextVar("store_id", default=None)

def inject_context_vars(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """Processor to inject request-scoped context variables into log entries."""
    trace_id = trace_id_var.get()
    if trace_id:
        event_dict["trace_id"] = trace_id
    
    store_id = store_id_var.get()
    if store_id:
        event_dict["store_id"] = store_id
        
    return event_dict

def setup_logging(log_level: str = "INFO", env: str = "production") -> None:
    """Configures structured logging with structlog and python-json-logger."""
    
    # Common processors for structlog configuration
    processors = [
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        inject_context_vars,
        structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
    ]

    structlog.configure(
        processors=processors,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Setup the ProcessorFormatter
    # It takes care of final serialization (JSON in production, Console in development)
    # This prevents double-serialization of logs!
    formatter = structlog.stdlib.ProcessorFormatter(
        processor=structlog.processors.JSONRenderer() if env == "production" else structlog.dev.ConsoleRenderer(colors=True),
        foreign_pre_chain=[
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            inject_context_vars,
        ]
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    
    root_logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))
    
    # Disable duplicate logs from standard uvicorn loggers so only structlog handles them
    for uvicorn_logger_name in ["uvicorn.access", "uvicorn", "uvicorn.error"]:
        u_logger = logging.getLogger(uvicorn_logger_name)
        u_logger.handlers = []
        u_logger.propagate = True

# Expose a default logger
logger = structlog.get_logger("apex_retail")
