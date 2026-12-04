"""Strict sample parsing and observable-window summaries for local drill evidence."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from pathlib import Path
from typing import NoReturn, cast

METRICS = ("error_rate_percent", "p95_latency_ms", "unavailable_targets")
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
SLUG = re.compile(r"[a-z][a-z0-9-]{0,47}")


def fields(value: object, expected: set[str]) -> dict[str, object]:
    if not isinstance(value, dict) or value.keys() != expected:
        raise ValueError("Object has missing or unexpected fields.")
    return cast(dict[str, object], value)


def text(value: object) -> str:
    if not isinstance(value, str) or not value.isprintable() or not 1 <= len(value.strip()) <= 128:
        raise ValueError("Text must contain 1..128 printable characters.")
    return value.strip()


def scope(service: object, environment: object) -> tuple[str, str]:
    name, env = text(service), text(environment)
    if not SLUG.fullmatch(name) or env not in {"sandbox", "staging"}:
        raise ValueError("Scope requires a canonical service and sandbox or staging environment.")
    return name, env


def timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value) or value.endswith("-00:00"):
        raise ValueError("Timestamp requires seconds and a known explicit UTC offset.")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Timestamp is invalid or outside the supported UTC range.") from exc


def number(value: object, ceiling: int = 1_000_000) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("Metrics and numeric limits must be JSON numbers.")
    try:
        result = Decimal(str(value))
        if not result.is_finite() or not 0 <= result <= ceiling:
            raise ValueError("Numeric value is nonfinite, negative, or above its allowed range.")
        rounded = result.quantize(Decimal("0.000001"))
        if result != rounded:
            raise ValueError("Numeric values support at most six decimal places.")
        return rounded.normalize() if rounded else Decimal(0)
    except (InvalidOperation, OverflowError) as exc:
        raise ValueError("Numeric value is outside the supported precision.") from exc


def integer(value: object, lower: int = 0, upper: int = 10_000) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lower <= value <= upper:
        raise ValueError("Count must be a JSON integer inside its allowed range.")
    return value


def decimal_text(value: Decimal) -> str:
    return format(value, "f")


def seconds(delta: timedelta) -> Decimal:
    return Decimal(delta.days * 86400 + delta.seconds) + Decimal(delta.microseconds) / 1_000_000


def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object field.")
        result[key] = value
    return result


def invalid_constant(value: str) -> NoReturn:
    raise ValueError("Nonfinite JSON numbers are not supported.")


def load_json(path: Path) -> object:
    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=unique_keys,
        parse_float=Decimal,
        parse_constant=invalid_constant,
    )


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    @classmethod
    def parse(cls, value: object) -> Window:
        row = fields(value, {"start", "end"})
        result = cls(timestamp(row["start"]), timestamp(row["end"]))
        if not 0 < seconds(result.end - result.start) <= 86400:
            raise ValueError("Windows must be positive and no longer than 24 hours.")
        return result


@dataclass(frozen=True)
class Sample:
    id: str
    service: str
    environment: str
    observed_at: datetime
    metrics: tuple[Decimal, Decimal, Decimal]
    monitor_healthy: bool


def samples(source: object) -> tuple[list[Sample], int]:
    if not isinstance(source, list):
        raise ValueError("Samples must be a JSON array.")
    unique: dict[str, Sample] = {}
    points: dict[tuple[str, str, datetime], tuple[tuple[Decimal, Decimal, Decimal], bool]] = {}
    for value in source:
        row = fields(
            value, {"id", "service", "environment", "observed_at", *METRICS, "monitor_healthy"}
        )
        service, environment = scope(row["service"], row["environment"])
        if not isinstance(row["monitor_healthy"], bool):
            raise ValueError("Monitor health must be an explicit boolean.")
        sample = Sample(
            text(row["id"]),
            service,
            environment,
            timestamp(row["observed_at"]),
            (
                number(row["error_rate_percent"], 100),
                number(row["p95_latency_ms"]),
                Decimal(integer(row["unavailable_targets"])),
            ),
            row["monitor_healthy"],
        )
        if sample.id in unique and unique[sample.id] != sample:
            raise ValueError("Conflicting samples share an ID.")
        key = (service, environment, sample.observed_at)
        point = (sample.metrics, sample.monitor_healthy)
        if key in points and points[key] != point:
            raise ValueError("Conflicting metrics share a scope and timestamp.")
        points[key] = point
        unique[sample.id] = sample
    return sorted(unique.values(), key=lambda item: (item.observed_at, item.id)), len(source) - len(
        unique
    )


@dataclass(frozen=True)
class Summary:
    rows: list[Sample]
    distinct_instants: int
    max_gap: Decimal
    issues: list[str]
    worst: dict[str, Decimal]

    def report(self, window: Window) -> dict[str, object]:
        return {
            "window": {
                "start_inclusive": window.start.isoformat(),
                "end_exclusive": window.end.isoformat(),
            },
            "sample_count": len(self.rows),
            "distinct_instants": self.distinct_instants,
            "coincident_samples": len(self.rows) - self.distinct_instants,
            "sample_ids": [sample.id for sample in self.rows],
            "unhealthy_sample_ids": [
                sample.id for sample in self.rows if not sample.monitor_healthy
            ],
            "max_gap_seconds": decimal_text(self.max_gap),
            "issues": self.issues,
            "worst": {key: decimal_text(value) for key, value in self.worst.items()},
        }


def summarize(rows: list[Sample], window: Window, min_samples: int, max_gap: Decimal) -> Summary:
    selected = sorted(
        (sample for sample in rows if window.start <= sample.observed_at < window.end),
        key=lambda sample: (sample.observed_at, sample.id),
    )
    instants = sorted({sample.observed_at for sample in selected})
    boundaries = [window.start, *instants, window.end]
    longest = max(seconds(right - left) for left, right in pairwise(boundaries))
    issues = []
    if not selected:
        issues.append("no_samples")
    if len(instants) < min_samples:
        issues.append("too_few_distinct_instants")
    if longest > max_gap:
        issues.append("gap_limit")
    if any(not sample.monitor_healthy for sample in selected):
        issues.append("monitor_unhealthy")
    worst = (
        {
            name: max(sample.metrics[index] for sample in selected)
            for index, name in enumerate(METRICS)
        }
        if selected
        else {}
    )
    return Summary(selected, len(instants), longest, issues, worst)
