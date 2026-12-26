"""Observability helpers wrapping Langfuse with graceful no-op fallback."""

from __future__ import annotations

import functools
import logging
import os
import time
import uuid
from typing import Any, Callable, Dict, Optional, TypeVar

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])

_langfuse_client: Any = None
_langfuse_observe: Optional[Callable[..., Any]] = None

try:
    from langfuse import Langfuse
    from langfuse.decorators import langfuse_context, observe

    _langfuse_observe = observe
    _HAS_LANGFUSE = True
except Exception:
    Langfuse = None
    langfuse_context = None
    _HAS_LANGFUSE = False


def get_langfuse_client() -> Any:
    """Return a configured Langfuse client if credentials are set, else None."""
    global _langfuse_client
    if not _HAS_LANGFUSE:
        return None
    if _langfuse_client is not None:
        return _langfuse_client

    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "")
    if not public_key or not secret_key:
        return None

    host = os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com")
    _langfuse_client = Langfuse(public_key=public_key, secret_key=secret_key, host=host)
    return _langfuse_client


def new_trace_id() -> str:
    """Generate a correlation trace ID."""
    return str(uuid.uuid4())


def trace_node(name: str, tags: Optional[Dict[str, Any]] = None) -> Callable[[F], F]:
    """Decorator that instruments a function with Langfuse @observe when available."""

    def decorator(func: F) -> F:
        if _HAS_LANGFUSE and _langfuse_observe is not None and os.getenv("LANGFUSE_PUBLIC_KEY"):
            observed = _langfuse_observe(name=name)(func)

            @functools.wraps(func)
            def wrapped(*args: Any, **kwargs: Any) -> Any:
                start = time.perf_counter()
                try:
                    if langfuse_context is not None and tags:
                        langfuse_context.update_current_observation(metadata=tags)
                    return observed(*args, **kwargs)
                finally:
                    elapsed_ms = (time.perf_counter() - start) * 1000.0
                    logger.debug("trace_node=%s elapsed_ms=%.2f", name, elapsed_ms)

            return wrapped  # type: ignore[return-value]

        @functools.wraps(func)
        def fallback_wrapped(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            try:
                return func(*args, **kwargs)
            finally:
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                logger.debug("trace_node=%s elapsed_ms=%.2f (local)", name, elapsed_ms)

        return fallback_wrapped  # type: ignore[return-value]

    return decorator


def record_trace_event(
    trace_id: str,
    name: str,
    *,
    environment: str = "development",
    model_id: str = "unknown",
    latency_ms: float = 0.0,
    token_usage: Optional[Dict[str, int]] = None,
    status: str = "ok",
    input_data: Any = None,
    output_data: Any = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Emit a tagged trace event to Langfuse if configured, else log locally."""
    payload = {
        "trace_id": trace_id,
        "name": name,
        "environment": environment,
        "model_id": model_id,
        "latency_ms": round(latency_ms, 2),
        "token_usage": token_usage or {},
        "status": status,
        **(metadata or {}),
    }
    client = get_langfuse_client()
    if client is not None:
        try:
            trace = client.trace(
                id=trace_id,
                name=name,
                input=input_data,
                output=output_data,
                tags=[environment, model_id, status],
                metadata=payload,
            )
            if token_usage:
                trace.generation(
                    name=f"{name}.generation",
                    model=model_id,
                    input=input_data,
                    output=output_data,
                    usage=token_usage,
                )
            client.flush()
            return
        except Exception as exc:
            logger.warning("Failed to flush Langfuse trace: %s", exc)

    logger.info("observability_trace=%s", payload)
