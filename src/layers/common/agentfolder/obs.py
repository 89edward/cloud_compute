"""Structured logging and CloudWatch metrics.

Two rules are enforced here rather than left to call sites:

* Survey text, management tokens, API keys and signed URLs are never logged.
  `safe_fields` drops anything whose key is not on the allow list.
* Metrics are emitted as CloudWatch Embedded Metric Format (EMF) log lines, so
  no `PutMetricData` permission or extra API call is needed.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from typing import Any

LOGGER = logging.getLogger("agentfolder")
if not LOGGER.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    LOGGER.addHandler(_handler)
LOGGER.setLevel(os.environ.get("LOG_LEVEL", "INFO"))
LOGGER.propagate = False

METRIC_NAMESPACE = os.environ.get("METRIC_NAMESPACE", "AgentFolderMaker")

# Only these keys may appear in a log line. Everything else is dropped, which
# keeps survey answers, tokens and signed URLs out of CloudWatch by default.
ALLOWED_FIELDS = frozenset(
    {
        "event",
        "requestId",
        "version",
        "function",
        "route",
        "status",
        "mode",
        "errorClass",
        "errorCode",
        "durationMs",
        "modelId",
        "provider",
        "promptVersion",
        "attempt",
        "inputTokens",
        "outputTokens",
        "referenceCount",
        # X-5 참고 자료 기록. 개수 · 바이트 · 형식별 개수만이다.
        # 파일 이름과 내용은 어느 항목에도 들어가지 않는다.
        "referenceMissing",
        "referenceDuplicates",
        "referenceBytes",
        "referenceKinds",
        "uploadCount",
        "uploadBytes",
        "toolCount",
        "retry",
        "idempotentReplay",
        "recovered",
        "zipBytes",
        "dailyCount",
        "reason",
    }
)


def safe_fields(fields: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in fields.items() if k in ALLOWED_FIELDS and v is not None}


def log(event: str, **fields: Any) -> None:
    payload = {"event": event, **safe_fields(fields)}
    LOGGER.info(json.dumps(payload, ensure_ascii=False))


def log_error(event: str, **fields: Any) -> None:
    payload = {"event": event, **safe_fields(fields)}
    LOGGER.error(json.dumps(payload, ensure_ascii=False))


def metric(
    name: str,
    value: float,
    unit: str = "Count",
    *,
    dimensions: dict[str, str] | None = None,
    **fields: Any,
) -> None:
    """Emit one EMF metric line."""
    dims = {k: str(v) for k, v in (dimensions or {}).items() if v is not None}
    payload: dict[str, Any] = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": METRIC_NAMESPACE,
                    "Dimensions": [list(dims.keys())] if dims else [[]],
                    "Metrics": [{"Name": name, "Unit": unit}],
                }
            ],
        },
        name: value,
        **dims,
        **safe_fields(fields),
    }
    LOGGER.info(json.dumps(payload, ensure_ascii=False))


class Timer:
    """`with Timer() as t: ...` then read `t.ms`."""

    def __enter__(self) -> "Timer":
        self._start = time.monotonic()
        self.ms = 0
        return self

    def __exit__(self, *exc: Any) -> None:
        self.ms = int((time.monotonic() - self._start) * 1000)
