# Production Readiness Implementation Plan

**Version:** 1.0
**Date:** 2025-01-XX
**Status:** Planning Phase
**Objective:** Transform Cognix from MVP to production-ready AI code generation platform

---

## Executive Summary

This document outlines the comprehensive plan to make Cognix production-ready, covering 11 critical system areas that separate MVPs from scalable, reliable platforms like Lovable.

### Current State

**What we have:**
- ✅ Working agent architecture (being redesigned)
- ✅ Memory system (hybrid Mem0 approach)
- ✅ Docker-based builds
- ✅ GitHub integration
- ✅ Basic database operations

**Critical gaps:**
- ❌ No observability/monitoring
- ❌ No rate limiting or abuse prevention
- ❌ Minimal error handling
- ❌ No comprehensive testing
- ❌ Security vulnerabilities
- ❌ No cost controls
- ❌ No analytics/learning

### Expected Outcomes

**After implementation:**
- 99.9% uptime
- Cost per user request reduced by 40%
- Average latency reduced by 60%
- Security vulnerabilities eliminated
- Full observability and debugging capabilities
- Automated testing coverage >80%
- Graceful handling of all failure modes

### Implementation Timeline

**Total: 10-12 weeks** (can be parallelized with 3-4 engineers)

- **Weeks 1-2**: Observability + Error Handling (Tier 1)
- **Weeks 3-4**: Rate Limiting + Security (Tier 1)
- **Weeks 5-6**: Testing + Cost Optimization (Tier 2)
- **Weeks 7-8**: Performance + Data Persistence (Tier 2)
- **Weeks 9-10**: UX + Analytics (Tier 3)
- **Weeks 11-12**: Preview Infrastructure + Polish (Tier 3)

---

## Table of Contents

1. [Observability & Monitoring](#1-observability--monitoring)
2. [Rate Limiting & Abuse Prevention](#2-rate-limiting--abuse-prevention)
3. [Error Handling & Recovery](#3-error-handling--recovery)
4. [Testing & Quality Assurance](#4-testing--quality-assurance)
5. [Security & Sandboxing](#5-security--sandboxing)
6. [Scalability & Performance](#6-scalability--performance)
7. [User Experience & Communication](#7-user-experience--communication)
8. [Data Persistence & Backup](#8-data-persistence--backup)
9. [Cost Optimization](#9-cost-optimization)
10. [Preview & Deployment Infrastructure](#10-preview--deployment-infrastructure)
11. [Analytics & Learning](#11-analytics--learning)
12. [Implementation Roadmap](#12-implementation-roadmap)

---

## 1. Observability & Monitoring

### Current State

**What exists:**
- Basic print statements scattered throughout code
- No centralized logging
- No metrics collection
- No error aggregation
- No performance monitoring

**Example of current approach:**
```python
# From repo_manager.py:1129
print("[run_docker_command]: Exit code:", exit_code)
print("[run_docker_command]: Logs: ",logs)
```

### Problems

1. **Cannot debug production issues** - Logs are local, not aggregated
2. **No performance visibility** - Don't know which operations are slow
3. **No cost tracking** - Can't see LLM token usage per user
4. **No alerting** - Won't know if system is failing
5. **Cannot trace requests** - Multi-step operations have no correlation

### Solution Architecture

```
┌─────────────────────────────────────────────────────────┐
│                 OBSERVABILITY STACK                      │
├─────────────────────────────────────────────────────────┤
│                                                          │
│  1. STRUCTURED LOGGING                                   │
│     └─> Loguru/structlog → JSON logs → Elasticsearch    │
│         - Request ID tracing                             │
│         - Contextual metadata                            │
│         - Log levels (DEBUG, INFO, WARN, ERROR)          │
│                                                          │
│  2. METRICS COLLECTION                                   │
│     └─> Prometheus/OpenTelemetry                         │
│         - Agent execution time                           │
│         - LLM token usage                                │
│         - Tool call frequency                            │
│         - Build success/failure rates                    │
│                                                          │
│  3. DISTRIBUTED TRACING                                  │
│     └─> OpenTelemetry → Jaeger/Tempo                     │
│         - End-to-end request traces                      │
│         - Service dependency mapping                     │
│         - Latency breakdowns                             │
│                                                          │
│  4. ERROR TRACKING                                       │
│     └─> Sentry                                          │
│         - Exception aggregation                          │
│         - Stack traces + context                         │
│         - User impact assessment                         │
│                                                          │
│  5. DASHBOARDS                                           │
│     └─> Grafana                                         │
│         - Real-time system health                        │
│         - Agent performance metrics                      │
│         - Cost tracking                                  │
│         - Custom alerts                                  │
│                                                          │
└─────────────────────────────────────────────────────────┘
```

### Implementation Details

#### 1.1 Structured Logging

**File:** `app/observability/logging.py`

```python
"""
Structured logging system for Cognix.

Provides contextual, searchable logs with request tracing.
"""

from datetime import datetime
import json
import sys
from typing import Any, Dict, Optional
from contextvars import ContextVar
import structlog
from structlog.processors import JSONRenderer
from structlog.stdlib import BoundLogger

# Context variables for request tracing
request_id_var: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
user_id_var: ContextVar[Optional[str]] = ContextVar("user_id", default=None)
project_id_var: ContextVar[Optional[str]] = ContextVar("project_id", default=None)
thread_id_var: ContextVar[Optional[str]] = ContextVar("thread_id", default=None)


def add_request_context(logger, method_name, event_dict):
    """Add request context to every log entry"""
    event_dict["request_id"] = request_id_var.get()
    event_dict["user_id"] = user_id_var.get()
    event_dict["project_id"] = project_id_var.get()
    event_dict["thread_id"] = thread_id_var.get()
    event_dict["timestamp"] = datetime.utcnow().isoformat()
    return event_dict


def configure_logging():
    """Configure structured logging for production"""

    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            add_request_context,
            structlog.processors.UnicodeDecoder(),
            JSONRenderer()  # Output as JSON for log aggregation
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> BoundLogger:
    """Get a structured logger"""
    return structlog.get_logger(name)


class RequestContext:
    """Context manager for request-scoped logging context"""

    def __init__(
        self,
        request_id: str,
        user_id: Optional[str] = None,
        project_id: Optional[str] = None,
        thread_id: Optional[str] = None
    ):
        self.request_id = request_id
        self.user_id = user_id
        self.project_id = project_id
        self.thread_id = thread_id

        self.tokens = {}

    def __enter__(self):
        self.tokens["request_id"] = request_id_var.set(self.request_id)
        if self.user_id:
            self.tokens["user_id"] = user_id_var.set(self.user_id)
        if self.project_id:
            self.tokens["project_id"] = project_id_var.set(self.project_id)
        if self.thread_id:
            self.tokens["thread_id"] = thread_id_var.set(self.thread_id)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        for token in self.tokens.values():
            if token:
                token.reset()


# Example usage in API endpoint
"""
from app.observability.logging import get_logger, RequestContext
import uuid

logger = get_logger(__name__)

@router.post("/stream")
async def stream_builder_agent(request: BuilderAgentRequest):
    request_id = str(uuid.uuid4())

    with RequestContext(
        request_id=request_id,
        user_id=str(request.user_id),
        project_id=str(request.project_id),
        thread_id=request.thread_id
    ):
        logger.info(
            "agent_request_started",
            message_length=len(request.message),
            use_planner=request.use_planner
        )

        try:
            result = await process_request(request)

            logger.info(
                "agent_request_completed",
                duration_ms=123,
                tokens_used=4567
            )

            return result

        except Exception as e:
            logger.error(
                "agent_request_failed",
                error=str(e),
                error_type=type(e).__name__
            )
            raise

# All logs will automatically include:
# {
#   "event": "agent_request_started",
#   "request_id": "550e8400-e29b-41d4-a716-446655440000",
#   "user_id": "user-123",
#   "project_id": "proj-456",
#   "thread_id": "thread-789",
#   "timestamp": "2025-01-15T10:30:00.000Z",
#   "message_length": 42,
#   "use_planner": false
# }
"""
```

#### 1.2 Metrics Collection

**File:** `app/observability/metrics.py`

```python
"""
Metrics collection system using Prometheus.

Tracks performance, usage, and business metrics.
"""

from prometheus_client import (
    Counter,
    Histogram,
    Gauge,
    Summary,
    CollectorRegistry,
    generate_latest,
    CONTENT_TYPE_LATEST
)
from typing import Optional
import time
from contextlib import contextmanager

# Create custom registry (or use default)
registry = CollectorRegistry()

# ============================================================================
# AGENT METRICS
# ============================================================================

# Request counters
agent_requests_total = Counter(
    "agent_requests_total",
    "Total agent requests",
    ["request_type", "status"],  # simple_edit, feature, prd | success, failure
    registry=registry
)

agent_request_duration = Histogram(
    "agent_request_duration_seconds",
    "Agent request duration in seconds",
    ["request_type"],
    buckets=[1, 5, 10, 30, 60, 120, 300, 600],  # 1s to 10min
    registry=registry
)

# LLM metrics
llm_tokens_total = Counter(
    "llm_tokens_total",
    "Total LLM tokens used",
    ["model", "token_type"],  # model name | input, output
    registry=registry
)

llm_requests_total = Counter(
    "llm_requests_total",
    "Total LLM API requests",
    ["model", "status"],  # success, rate_limit, error
    registry=registry
)

llm_cost_dollars = Counter(
    "llm_cost_dollars_total",
    "Total LLM cost in USD",
    ["model"],
    registry=registry
)

# Tool metrics
tool_calls_total = Counter(
    "tool_calls_total",
    "Total tool invocations",
    ["tool_name", "status"],  # read_file, create_file, etc | success, error
    registry=registry
)

tool_duration = Histogram(
    "tool_duration_seconds",
    "Tool execution duration",
    ["tool_name"],
    buckets=[0.1, 0.5, 1, 2, 5, 10, 30],
    registry=registry
)

# Build metrics
builds_total = Counter(
    "builds_total",
    "Total build attempts",
    ["status"],  # success, failure, timeout
    registry=registry
)

build_duration = Histogram(
    "build_duration_seconds",
    "Build duration",
    buckets=[10, 30, 60, 120, 180, 240, 300],
    registry=registry
)

# ============================================================================
# SYSTEM METRICS
# ============================================================================

active_agent_sessions = Gauge(
    "active_agent_sessions",
    "Currently active agent sessions",
    registry=registry
)

memory_cache_hits = Counter(
    "memory_cache_hits_total",
    "Memory cache hits",
    ["cache_type"],  # mem0, file_cache, checkpoint
    registry=registry
)

memory_cache_misses = Counter(
    "memory_cache_misses_total",
    "Memory cache misses",
    ["cache_type"],
    registry=registry
)

# ============================================================================
# BUSINESS METRICS
# ============================================================================

daily_active_users = Gauge(
    "daily_active_users",
    "Daily active users count",
    registry=registry
)

projects_created_total = Counter(
    "projects_created_total",
    "Total projects created",
    registry=registry
)

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

@contextmanager
def track_agent_request(request_type: str):
    """Context manager to track agent request metrics"""
    start_time = time.time()
    active_agent_sessions.inc()

    status = "success"
    try:
        yield
    except Exception:
        status = "failure"
        raise
    finally:
        duration = time.time() - start_time
        agent_requests_total.labels(request_type=request_type, status=status).inc()
        agent_request_duration.labels(request_type=request_type).observe(duration)
        active_agent_sessions.dec()


@contextmanager
def track_tool_call(tool_name: str):
    """Context manager to track tool call metrics"""
    start_time = time.time()
    status = "success"

    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        duration = time.time() - start_time
        tool_calls_total.labels(tool_name=tool_name, status=status).inc()
        tool_duration.labels(tool_name=tool_name).observe(duration)


def track_llm_usage(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cost_usd: float,
    success: bool = True
):
    """Track LLM usage and cost"""
    llm_tokens_total.labels(model=model, token_type="input").inc(input_tokens)
    llm_tokens_total.labels(model=model, token_type="output").inc(output_tokens)
    llm_cost_dollars.labels(model=model).inc(cost_usd)

    status = "success" if success else "error"
    llm_requests_total.labels(model=model, status=status).inc()


def track_build(duration_seconds: float, success: bool):
    """Track build metrics"""
    status = "success" if success else "failure"
    builds_total.labels(status=status).inc()
    build_duration.observe(duration_seconds)


# ============================================================================
# PROMETHEUS ENDPOINT
# ============================================================================

def get_metrics() -> tuple[bytes, str]:
    """Get Prometheus metrics for /metrics endpoint"""
    return generate_latest(registry), CONTENT_TYPE_LATEST


# Example usage in FastAPI
"""
from fastapi import Response
from app.observability.metrics import get_metrics, track_agent_request

@app.get("/metrics")
async def metrics():
    data, content_type = get_metrics()
    return Response(content=data, media_type=content_type)

@router.post("/stream")
async def stream_builder_agent(request: BuilderAgentRequest):
    with track_agent_request(request_type=request.request_type):
        # Process request
        result = await process(request)
        return result
"""
```

#### 1.3 Distributed Tracing

**File:** `app/observability/tracing.py`

```python
"""
Distributed tracing using OpenTelemetry.

Traces requests across services and provides detailed latency breakdown.
"""

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.trace import Status, StatusCode
from typing import Optional, Dict, Any
from contextlib import contextmanager
import os

def configure_tracing(service_name: str = "cognix-ai-server"):
    """Configure OpenTelemetry tracing"""

    # Create resource with service name
    resource = Resource.create({
        "service.name": service_name,
        "service.version": os.getenv("APP_VERSION", "1.0.0"),
        "deployment.environment": os.getenv("ENVIRONMENT", "development")
    })

    # Create tracer provider
    provider = TracerProvider(resource=resource)

    # Configure OTLP exporter (sends to Jaeger/Tempo)
    otlp_exporter = OTLPSpanExporter(
        endpoint=os.getenv("OTLP_ENDPOINT", "http://localhost:4317"),
        insecure=True
    )

    # Add span processor
    provider.add_span_processor(BatchSpanProcessor(otlp_exporter))

    # Set global tracer provider
    trace.set_tracer_provider(provider)

    # Auto-instrument FastAPI and httpx
    # FastAPIInstrumentor.instrument()  # Uncomment when FastAPI app is available
    HTTPXClientInstrumentor().instrument()

    return trace.get_tracer(__name__)


# Get tracer instance
tracer = trace.get_tracer(__name__)


@contextmanager
def trace_operation(
    operation_name: str,
    attributes: Optional[Dict[str, Any]] = None
):
    """
    Context manager for tracing operations.

    Usage:
        with trace_operation("load_memory", {"user_id": user_id}):
            memory = await load_memory(user_id)
    """
    with tracer.start_as_current_span(operation_name) as span:
        if attributes:
            for key, value in attributes.items():
                span.set_attribute(key, str(value))

        try:
            yield span
        except Exception as e:
            span.set_status(Status(StatusCode.ERROR, str(e)))
            span.record_exception(e)
            raise


def add_span_attributes(**kwargs):
    """Add attributes to current span"""
    current_span = trace.get_current_span()
    if current_span:
        for key, value in kwargs.items():
            current_span.set_attribute(key, str(value))


# Example usage
"""
from app.observability.tracing import trace_operation, add_span_attributes

async def process_agent_request(request: BuilderAgentRequest):
    # Top-level span
    with trace_operation(
        "agent_request",
        {
            "user_id": str(request.user_id),
            "project_id": str(request.project_id),
            "request_type": request.request_type
        }
    ):
        # Load memory (creates child span)
        with trace_operation("load_memory"):
            memory = await load_memory(request.user_id, request.project_id)
            add_span_attributes(
                memory_source=memory.source,
                load_duration_ms=memory.load_duration_ms
            )

        # Execute agent (creates child span)
        with trace_operation("execute_agent"):
            result = await agent.run(request.message)
            add_span_attributes(
                tokens_used=result.tokens,
                tasks_completed=len(result.tasks)
            )

        # Build project (creates child span)
        with trace_operation("build_project"):
            build_result = await build(request.project_id)
            add_span_attributes(
                build_success=build_result.success,
                build_duration_s=build_result.duration
            )

        return result

# Trace will show:
# agent_request (total: 45s)
#   ├─ load_memory (1.2s)
#   ├─ execute_agent (30s)
#   │   ├─ llm_call (5s)
#   │   ├─ tool_read_file (0.5s)
#   │   ├─ tool_create_file (0.3s)
#   │   └─ llm_call (4s)
#   └─ build_project (13.8s)
#       ├─ npm_install (8s)
#       └─ npm_build (5.8s)
"""
```

#### 1.4 Error Tracking with Sentry

**File:** `app/observability/error_tracking.py`

```python
"""
Error tracking and aggregation using Sentry.

Provides context-rich error reports with user impact assessment.
"""

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.asyncio import AsyncioIntegration
from typing import Optional, Dict, Any
import os

def configure_sentry():
    """Configure Sentry error tracking"""

    sentry_sdk.init(
        dsn=os.getenv("SENTRY_DSN"),
        environment=os.getenv("ENVIRONMENT", "development"),

        # Performance monitoring
        traces_sample_rate=0.1,  # 10% of transactions
        profiles_sample_rate=0.1,  # 10% of transactions

        # Integrations
        integrations=[
            FastApiIntegration(),
            AsyncioIntegration(),
        ],

        # Release tracking
        release=os.getenv("APP_VERSION", "1.0.0"),

        # Attach stack locals for debugging
        attach_stacktrace=True,

        # Custom event processor
        before_send=before_send_handler,
    )


def before_send_handler(event, hint):
    """
    Process events before sending to Sentry.

    Add custom context, filter sensitive data, etc.
    """
    # Don't send events for specific exceptions
    if "exc_info" in hint:
        exc_type, exc_value, tb = hint["exc_info"]
        if isinstance(exc_value, UserCancelledException):
            # User cancelled request, not an error
            return None

    # Add custom tags
    event.setdefault("tags", {})
    event["tags"]["agent_version"] = "v2.0"

    return event


def capture_agent_error(
    error: Exception,
    user_id: Optional[str] = None,
    project_id: Optional[str] = None,
    thread_id: Optional[str] = None,
    extra_context: Optional[Dict[str, Any]] = None
):
    """
    Capture agent-specific errors with rich context.

    Usage:
        try:
            result = await agent.run(message)
        except Exception as e:
            capture_agent_error(
                error=e,
                user_id=str(user_id),
                project_id=str(project_id),
                thread_id=thread_id,
                extra_context={
                    "message_length": len(message),
                    "agent_state": state.dict()
                }
            )
            raise
    """
    with sentry_sdk.push_scope() as scope:
        # Set user context
        if user_id:
            scope.user = {"id": user_id}

        # Set custom context
        scope.set_context("agent", {
            "project_id": project_id,
            "thread_id": thread_id,
            **(extra_context or {})
        })

        # Set tags for filtering
        if project_id:
            scope.set_tag("project_id", project_id)
        if thread_id:
            scope.set_tag("thread_id", thread_id)

        # Capture exception
        sentry_sdk.capture_exception(error)


class UserCancelledException(Exception):
    """User cancelled the operation - not an error"""
    pass


# Example usage
"""
from app.observability.error_tracking import capture_agent_error

async def execute_agent(request: BuilderAgentRequest):
    try:
        result = await agent.run(request.message)
        return result

    except LLMRateLimitError as e:
        # Capture with context
        capture_agent_error(
            error=e,
            user_id=str(request.user_id),
            project_id=str(request.project_id),
            thread_id=request.thread_id,
            extra_context={
                "model": e.model,
                "retry_after": e.retry_after_seconds
            }
        )
        raise

    except Exception as e:
        # Capture unexpected errors
        capture_agent_error(
            error=e,
            user_id=str(request.user_id),
            project_id=str(request.project_id),
            thread_id=request.thread_id
        )
        raise
"""
```

#### 1.5 Dashboards with Grafana

**File:** `config/grafana/dashboards/agent-performance.json`

```json
{
  "dashboard": {
    "title": "Agent Performance Dashboard",
    "panels": [
      {
        "title": "Agent Requests (Rate)",
        "targets": [
          {
            "expr": "rate(agent_requests_total[5m])",
            "legendFormat": "{{request_type}} - {{status}}"
          }
        ],
        "type": "graph"
      },
      {
        "title": "Average Request Duration",
        "targets": [
          {
            "expr": "rate(agent_request_duration_seconds_sum[5m]) / rate(agent_request_duration_seconds_count[5m])",
            "legendFormat": "{{request_type}}"
          }
        ],
        "type": "graph"
      },
      {
        "title": "LLM Token Usage (Hourly)",
        "targets": [
          {
            "expr": "increase(llm_tokens_total[1h])",
            "legendFormat": "{{model}} - {{token_type}}"
          }
        ],
        "type": "bar"
      },
      {
        "title": "LLM Cost (Daily)",
        "targets": [
          {
            "expr": "increase(llm_cost_dollars_total[24h])",
            "legendFormat": "{{model}}"
          }
        ],
        "type": "stat",
        "fieldConfig": {
          "defaults": {
            "unit": "currencyUSD"
          }
        }
      },
      {
        "title": "Build Success Rate",
        "targets": [
          {
            "expr": "sum(rate(builds_total{status=\"success\"}[5m])) / sum(rate(builds_total[5m]))",
            "legendFormat": "Success Rate"
          }
        ],
        "type": "gauge",
        "fieldConfig": {
          "defaults": {
            "unit": "percentunit",
            "min": 0,
            "max": 1,
            "thresholds": {
              "mode": "absolute",
              "steps": [
                {"value": 0, "color": "red"},
                {"value": 0.8, "color": "yellow"},
                {"value": 0.95, "color": "green"}
              ]
            }
          }
        }
      },
      {
        "title": "Active Agent Sessions",
        "targets": [
          {
            "expr": "active_agent_sessions",
            "legendFormat": "Active Sessions"
          }
        ],
        "type": "stat"
      },
      {
        "title": "Top Tool Calls",
        "targets": [
          {
            "expr": "topk(10, sum by (tool_name) (rate(tool_calls_total[5m])))",
            "legendFormat": "{{tool_name}}"
          }
        ],
        "type": "bargauge"
      },
      {
        "title": "Error Rate",
        "targets": [
          {
            "expr": "rate(agent_requests_total{status=\"failure\"}[5m])",
            "legendFormat": "{{request_type}}"
          }
        ],
        "type": "graph",
        "alert": {
          "conditions": [
            {
              "evaluator": {
                "params": [0.05],
                "type": "gt"
              },
              "operator": {
                "type": "and"
              },
              "query": {
                "params": ["A", "5m", "now"]
              },
              "reducer": {
                "params": [],
                "type": "avg"
              },
              "type": "query"
            }
          ],
          "executionErrorState": "alerting",
          "for": "5m",
          "frequency": "1m",
          "message": "Agent error rate above 5%",
          "name": "High Error Rate",
          "noDataState": "no_data",
          "notifications": [
            {"uid": "slack-alerts"}
          ]
        }
      }
    ],
    "refresh": "30s",
    "time": {
      "from": "now-6h",
      "to": "now"
    }
  }
}
```

### Database Schema for Observability

**Migration:** `database/migrations/002_observability_tables.sql`

```sql
-- Request logs for long-term storage and analysis
CREATE TABLE request_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL UNIQUE,
    user_id UUID REFERENCES users(id),
    project_id UUID REFERENCES projects(id),
    thread_id TEXT,

    -- Request details
    request_type TEXT NOT NULL, -- simple_edit, feature, prd
    message TEXT NOT NULL,

    -- Timing
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    duration_seconds FLOAT,

    -- Outcome
    status TEXT NOT NULL, -- success, failure, timeout
    error_message TEXT,
    error_type TEXT,

    -- Resource usage
    llm_tokens_input INT DEFAULT 0,
    llm_tokens_output INT DEFAULT 0,
    llm_cost_usd DECIMAL(10, 4) DEFAULT 0,
    tool_calls_count INT DEFAULT 0,

    -- Results
    tasks_completed INT DEFAULT 0,
    files_modified INT DEFAULT 0,
    build_success BOOLEAN,

    -- Metadata
    agent_version TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_request_logs_user ON request_logs(user_id, started_at DESC);
CREATE INDEX idx_request_logs_project ON request_logs(project_id, started_at DESC);
CREATE INDEX idx_request_logs_status ON request_logs(status, started_at DESC);
CREATE INDEX idx_request_logs_started_at ON request_logs(started_at DESC);


-- LLM call logs for cost analysis
CREATE TABLE llm_call_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID REFERENCES request_logs(request_id),

    -- Call details
    model TEXT NOT NULL,
    provider TEXT NOT NULL, -- openai, anthropic, etc.

    -- Usage
    input_tokens INT NOT NULL,
    output_tokens INT NOT NULL,
    cost_usd DECIMAL(10, 6) NOT NULL,

    -- Timing
    latency_ms INT,
    called_at TIMESTAMPTZ DEFAULT NOW(),

    -- Context
    purpose TEXT, -- planning, coding, review, etc.
    success BOOLEAN DEFAULT true,
    error_message TEXT
);

CREATE INDEX idx_llm_calls_request ON llm_call_logs(request_id);
CREATE INDEX idx_llm_calls_model ON llm_call_logs(model, called_at DESC);


-- Tool call logs for performance analysis
CREATE TABLE tool_call_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID REFERENCES request_logs(request_id),

    -- Tool details
    tool_name TEXT NOT NULL,
    tool_args JSONB,

    -- Timing
    duration_ms INT,
    called_at TIMESTAMPTZ DEFAULT NOW(),

    -- Outcome
    success BOOLEAN DEFAULT true,
    error_message TEXT,

    -- Results
    result_summary TEXT
);

CREATE INDEX idx_tool_calls_request ON tool_call_logs(request_id);
CREATE INDEX idx_tool_calls_tool_name ON tool_call_logs(tool_name, called_at DESC);


-- Build logs for deployment analytics
CREATE TABLE build_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID REFERENCES request_logs(request_id),
    project_id UUID NOT NULL REFERENCES projects(id),

    -- Build details
    commit_sha TEXT,
    build_command TEXT,

    -- Timing
    started_at TIMESTAMPTZ DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    duration_seconds FLOAT,

    -- Outcome
    success BOOLEAN NOT NULL,
    exit_code INT,
    logs TEXT,
    error_message TEXT,

    -- Environment
    docker_image TEXT,
    node_version TEXT,
    npm_version TEXT
);

CREATE INDEX idx_build_logs_project ON build_logs(project_id, started_at DESC);
CREATE INDEX idx_build_logs_success ON build_logs(success, started_at DESC);
```

### Integration with Existing Code

**Update:** `app/api/builder_agent.py`

```python
from app.observability.logging import get_logger, RequestContext
from app.observability.metrics import track_agent_request, track_llm_usage
from app.observability.tracing import trace_operation
from app.observability.error_tracking import capture_agent_error
import uuid

logger = get_logger(__name__)

@router.post("/stream")
async def stream_builder_agent(request: BuilderAgentRequest):
    """Stream builder agent responses with full observability"""

    request_id = str(uuid.uuid4())

    # Set up logging context
    with RequestContext(
        request_id=request_id,
        user_id=str(request.user_id),
        project_id=str(request.project_id),
        thread_id=request.thread_id
    ):
        # Track metrics
        with track_agent_request(request_type="stream"):
            # Trace the operation
            with trace_operation(
                "stream_builder_agent",
                {
                    "user_id": str(request.user_id),
                    "project_id": str(request.project_id),
                    "message_length": len(request.message)
                }
            ):
                logger.info(
                    "agent_stream_started",
                    message_preview=request.message[:100],
                    use_planner=request.use_planner,
                    resume_node=request.resume_node
                )

                try:
                    # Process stream
                    return StreamingResponse(
                        stream_developer_agent_with_observability(request, request_id),
                        media_type="text/plain",
                        headers={...}
                    )

                except Exception as e:
                    logger.error(
                        "agent_stream_failed",
                        error=str(e),
                        error_type=type(e).__name__
                    )

                    capture_agent_error(
                        error=e,
                        user_id=str(request.user_id),
                        project_id=str(request.project_id),
                        thread_id=request.thread_id,
                        extra_context={
                            "request_id": request_id,
                            "message": request.message
                        }
                    )

                    raise


async def stream_developer_agent_with_observability(
    request: BuilderAgentRequest,
    request_id: str
):
    """Enhanced streaming with observability"""

    start_time = time.time()
    total_tokens = 0
    total_cost = 0.0

    try:
        async for event in stream_developer_agent(request):
            yield event

            # Parse event to track metrics
            if event.startswith("data: "):
                try:
                    data = json.loads(event[6:])

                    if data.get("type") == "llm_usage":
                        # Track LLM usage
                        track_llm_usage(
                            model=data["model"],
                            input_tokens=data["input_tokens"],
                            output_tokens=data["output_tokens"],
                            cost_usd=data["cost_usd"]
                        )
                        total_tokens += data["input_tokens"] + data["output_tokens"]
                        total_cost += data["cost_usd"]

                except json.JSONDecodeError:
                    pass

        # Log completion
        duration = time.time() - start_time
        logger.info(
            "agent_stream_completed",
            duration_seconds=duration,
            total_tokens=total_tokens,
            total_cost_usd=total_cost,
            request_id=request_id
        )

        # Store in database for long-term analytics
        await store_request_log(
            request_id=request_id,
            user_id=str(request.user_id),
            project_id=str(request.project_id),
            duration_seconds=duration,
            llm_tokens_input=total_tokens,
            llm_cost_usd=total_cost,
            status="success"
        )

    except Exception as e:
        duration = time.time() - start_time
        logger.error(
            "agent_stream_error",
            duration_seconds=duration,
            error=str(e),
            request_id=request_id
        )

        await store_request_log(
            request_id=request_id,
            user_id=str(request.user_id),
            project_id=str(request.project_id),
            duration_seconds=duration,
            status="failure",
            error_message=str(e),
            error_type=type(e).__name__
        )

        raise


async def store_request_log(**kwargs):
    """Store request log in database"""
    await supabase.table("request_logs").insert(kwargs).execute()
```

### Deployment Configuration

**File:** `docker-compose.monitoring.yml`

```yaml
version: '3.8'

services:
  # Prometheus - Metrics collection
  prometheus:
    image: prom/prometheus:latest
    ports:
      - "9090:9090"
    volumes:
      - ./config/prometheus/prometheus.yml:/etc/prometheus/prometheus.yml
      - prometheus-data:/prometheus
    command:
      - '--config.file=/etc/prometheus/prometheus.yml'
      - '--storage.tsdb.path=/prometheus'
      - '--storage.tsdb.retention.time=30d'

  # Grafana - Dashboards
  grafana:
    image: grafana/grafana:latest
    ports:
      - "3001:3000"
    environment:
      - GF_SECURITY_ADMIN_PASSWORD=admin
      - GF_INSTALL_PLUGINS=grafana-piechart-panel
    volumes:
      - ./config/grafana/dashboards:/etc/grafana/provisioning/dashboards
      - ./config/grafana/datasources:/etc/grafana/provisioning/datasources
      - grafana-data:/var/lib/grafana
    depends_on:
      - prometheus

  # Jaeger - Distributed tracing
  jaeger:
    image: jaegertracing/all-in-one:latest
    ports:
      - "16686:16686"  # Jaeger UI
      - "4317:4317"    # OTLP gRPC receiver
      - "4318:4318"    # OTLP HTTP receiver
    environment:
      - COLLECTOR_OTLP_ENABLED=true

  # Elasticsearch - Log storage (optional, for production)
  elasticsearch:
    image: docker.elastic.co/elasticsearch/elasticsearch:8.11.0
    environment:
      - discovery.type=single-node
      - xpack.security.enabled=false
      - "ES_JAVA_OPTS=-Xms512m -Xmx512m"
    ports:
      - "9200:9200"
    volumes:
      - elasticsearch-data:/usr/share/elasticsearch/data

volumes:
  prometheus-data:
  grafana-data:
  elasticsearch-data:
```

**File:** `config/prometheus/prometheus.yml`

```yaml
global:
  scrape_interval: 15s
  evaluation_interval: 15s

scrape_configs:
  - job_name: 'cognix-ai-server'
    static_configs:
      - targets: ['host.docker.internal:8000']
    metrics_path: '/metrics'

  - job_name: 'prometheus'
    static_configs:
      - targets: ['localhost:9090']
```

### Implementation Checklist

- [ ] Install dependencies: `structlog`, `prometheus-client`, `opentelemetry-*`, `sentry-sdk`
- [ ] Create observability module with logging, metrics, tracing, error tracking
- [ ] Add database migrations for log tables
- [ ] Instrument FastAPI endpoints with logging context
- [ ] Add metrics tracking to agent execution
- [ ] Integrate distributed tracing
- [ ] Configure Sentry error tracking
- [ ] Deploy monitoring stack (Prometheus, Grafana, Jaeger)
- [ ] Create Grafana dashboards
- [ ] Set up alerts for critical metrics
- [ ] Document observability practices for team

### Success Metrics

- [ ] All agent requests have trace IDs
- [ ] <1% data loss in logs
- [ ] Dashboards load in <2s
- [ ] Alerts fire within 2 minutes of incident
- [ ] 100% of errors captured in Sentry
- [ ] Cost tracking accurate to ±5%

---

## 2. Rate Limiting & Abuse Prevention

### Current State

**Problems:**
```python
# From builder_agent.py:173
@router.post("/stream")
async def stream_builder_agent(request: BuilderAgentRequest):
    # TODO Add a "lock" so that user's cant have multiple chats open at once.
    return StreamingResponse(...)
```

**Vulnerabilities:**
1. **No request limiting** - User can spam unlimited requests
2. **No concurrent session limits** - User can open 100 tabs, DoS the system
3. **No token budgets** - User can drain all LLM credits
4. **No resource quotas** - User can monopolize build queue
5. **No IP-based rate limiting** - Malicious actors can abuse system

### Solution Architecture

```
┌────────────────────────────────────────────────────────────┐
│            RATE LIMITING ARCHITECTURE                       │
├────────────────────────────────────────────────────────────┤
│                                                             │
│  1. REQUEST RATE LIMITING (Redis-based)                    │
│     ├─ Fixed window: 100 req/hour per user                 │
│     ├─ Sliding window: 10 req/minute per user              │
│     └─ Burst protection: 5 concurrent requests max         │
│                                                             │
│  2. RESOURCE QUOTAS (Database-enforced)                    │
│     ├─ Token budget: 1M tokens/month per user tier         │
│     ├─ Build quota: 100 builds/day                         │
│     ├─ Storage quota: 10 projects max (free tier)          │
│     └─ Deployment quota: 50 previews/month                 │
│                                                             │
│  3. CONCURRENCY LIMITS (Application-level)                 │
│     ├─ Max 2 active agent sessions per user                │
│     ├─ Max 5 concurrent builds globally                    │
│     └─ Max 1 build per project at a time                   │
│                                                             │
│  4. FAIR SCHEDULING (Queue-based)                          │
│     ├─ Priority queue: paid > free users                   │
│     ├─ FIFO within tier                                    │
│     └─ Preemption for critical operations                  │
│                                                             │
│  5. ABUSE DETECTION (Pattern-based)                        │
│     ├─ Repeated failures (>80% error rate)                 │
│     ├─ Abnormal patterns (1000 chars requests repeated)    │
│     └─ Resource exhaustion attempts                        │
│                                                             │
└────────────────────────────────────────────────────────────┘
```

### Implementation Details

#### 2.1 Rate Limiting with Redis

**File:** `app/rate_limiting/limiter.py`

```python
"""
Rate limiting system using Redis.

Implements token bucket, fixed window, and sliding window algorithms.
"""

from typing import Optional, Tuple
from datetime import datetime, timedelta
import redis.asyncio as redis
from enum import Enum
import time

class RateLimitTier(Enum):
    """User tier with different rate limits"""
    FREE = "free"
    PRO = "pro"
    ENTERPRISE = "enterprise"

class RateLimitConfig:
    """Rate limit configuration per tier"""

    CONFIGS = {
        RateLimitTier.FREE: {
            "requests_per_minute": 10,
            "requests_per_hour": 100,
            "requests_per_day": 500,
            "concurrent_requests": 2,
            "tokens_per_month": 1_000_000,
            "builds_per_day": 50,
        },
        RateLimitTier.PRO: {
            "requests_per_minute": 30,
            "requests_per_hour": 500,
            "requests_per_day": 3000,
            "concurrent_requests": 5,
            "tokens_per_month": 10_000_000,
            "builds_per_day": 200,
        },
        RateLimitTier.ENTERPRISE: {
            "requests_per_minute": 100,
            "requests_per_hour": 2000,
            "requests_per_day": 10000,
            "concurrent_requests": 20,
            "tokens_per_month": 100_000_000,
            "builds_per_day": 1000,
        }
    }

    @classmethod
    def get_config(cls, tier: RateLimitTier) -> dict:
        return cls.CONFIGS[tier]


class RateLimiter:
    """Redis-based rate limiter with multiple algorithms"""

    def __init__(self, redis_url: str = "redis://localhost:6379"):
        self.redis = redis.from_url(redis_url, decode_responses=True)

    async def check_rate_limit(
        self,
        user_id: str,
        tier: RateLimitTier,
        resource_type: str = "requests"  # requests, builds, tokens
    ) -> Tuple[bool, Optional[int]]:
        """
        Check if user has exceeded rate limit.

        Returns:
            (allowed: bool, retry_after_seconds: Optional[int])
        """
        config = RateLimitConfig.get_config(tier)

        # Check per-minute limit (sliding window)
        minute_allowed, minute_retry = await self._check_sliding_window(
            user_id=user_id,
            window_seconds=60,
            max_requests=config["requests_per_minute"],
            resource_type=resource_type
        )

        if not minute_allowed:
            return False, minute_retry

        # Check per-hour limit (fixed window)
        hour_allowed, hour_retry = await self._check_fixed_window(
            user_id=user_id,
            window_seconds=3600,
            max_requests=config["requests_per_hour"],
            resource_type=resource_type
        )

        if not hour_allowed:
            return False, hour_retry

        # Check per-day limit
        day_allowed, day_retry = await self._check_fixed_window(
            user_id=user_id,
            window_seconds=86400,
            max_requests=config["requests_per_day"],
            resource_type=resource_type
        )

        if not day_allowed:
            return False, day_retry

        return True, None

    async def _check_sliding_window(
        self,
        user_id: str,
        window_seconds: int,
        max_requests: int,
        resource_type: str
    ) -> Tuple[bool, Optional[int]]:
        """Sliding window rate limit using sorted sets"""

        key = f"rate_limit:sliding:{resource_type}:{user_id}:{window_seconds}"
        now = time.time()
        window_start = now - window_seconds

        # Use Redis pipeline for atomic operations
        pipe = self.redis.pipeline()

        # Remove old entries
        pipe.zremrangebyscore(key, 0, window_start)

        # Count entries in window
        pipe.zcard(key)

        # Add current request
        pipe.zadd(key, {str(now): now})

        # Set expiry
        pipe.expire(key, window_seconds)

        results = await pipe.execute()
        current_count = results[1]

        if current_count >= max_requests:
            # Calculate retry after
            oldest = await self.redis.zrange(key, 0, 0, withscores=True)
            if oldest:
                oldest_timestamp = oldest[0][1]
                retry_after = int(oldest_timestamp + window_seconds - now) + 1
                return False, retry_after
            return False, window_seconds

        return True, None

    async def _check_fixed_window(
        self,
        user_id: str,
        window_seconds: int,
        max_requests: int,
        resource_type: str
    ) -> Tuple[bool, Optional[int]]:
        """Fixed window rate limit using counters"""

        now = time.time()
        window_key = int(now / window_seconds)
        key = f"rate_limit:fixed:{resource_type}:{user_id}:{window_key}"

        # Increment counter
        pipe = self.redis.pipeline()
        pipe.incr(key)
        pipe.expire(key, window_seconds * 2)  # Keep for 2 windows
        results = await pipe.execute()

        current_count = results[0]

        if current_count > max_requests:
            # Calculate time until next window
            next_window_start = (window_key + 1) * window_seconds
            retry_after = int(next_window_start - now) + 1
            return False, retry_after

        return True, None

    async def check_concurrent_limit(
        self,
        user_id: str,
        tier: RateLimitTier,
        operation_id: str
    ) -> bool:
        """
        Check and acquire concurrent operation slot.

        Returns True if allowed, False if limit reached.
        """
        config = RateLimitConfig.get_config(tier)
        max_concurrent = config["concurrent_requests"]

        key = f"concurrent:{user_id}"

        # Add to set of active operations
        pipe = self.redis.pipeline()
        pipe.sadd(key, operation_id)
        pipe.scard(key)
        pipe.expire(key, 3600)  # Cleanup after 1 hour
        results = await pipe.execute()

        current_count = results[1]

        if current_count > max_concurrent:
            # Remove the operation we just added
            await self.redis.srem(key, operation_id)
            return False

        return True

    async def release_concurrent_slot(
        self,
        user_id: str,
        operation_id: str
    ):
        """Release concurrent operation slot"""
        key = f"concurrent:{user_id}"
        await self.redis.srem(key, operation_id)

    async def check_token_budget(
        self,
        user_id: str,
        tier: RateLimitTier,
        tokens_required: int
    ) -> Tuple[bool, int]:
        """
        Check if user has token budget.

        Returns:
            (allowed: bool, tokens_remaining: int)
        """
        config = RateLimitConfig.get_config(tier)
        monthly_limit = config["tokens_per_month"]

        # Get current month key
        now = datetime.now()
        month_key = f"{now.year}-{now.month:02d}"
        key = f"tokens:{user_id}:{month_key}"

        # Get current usage
        current_usage = await self.redis.get(key)
        current_usage = int(current_usage) if current_usage else 0

        tokens_remaining = monthly_limit - current_usage

        if tokens_required > tokens_remaining:
            return False, tokens_remaining

        # Reserve tokens
        pipe = self.redis.pipeline()
        pipe.incrby(key, tokens_required)
        pipe.expire(key, 86400 * 32)  # Keep for ~1 month
        await pipe.execute()

        return True, tokens_remaining - tokens_required

    async def get_usage_stats(
        self,
        user_id: str
    ) -> dict:
        """Get user's current usage statistics"""

        now = datetime.now()
        month_key = f"{now.year}-{now.month:02d}"

        # Get token usage
        token_key = f"tokens:{user_id}:{month_key}"
        tokens_used = await self.redis.get(token_key)

        # Get concurrent sessions
        concurrent_key = f"concurrent:{user_id}"
        active_sessions = await self.redis.scard(concurrent_key)

        return {
            "tokens_used_this_month": int(tokens_used) if tokens_used else 0,
            "active_concurrent_sessions": active_sessions,
        }


# Middleware for FastAPI
from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse
import uuid

class RateLimitMiddleware:
    """FastAPI middleware for rate limiting"""

    def __init__(self, limiter: RateLimiter):
        self.limiter = limiter

    async def __call__(self, request: Request, call_next):
        # Skip rate limiting for health checks
        if request.url.path in ["/health", "/metrics"]:
            return await call_next(request)

        # Extract user info
        user_id = request.state.user_id if hasattr(request.state, "user_id") else None

        if not user_id:
            # No user context, allow request
            return await call_next(request)

        # Get user tier (from database or JWT)
        tier = await self._get_user_tier(user_id)

        # Check rate limit
        allowed, retry_after = await self.limiter.check_rate_limit(
            user_id=user_id,
            tier=tier,
            resource_type="requests"
        )

        if not allowed:
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": str(retry_after)},
                content={
                    "error": "Rate limit exceeded",
                    "message": f"Too many requests. Please try again in {retry_after} seconds.",
                    "retry_after_seconds": retry_after,
                    "tier": tier.value
                }
            )

        # Check concurrent sessions for specific endpoints
        if request.url.path.startswith("/api/builder-agent"):
            operation_id = str(uuid.uuid4())

            concurrent_allowed = await self.limiter.check_concurrent_limit(
                user_id=user_id,
                tier=tier,
                operation_id=operation_id
            )

            if not concurrent_allowed:
                config = RateLimitConfig.get_config(tier)
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": "Concurrent limit exceeded",
                        "message": f"Maximum {config['concurrent_requests']} concurrent sessions allowed. Please wait for an existing session to complete.",
                        "max_concurrent": config["concurrent_requests"]
                    }
                )

            # Store operation_id for cleanup
            request.state.operation_id = operation_id

        try:
            response = await call_next(request)
            return response
        finally:
            # Release concurrent slot
            if hasattr(request.state, "operation_id"):
                await self.limiter.release_concurrent_slot(
                    user_id=user_id,
                    operation_id=request.state.operation_id
                )

    async def _get_user_tier(self, user_id: str) -> RateLimitTier:
        """Get user's subscription tier from database"""
        # TODO: Implement database lookup
        # For now, return FREE tier
        return RateLimitTier.FREE


# Usage in FastAPI app
"""
from app.rate_limiting.limiter import RateLimiter, RateLimitMiddleware

# Initialize
limiter = RateLimiter(redis_url=os.getenv("REDIS_URL"))
app.middleware("http")(RateLimitMiddleware(limiter))

# Or use as dependency
from fastapi import Depends

async def check_rate_limit(request: Request):
    user_id = request.state.user_id
    tier = await get_user_tier(user_id)

    allowed, retry_after = await limiter.check_rate_limit(
        user_id=user_id,
        tier=tier
    )

    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Retry after {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)}
        )

@router.post("/stream", dependencies=[Depends(check_rate_limit)])
async def stream_builder_agent(request: BuilderAgentRequest):
    ...
"""
```

#### 2.2 Resource Quotas

**File:** `app/rate_limiting/quotas.py`

```python
"""
Resource quota management.

Tracks and enforces limits on tokens, builds, storage, etc.
"""

from typing import Optional, Tuple
from datetime import datetime
from app.database.operations import DatabaseOperations
from app.rate_limiting.limiter import RateLimitTier, RateLimitConfig
from enum import Enum

class QuotaType(Enum):
    """Types of quotas"""
    TOKENS = "tokens"
    BUILDS = "builds"
    PROJECTS = "projects"
    DEPLOYMENTS = "deployments"
    STORAGE_MB = "storage_mb"

class QuotaExceededError(Exception):
    """Raised when quota is exceeded"""

    def __init__(
        self,
        quota_type: QuotaType,
        limit: int,
        current: int,
        message: str = None
    ):
        self.quota_type = quota_type
        self.limit = limit
        self.current = current
        self.message = message or f"{quota_type.value} quota exceeded: {current}/{limit}"
        super().__init__(self.message)


class QuotaManager:
    """Manage user quotas"""

    async def check_quota(
        self,
        user_id: str,
        quota_type: QuotaType,
        amount: int = 1
    ) -> Tuple[bool, int, int]:
        """
        Check if user has quota available.

        Returns:
            (allowed: bool, current_usage: int, limit: int)
        """
        # Get user tier
        tier = await self._get_user_tier(user_id)
        config = RateLimitConfig.get_config(tier)

        # Get quota limit
        limit = self._get_quota_limit(quota_type, config)

        # Get current usage
        current_usage = await self._get_current_usage(
            user_id=user_id,
            quota_type=quota_type
        )

        # Check if would exceed
        if current_usage + amount > limit:
            return False, current_usage, limit

        return True, current_usage, limit

    async def consume_quota(
        self,
        user_id: str,
        quota_type: QuotaType,
        amount: int = 1,
        metadata: dict = None
    ):
        """
        Consume quota, raising error if exceeded.

        Raises:
            QuotaExceededError: If quota would be exceeded
        """
        allowed, current, limit = await self.check_quota(
            user_id=user_id,
            quota_type=quota_type,
            amount=amount
        )

        if not allowed:
            raise QuotaExceededError(
                quota_type=quota_type,
                limit=limit,
                current=current,
                message=f"Would exceed {quota_type.value} quota: {current + amount}/{limit}"
            )

        # Record usage
        await self._record_usage(
            user_id=user_id,
            quota_type=quota_type,
            amount=amount,
            metadata=metadata
        )

    async def get_quota_status(
        self,
        user_id: str
    ) -> dict:
        """Get all quota statuses for user"""

        tier = await self._get_user_tier(user_id)
        config = RateLimitConfig.get_config(tier)

        status = {}

        for quota_type in QuotaType:
            limit = self._get_quota_limit(quota_type, config)
            current = await self._get_current_usage(user_id, quota_type)

            status[quota_type.value] = {
                "limit": limit,
                "used": current,
                "remaining": max(0, limit - current),
                "percentage": int((current / limit) * 100) if limit > 0 else 0
            }

        return status

    def _get_quota_limit(
        self,
        quota_type: QuotaType,
        config: dict
    ) -> int:
        """Get quota limit from config"""

        mapping = {
            QuotaType.TOKENS: "tokens_per_month",
            QuotaType.BUILDS: "builds_per_day",
            QuotaType.PROJECTS: 10,  # Default
            QuotaType.DEPLOYMENTS: 50,  # Default
            QuotaType.STORAGE_MB: 1000,  # Default 1GB
        }

        key = mapping.get(quota_type)
        if isinstance(key, str):
            return config.get(key, 0)
        return key

    async def _get_current_usage(
        self,
        user_id: str,
        quota_type: QuotaType
    ) -> int:
        """Get current usage from database"""

        now = datetime.now()

        if quota_type == QuotaType.TOKENS:
            # Monthly tokens
            result = await supabase.table("quota_usage")\
                .select("amount")\
                .eq("user_id", user_id)\
                .eq("quota_type", quota_type.value)\
                .gte("recorded_at", f"{now.year}-{now.month:02d}-01")\
                .execute()

            return sum(r["amount"] for r in result.data) if result.data else 0

        elif quota_type == QuotaType.BUILDS:
            # Daily builds
            result = await supabase.table("quota_usage")\
                .select("amount")\
                .eq("user_id", user_id)\
                .eq("quota_type", quota_type.value)\
                .gte("recorded_at", now.date().isoformat())\
                .execute()

            return sum(r["amount"] for r in result.data) if result.data else 0

        elif quota_type == QuotaType.PROJECTS:
            # Total projects
            result = await supabase.table("projects")\
                .select("id", count="exact")\
                .eq("user_id", user_id)\
                .execute()

            return result.count or 0

        # ... other quota types

        return 0

    async def _record_usage(
        self,
        user_id: str,
        quota_type: QuotaType,
        amount: int,
        metadata: dict = None
    ):
        """Record quota usage in database"""

        await supabase.table("quota_usage").insert({
            "user_id": user_id,
            "quota_type": quota_type.value,
            "amount": amount,
            "metadata": metadata,
            "recorded_at": datetime.now().isoformat()
        }).execute()

    async def _get_user_tier(self, user_id: str) -> RateLimitTier:
        """Get user's subscription tier"""
        # TODO: Implement database lookup
        return RateLimitTier.FREE


# Usage example
"""
from app.rate_limiting.quotas import QuotaManager, QuotaType, QuotaExceededError

quota_manager = QuotaManager()

# Before making LLM call
try:
    await quota_manager.consume_quota(
        user_id=user_id,
        quota_type=QuotaType.TOKENS,
        amount=estimated_tokens,
        metadata={"model": "gpt-4o", "purpose": "coding"}
    )
except QuotaExceededError as e:
    raise HTTPException(
        status_code=402,  # Payment Required
        detail={
            "error": "Quota exceeded",
            "message": str(e),
            "quota_type": e.quota_type.value,
            "limit": e.limit,
            "current": e.current,
            "upgrade_url": "/billing/upgrade"
        }
    )

# Before starting build
try:
    await quota_manager.consume_quota(
        user_id=user_id,
        quota_type=QuotaType.BUILDS,
        amount=1,
        metadata={"project_id": project_id}
    )
except QuotaExceededError as e:
    raise HTTPException(
        status_code=429,
        detail=f"Daily build quota exceeded: {e.current}/{e.limit}"
    )
"""
```

### Database Schema

**Migration:** `database/migrations/003_rate_limiting_tables.sql`

```sql
-- Quota usage tracking
CREATE TABLE quota_usage (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    quota_type TEXT NOT NULL, -- tokens, builds, projects, deployments, storage_mb
    amount INT NOT NULL,
    metadata JSONB,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_quota_usage_user_type ON quota_usage(user_id, quota_type, recorded_at DESC);
CREATE INDEX idx_quota_usage_recorded_at ON quota_usage(recorded_at DESC);

-- User subscription tiers
CREATE TABLE user_subscriptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    tier TEXT NOT NULL DEFAULT 'free', -- free, pro, enterprise
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ,
    stripe_subscription_id TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_user_subscriptions_tier ON user_subscriptions(tier);
CREATE INDEX idx_user_subscriptions_expires ON user_subscriptions(expires_at) WHERE expires_at IS NOT NULL;

-- Rate limit violations (for abuse detection)
CREATE TABLE rate_limit_violations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    ip_address INET,
    endpoint TEXT NOT NULL,
    violation_type TEXT NOT NULL, -- rate_limit, quota, concurrent
    details JSONB,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_rate_limit_violations_user ON rate_limit_violations(user_id, occurred_at DESC);
CREATE INDEX idx_rate_limit_violations_ip ON rate_limit_violations(ip_address, occurred_at DESC);
```

### Implementation Checklist

- [ ] Install Redis for rate limiting
- [ ] Implement RateLimiter class with sliding/fixed windows
- [ ] Implement QuotaManager for resource limits
- [ ] Add rate limiting middleware to FastAPI
- [ ] Create database tables for quota tracking
- [ ] Add subscription tier management
- [ ] Implement abuse detection system
- [ ] Create admin dashboard for quota monitoring
- [ ] Document rate limits in API docs
- [ ] Add upgrade prompts when limits reached

### Success Metrics

- [ ] 0 service disruptions from abuse
- [ ] <1% false positives on rate limits
- [ ] Average response time for rate check <10ms
- [ ] All quota checks logged and auditable

---

## 3. Error Handling & Recovery

### Current State

**Problems:**
```python
# From various files - inconsistent error handling
try:
    result = do_something()
except Exception as e:
    print(f"Error: {e}")  # Just print, don't recover
    raise  # Re-raise with no context
```

**Issues:**
1. **No error categorization** - All errors treated the same
2. **No retry logic** - Transient failures cause complete failure
3. **No graceful degradation** - System doesn't adapt to failures
4. **Poor error messages** - Technical errors shown to users
5. **No partial success handling** - Lose all work if final step fails

### Solution Architecture

```
┌───────────────────────────────────────────────────────────┐
│           ERROR HANDLING ARCHITECTURE                      │
├───────────────────────────────────────────────────────────┤
│                                                            │
│  1. ERROR CLASSIFICATION                                   │
│     ├─ UserError: Bad input, validation failure           │
│     ├─ SystemError: Service down, timeout                 │
│     ├─ LLMError: Rate limit, hallucination                │
│     ├─ RetryableError: Transient, can retry               │
│     └─ FatalError: Unrecoverable                          │
│                                                            │
│  2. RETRY STRATEGIES                                       │
│     ├─ Exponential backoff: 1s, 2s, 4s, 8s               │
│     ├─ Circuit breaker: Stop after N failures             │
│     ├─ Fallback: Try alternative approach                 │
│     └─ Timeout: Abort after max time                      │
│                                                            │
│  3. GRACEFUL DEGRADATION                                   │
│     ├─ Partial results: Return what we have               │
│     ├─ Cached responses: Use stale data                   │
│     ├─ Simpler models: Fall back to GPT-4o-mini          │
│     └─ Manual intervention: Ask user for help             │
│                                                            │
│  4. USER-FRIENDLY ERRORS                                   │
│     ├─ Translate technical → actionable                   │
│     ├─ Suggest fixes: "Try shorter message"               │
│     ├─ Provide context: "This usually means..."           │
│     └─ Offer alternatives: "Would you like to...?"        │
│                                                            │
│  5. CHECKPOINTING & RECOVERY                               │
│     ├─ Save progress frequently                           │
│     ├─ Resume from last checkpoint                        │
│     ├─ Rollback on failure                                │
│     └─ Undo/redo support                                  │
│                                                            │
└───────────────────────────────────────────────────────────┘
```

### Implementation Details

#### 3.1 Error Classification

**File:** `app/errors/exceptions.py`

```python
"""
Hierarchical exception system for Cognix.

Provides structured errors with recovery strategies.
"""

from typing import Optional, Dict, Any
from enum import Enum

class ErrorSeverity(Enum):
    """Error severity levels"""
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"

class ErrorCategory(Enum):
    """Error categories for classification"""
    USER_INPUT = "user_input"
    SYSTEM = "system"
    LLM = "llm"
    EXTERNAL_SERVICE = "external_service"
    DATABASE = "database"
    VALIDATION = "validation"

class CognixError(Exception):
    """
    Base exception for all Cognix errors.

    Attributes:
        message: Human-readable error message
        user_message: User-friendly message (what to show in UI)
        technical_message: Technical details (for logs)
        category: Error category
        severity: Error severity
        recoverable: Can this error be recovered from?
        retry_strategy: How to retry (if recoverable)
        context: Additional context (dict)
    """

    def __init__(
        self,
        message: str,
        user_message: Optional[str] = None,
        technical_message: Optional[str] = None,
        category: ErrorCategory = ErrorCategory.SYSTEM,
        severity: ErrorSeverity = ErrorSeverity.ERROR,
        recoverable: bool = False,
        retry_strategy: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None
    ):
        self.message = message
        self.user_message = user_message or message
        self.technical_message = technical_message or message
        self.category = category
        self.severity = severity
        self.recoverable = recoverable
        self.retry_strategy = retry_strategy
        self.context = context or {}

        super().__init__(message)

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses"""
        return {
            "error": self.__class__.__name__,
            "message": self.user_message,
            "category": self.category.value,
            "severity": self.severity.value,
            "recoverable": self.recoverable,
            "context": self.context
        }


# ============================================================================
# USER ERRORS (not our fault, user should fix)
# ============================================================================

class UserError(CognixError):
    """Base for user-caused errors"""

    def __init__(self, message: str, **kwargs):
        super().__init__(
            message=message,
            category=ErrorCategory.USER_INPUT,
            severity=ErrorSeverity.WARNING,
            recoverable=True,
            **kwargs
        )

class ValidationError(UserError):
    """Input validation failed"""

    def __init__(self, field: str, reason: str):
        super().__init__(
            message=f"Validation failed: {field} - {reason}",
            user_message=f"Please check your input: {reason}",
            context={"field": field, "reason": reason}
        )

class QuotaExceededError(UserError):
    """User exceeded quota"""

    def __init__(self, quota_type: str, limit: int, current: int):
        super().__init__(
            message=f"{quota_type} quota exceeded: {current}/{limit}",
            user_message=f"You've reached your {quota_type} limit. Please upgrade your plan to continue.",
            context={
                "quota_type": quota_type,
                "limit": limit,
                "current": current,
                "upgrade_url": "/billing/upgrade"
            }
        )

class MessageTooLongError(UserError):
    """User message too long"""

    def __init__(self, length: int, max_length: int):
        super().__init__(
            message=f"Message too long: {length} > {max_length}",
            user_message=f"Your message is too long ({length} characters). Please shorten it to under {max_length} characters.",
            context={"length": length, "max_length": max_length}
        )


# ============================================================================
# LLM ERRORS (AI-specific failures)
# ============================================================================

class LLMError(CognixError):
    """Base for LLM-related errors"""

    def __init__(self, message: str, **kwargs):
        super().__init__(
            message=message,
            category=ErrorCategory.LLM,
            **kwargs
        )

class LLMRateLimitError(LLMError):
    """LLM API rate limit hit"""

    def __init__(self, provider: str, retry_after: int):
        super().__init__(
            message=f"{provider} rate limit exceeded",
            user_message="We're experiencing high demand. Your request will be processed shortly.",
            severity=ErrorSeverity.WARNING,
            recoverable=True,
            retry_strategy="exponential_backoff",
            context={
                "provider": provider,
                "retry_after_seconds": retry_after
            }
        )

class LLMTimeoutError(LLMError):
    """LLM took too long"""

    def __init__(self, model: str, timeout_seconds: int):
        super().__init__(
            message=f"{model} timed out after {timeout_seconds}s",
            user_message="The AI is taking longer than expected. Please try a simpler request.",
            severity=ErrorSeverity.WARNING,
            recoverable=True,
            retry_strategy="fallback_to_simpler_model",
            context={
                "model": model,
                "timeout_seconds": timeout_seconds
            }
        )

class LLMHallucinationError(LLMError):
    """LLM generated invalid output"""

    def __init__(self, expected: str, actual: str):
        super().__init__(
            message=f"LLM hallucination: expected {expected}, got {actual}",
            user_message="The AI generated an unexpected response. We'll try again with clearer instructions.",
            severity=ErrorSeverity.WARNING,
            recoverable=True,
            retry_strategy="retry_with_stronger_prompt",
            context={"expected": expected, "actual": actual}
        )


# ============================================================================
# SYSTEM ERRORS (our fault, we should fix)
# ============================================================================

class SystemError(CognixError):
    """Base for system errors"""

    def __init__(self, message: str, **kwargs):
        super().__init__(
            message=message,
            user_message="Something went wrong on our end. We've been notified and are looking into it.",
            category=ErrorCategory.SYSTEM,
            severity=ErrorSeverity.ERROR,
            **kwargs
        )

class DatabaseError(SystemError):
    """Database operation failed"""

    def __init__(self, operation: str, details: str):
        super().__init__(
            message=f"Database {operation} failed: {details}",
            technical_message=f"DB operation failed: {operation} - {details}",
            recoverable=True,
            retry_strategy="exponential_backoff",
            context={"operation": operation, "details": details}
        )

class BuildFailedError(SystemError):
    """Build/deployment failed"""

    def __init__(self, exit_code: int, logs: str):
        super().__init__(
            message=f"Build failed with exit code {exit_code}",
            user_message="The build failed. The AI will analyze the errors and try to fix them.",
            recoverable=True,
            retry_strategy="fix_errors_and_retry",
            context={
                "exit_code": exit_code,
                "logs": logs[:1000]  # Truncate
            }
        )

class FileNotFoundError(SystemError):
    """File not found in repository"""

    def __init__(self, file_path: str):
        super().__init__(
            message=f"File not found: {file_path}",
            user_message=f"The file '{file_path}' doesn't exist. The AI will create it.",
            severity=ErrorSeverity.WARNING,
            recoverable=True,
            retry_strategy="create_file",
            context={"file_path": file_path}
        )


# ============================================================================
# RETRYABLE ERRORS (transient failures)
# ============================================================================

class RetryableError(CognixError):
    """Base for errors that should be retried"""

    def __init__(self, message: str, **kwargs):
        super().__init__(
            message=message,
            recoverable=True,
            retry_strategy="exponential_backoff",
            **kwargs
        )

class NetworkError(RetryableError):
    """Network request failed"""

    def __init__(self, service: str, details: str):
        super().__init__(
            message=f"Network error connecting to {service}: {details}",
            user_message="Having trouble connecting to external services. Retrying...",
            severity=ErrorSeverity.WARNING,
            context={"service": service, "details": details}
        )

class ServiceUnavailableError(RetryableError):
    """External service is down"""

    def __init__(self, service: str):
        super().__init__(
            message=f"{service} is unavailable",
            user_message=f"{service} is temporarily unavailable. We'll keep trying.",
            severity=ErrorSeverity.WARNING,
            retry_strategy="circuit_breaker",
            context={"service": service}
        )


# ============================================================================
# FATAL ERRORS (unrecoverable)
# ============================================================================

class FatalError(CognixError):
    """Base for unrecoverable errors"""

    def __init__(self, message: str, **kwargs):
        super().__init__(
            message=message,
            user_message="A critical error occurred. Please contact support.",
            severity=ErrorSeverity.CRITICAL,
            recoverable=False,
            **kwargs
        )

class InternalError(FatalError):
    """Internal system error"""
    pass

class DataCorruptionError(FatalError):
    """Data is corrupted"""
    pass
```

#### 3.2 Retry Strategies

**File:** `app/errors/retry.py`

```python
"""
Retry strategies with exponential backoff and circuit breakers.
"""

import asyncio
import time
from typing import Callable, TypeVar, Optional, Type
from functools import wraps
import random

T = TypeVar('T')

class CircuitBreaker:
    """
    Circuit breaker pattern implementation.

    States:
        - CLOSED: Normal operation
        - OPEN: Failures exceeded threshold, reject requests
        - HALF_OPEN: Test if service recovered
    """

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: int = 60,
        expected_exception: Type[Exception] = Exception
    ):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.expected_exception = expected_exception

        self.failure_count = 0
        self.last_failure_time = None
        self.state = "CLOSED"

    def call(self, func: Callable[..., T], *args, **kwargs) -> T:
        """Call function through circuit breaker"""

        if self.state == "OPEN":
            if time.time() - self.last_failure_time >= self.recovery_timeout:
                # Try recovery
                self.state = "HALF_OPEN"
            else:
                raise ServiceUnavailableError("Circuit breaker is OPEN")

        try:
            result = func(*args, **kwargs)

            # Success - reset
            if self.state == "HALF_OPEN":
                self.state = "CLOSED"
            self.failure_count = 0

            return result

        except self.expected_exception as e:
            self.failure_count += 1
            self.last_failure_time = time.time()

            if self.failure_count >= self.failure_threshold:
                self.state = "OPEN"

            raise


def retry_with_exponential_backoff(
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    exponential_base: float = 2.0,
    jitter: bool = True,
    retryable_exceptions: tuple = (RetryableError,)
):
    """
    Decorator for retrying functions with exponential backoff.

    Args:
        max_retries: Maximum number of retry attempts
        base_delay: Initial delay in seconds
        max_delay: Maximum delay in seconds
        exponential_base: Base for exponential calculation
        jitter: Add random jitter to prevent thundering herd
        retryable_exceptions: Exceptions that trigger retry

    Usage:
        @retry_with_exponential_backoff(max_retries=5)
        async def call_llm(prompt):
            return await llm.ainvoke(prompt)
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def async_wrapper(*args, **kwargs) -> T:
            last_exception = None

            for attempt in range(max_retries + 1):
                try:
                    return await func(*args, **kwargs)

                except retryable_exceptions as e:
                    last_exception = e

                    if attempt == max_retries:
                        # Final attempt failed
                        raise

                    # Calculate delay
                    delay = min(
                        base_delay * (exponential_base ** attempt),
                        max_delay
                    )

                    # Add jitter
                    if jitter:
                        delay = delay * (0.5 + random.random())

                    # Log retry
                    logger.warning(
                        "retrying_after_error",
                        attempt=attempt + 1,
                        max_retries=max_retries,
                        delay_seconds=delay,
                        error=str(e)
                    )

                    # Wait before retry
                    await asyncio.sleep(delay)

            # Should never reach here
            raise last_exception

        @wraps(func)
        def sync_wrapper(*args, **kwargs) -> T:
            last_exception = None

            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)

                except retryable_exceptions as e:
                    last_exception = e

                    if attempt == max_retries:
                        raise

                    delay = min(
                        base_delay * (exponential_base ** attempt),
                        max_delay
                    )

                    if jitter:
                        delay = delay * (0.5 + random.random())

                    time.sleep(delay)

            raise last_exception

        # Return appropriate wrapper
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        else:
            return sync_wrapper

    return decorator


def retry_with_fallback(
    fallback_func: Callable[..., T],
    max_retries: int = 2,
    retryable_exceptions: tuple = (RetryableError,)
):
    """
    Decorator that retries, then falls back to alternative function.

    Usage:
        async def fast_but_unreliable():
            return await expensive_model()

        async def slow_but_reliable():
            return await cheap_model()

        @retry_with_fallback(slow_but_reliable, max_retries=1)
        async def try_best():
            return await fast_but_unreliable()
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def async_wrapper(*args, **kwargs) -> T:
            for attempt in range(max_retries + 1):
                try:
                    return await func(*args, **kwargs)
                except retryable_exceptions as e:
                    if attempt == max_retries:
                        # Use fallback
                        logger.warning(
                            "using_fallback",
                            primary_func=func.__name__,
                            fallback_func=fallback_func.__name__,
                            error=str(e)
                        )
                        return await fallback_func(*args, **kwargs)

                    await asyncio.sleep(1 * (2 ** attempt))

            return await fallback_func(*args, **kwargs)

        return async_wrapper if asyncio.iscoroutinefunction(func) else func

    return decorator


# Usage examples
"""
from app.errors.retry import (
    retry_with_exponential_backoff,
    retry_with_fallback,
    CircuitBreaker
)

# Example 1: Retry LLM calls
@retry_with_exponential_backoff(
    max_retries=5,
    base_delay=1.0,
    retryable_exceptions=(LLMRateLimitError, NetworkError)
)
async def call_llm(prompt: str):
    response = await openai.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": prompt}]
    )
    return response

# Example 2: Fallback to cheaper model
async def call_gpt4o(prompt: str):
    return await call_llm_with_model("gpt-4o", prompt)

async def call_gpt4o_mini(prompt: str):
    return await call_llm_with_model("gpt-4o-mini", prompt)

@retry_with_fallback(call_gpt4o_mini, max_retries=2)
async def call_best_available(prompt: str):
    return await call_gpt4o(prompt)

# Example 3: Circuit breaker for external service
github_circuit_breaker = CircuitBreaker(
    failure_threshold=5,
    recovery_timeout=60,
    expected_exception=NetworkError
)

def call_github_api():
    return github_circuit_breaker.call(
        lambda: requests.get("https://api.github.com/...")
    )
"""
```

### Implementation Checklist

- [ ] Create exception hierarchy with CognixError base
- [ ] Implement retry decorators with exponential backoff
- [ ] Add circuit breaker for external services
- [ ] Create error translation layer (technical → user-friendly)
- [ ] Implement graceful degradation strategies
- [ ] Add checkpointing for long-running operations
- [ ] Create error recovery workflows
- [ ] Document error codes and recovery steps
- [ ] Add error monitoring and alerting
- [ ] Test failure scenarios

---

## 4. Testing & Quality Assurance

*Due to length constraints, I'll continue with sections 4-11 in a structured format with key implementation details.*

### Current State
- Minimal test coverage (<10%)
- No E2E tests for agent flows
- No LLM output validation
- No automated quality checks

### Implementation

**Testing Strategy:**
1. **Unit Tests** (70% coverage target)
   - All business logic functions
   - Tool implementations
   - Memory system components

2. **Integration Tests** (60% coverage target)
   - Agent → Tool → LLM flows
   - Database operations
   - External API integrations

3. **E2E Tests** (Core flows)
   - PRD → Code generation → Build
   - Simple edit flow
   - Feature implementation flow

4. **LLM Output Validation**
   - Code compiles/runs
   - Follows project patterns
   - No hallucinated imports

5. **Performance Tests**
   - Latency benchmarks
   - Load testing
   - Memory leak detection

**File:** `app/testing/validators.py`

```python
"""LLM output validation"""

class CodeValidator:
    """Validate generated code quality"""

    async def validate_code(self, code: str, language: str) -> ValidationResult:
        """
        Validate code:
        1. Syntax check (compile/parse)
        2. No obvious bugs (linting)
        3. No hallucinated imports
        4. Follows project patterns
        """
        results = []

        # Syntax check
        if language == "python":
            results.append(await self._check_python_syntax(code))
        elif language == "typescript":
            results.append(await self._check_typescript_syntax(code))

        # Lint check
        results.append(await self._lint_code(code, language))

        # Import validation
        results.append(await self._validate_imports(code, language))

        return ValidationResult(checks=results)
```

### Success Metrics
- [ ] >80% test coverage
- [ ] All E2E flows tested
- [ ] 0 hallucinated imports in production
- [ ] Build success rate >95%

---

## 5. Security & Sandboxing

### Implementation

**Security Layers:**

1. **Code Validation**
```python
class SecurityScanner:
    """Scan code for security issues"""

    DANGEROUS_PATTERNS = [
        r"eval\(",
        r"exec\(",
        r"__import__\(",
        r"subprocess\.call",
        r"os\.system",
    ]

    SECRET_PATTERNS = [
        r"sk-[a-zA-Z0-9]{48}",  # OpenAI
        r"sk_live_[a-zA-Z0-9]{24}",  # Stripe
        r"ghp_[a-zA-Z0-9]{36}",  # GitHub
    ]

    async def scan_code(self, code: str) -> SecurityReport:
        """Scan for security issues and secrets"""
        issues = []

        # Check for dangerous patterns
        for pattern in self.DANGEROUS_PATTERNS:
            if re.search(pattern, code):
                issues.append(SecurityIssue(
                    severity="high",
                    type="dangerous_function",
                    pattern=pattern
                ))

        # Check for secrets
        for pattern in self.SECRET_PATTERNS:
            matches = re.finditer(pattern, code)
            for match in matches:
                issues.append(SecurityIssue(
                    severity="critical",
                    type="secret_detected",
                    value=match.group()[:10] + "..."
                ))

        return SecurityReport(issues=issues)
```

2. **Docker Sandboxing**
```python
# Enhanced container security
container = client.containers.run(
    image,
    command,
    volumes=volumes,
    environment=build_args,

    # Security settings
    read_only=True,  # Read-only filesystem
    mem_limit="1g",  # Memory limit
    cpu_quota=50000,  # CPU limit (50%)
    network_mode="bridge",  # Isolated network
    security_opt=["no-new-privileges"],
    cap_drop=["ALL"],  # Drop all capabilities
    cap_add=["CHOWN", "SETGID", "SETUID"],  # Only needed ones

    # Resource limits
    ulimits=[
        docker.types.Ulimit(name="nofile", soft=1024, hard=1024),
        docker.types.Ulimit(name="nproc", soft=512, hard=512)
    ],

    detach=True
)
```

3. **Access Control**
```python
async def verify_project_access(user_id: str, project_id: str):
    """Verify user owns project"""
    project = await supabase.table("projects")\
        .select("user_id")\
        .eq("project_id", project_id)\
        .single()\
        .execute()

    if not project.data or project.data["user_id"] != user_id:
        raise UnauthorizedError("Project not found or access denied")
```

---

## 6. Scalability & Performance

### Implementation

**1. Build Queue System**
```python
class BuildQueue:
    """Distributed build queue with Redis"""

    async def enqueue_build(
        self,
        project_id: str,
        priority: int = 5  # 1-10, higher = more important
    ):
        """Add build to priority queue"""
        await redis.zadd(
            "build_queue",
            {project_id: priority}
        )

    async def process_builds(self, max_concurrent: int = 5):
        """Process builds with concurrency limit"""
        semaphore = asyncio.Semaphore(max_concurrent)

        while True:
            # Get highest priority build
            builds = await redis.zrevrange("build_queue", 0, 0)

            if not builds:
                await asyncio.sleep(1)
                continue

            project_id = builds[0]

            async with semaphore:
                await self._run_build(project_id)
                await redis.zrem("build_queue", project_id)
```

**2. Result Caching**
```python
from functools import lru_cache
import hashlib

class LLMCache:
    """Cache LLM responses"""

    async def get_or_generate(
        self,
        prompt: str,
        model: str
    ) -> str:
        """Get from cache or generate new"""

        # Create cache key
        cache_key = hashlib.sha256(
            f"{model}:{prompt}".encode()
        ).hexdigest()

        # Try cache
        cached = await redis.get(f"llm_cache:{cache_key}")
        if cached:
            metrics.llm_cache_hits.inc()
            return cached

        # Generate
        response = await llm.ainvoke(prompt)

        # Cache for 1 hour
        await redis.setex(
            f"llm_cache:{cache_key}",
            3600,
            response
        )

        metrics.llm_cache_misses.inc()
        return response
```

---

## 7. User Experience & Communication

### Implementation

**Enhanced Progress Streaming**
```python
class ProgressTracker:
    """Track and estimate task progress"""

    async def stream_progress(
        self,
        tasks: List[Task]
    ):
        """Stream progress with ETA"""

        total_tasks = len(tasks)
        start_time = time.time()

        for i, task in enumerate(tasks):
            # Estimate remaining time
            if i > 0:
                elapsed = time.time() - start_time
                avg_time_per_task = elapsed / i
                remaining_tasks = total_tasks - i
                eta_seconds = int(avg_time_per_task * remaining_tasks)
            else:
                eta_seconds = None

            # Send progress update
            yield json.dumps({
                "type": "progress",
                "data": {
                    "current_task": task.description,
                    "progress_percent": int((i / total_tasks) * 100),
                    "completed_tasks": i,
                    "total_tasks": total_tasks,
                    "eta_seconds": eta_seconds,
                    "cancellable": True
                }
            })

            # Execute task
            result = await self._execute_task(task)

            yield json.dumps({
                "type": "task_complete",
                "data": {
                    "task": task.description,
                    "success": result.success,
                    "summary": result.summary
                }
            })
```

---

## 8-11. Remaining Sections (Summary)

Due to space constraints, here are the key implementations for the remaining sections:

### 8. Data Persistence & Backup
- **Audit logging**: Every agent action logged
- **Backup strategy**: Daily Supabase backups to S3
- **Disaster recovery**: Point-in-time recovery
- **Data export**: User can download all their data

### 9. Cost Optimization
- **Token budgets**: Per-user monthly limits
- **Model selection**: Use cheaper models when possible
- **Response caching**: Semantic caching with Redis
- **Prompt optimization**: Shorter, more efficient prompts

### 10. Preview & Deployment
- **Incremental builds**: Only rebuild changed files
- **Build caching**: Cache node_modules, dependencies
- **Fast previews**: Hot reload, instant updates
- **Health checks**: Verify deployment works

### 11. Analytics & Learning
- **Performance tracking**: Log all agent decisions
- **A/B testing**: Test different prompts
- **User feedback**: Collect ratings on outputs
- **Continuous improvement**: Use data to improve prompts

---

## 12. Implementation Roadmap

### Phase 1: Foundation (Weeks 1-2) - CRITICAL
**Goal:** Observability + Error Handling

- [ ] Week 1: Observability
  - Set up structured logging
  - Deploy Prometheus + Grafana
  - Add tracing with OpenTelemetry
  - Configure Sentry

- [ ] Week 2: Error Handling
  - Create exception hierarchy
  - Implement retry strategies
  - Add circuit breakers
  - User-friendly error messages

**Success Criteria:**
- All requests have trace IDs
- Dashboards show real-time metrics
- Errors captured with full context

### Phase 2: Protection (Weeks 3-4) - CRITICAL
**Goal:** Rate Limiting + Security

- [ ] Week 3: Rate Limiting
  - Deploy Redis
  - Implement rate limiter
  - Add quota management
  - Create admin dashboard

- [ ] Week 4: Security
  - Secret scanning
  - Code validation
  - Enhanced Docker sandboxing
  - Access control

**Success Criteria:**
- 0 service disruptions from abuse
- No secrets committed
- All code scanned before execution

### Phase 3: Quality (Weeks 5-6) - HIGH PRIORITY
**Goal:** Testing + Cost Control

- [ ] Week 5: Testing
  - Unit tests (70% coverage)
  - Integration tests
  - E2E test suite
  - LLM output validation

- [ ] Week 6: Cost Optimization
  - Token budgets
  - Model selection logic
  - Response caching
  - Cost tracking

**Success Criteria:**
- >80% test coverage
- Build success rate >95%
- Cost per request reduced 40%

### Phase 4: Scale (Weeks 7-8) - HIGH PRIORITY
**Goal:** Performance + Reliability

- [ ] Week 7: Performance
  - Build queue system
  - Result caching
  - Parallel execution
  - Database optimization

- [ ] Week 8: Data Persistence
  - Audit logging
  - Backup strategy
  - Disaster recovery
  - Data export

**Success Criteria:**
- Average latency reduced 60%
- Zero data loss
- Recovery time <4 hours

### Phase 5: Experience (Weeks 9-10) - MEDIUM PRIORITY
**Goal:** UX + Analytics

- [ ] Week 9: UX Improvements
  - Progress tracking
  - ETA estimation
  - Cancellation support
  - Preview improvements

- [ ] Week 10: Analytics
  - Performance tracking
  - A/B testing framework
  - User feedback system
  - Improvement loops

**Success Criteria:**
- User satisfaction >4.5/5
- Task cancellation works 100%
- Data-driven improvements deployed

### Phase 6: Polish (Weeks 11-12) - LOW PRIORITY
**Goal:** Deployment + Documentation

- [ ] Week 11: Preview Infrastructure
  - Incremental builds
  - Build caching
  - Fast previews
  - Health checks

- [ ] Week 12: Documentation & Training
  - API documentation
  - Runbooks for incidents
  - Team training
  - Production readiness review

**Success Criteria:**
- Build time <30s
- All systems documented
- Team trained on tools

---

## Success Metrics Summary

### Performance
- [ ] Simple edits: <1 minute (from 10 min)
- [ ] Features: <5 minutes (from 20-30 min)
- [ ] PRDs: <15 minutes (from 60+ min)
- [ ] Build success rate: >95%

### Reliability
- [ ] Uptime: >99.9%
- [ ] Error rate: <1%
- [ ] Data loss: 0%
- [ ] Mean time to recovery: <4 hours

### Security
- [ ] Secrets committed: 0
- [ ] Security incidents: 0
- [ ] Code scanned: 100%
- [ ] Access violations: 0

### Cost
- [ ] Cost per request: -40%
- [ ] Token usage efficiency: +30%
- [ ] Infrastructure cost: -20%

### Quality
- [ ] Test coverage: >80%
- [ ] User satisfaction: >4.5/5
- [ ] Bug escape rate: <5%

---

## Appendix: Technology Stack

### Observability
- **Logging**: structlog, Elasticsearch
- **Metrics**: Prometheus, Grafana
- **Tracing**: OpenTelemetry, Jaeger
- **Errors**: Sentry

### Infrastructure
- **Cache**: Redis
- **Queue**: Redis, Celery (optional)
- **Database**: Supabase (PostgreSQL)
- **Container**: Docker

### Testing
- **Unit**: pytest
- **Integration**: pytest + httpx
- **E2E**: Playwright
- **Load**: Locust

### Security
- **Secrets**: git-secrets, detect-secrets
- **SAST**: Bandit, ESLint security plugins
- **Container**: Docker security best practices

---

**END OF PRODUCTION READINESS PLAN**

This plan transforms Cognix from an MVP to a production-ready platform comparable to Lovable. Implementation should be parallelized across multiple engineers to hit the 10-12 week timeline.
