"""Model bounded recovery and rollback checkpoints from synthetic outcomes."""

from __future__ import annotations

from dataclasses import dataclass

from verify.steady_state import fields, integer


@dataclass(frozen=True)
class Outcome:
    outcome: str
    duration_seconds: int
    operator_stop: bool

    @classmethod
    def parse(cls, value: object) -> Outcome:
        row = fields(value, {"outcome", "duration_seconds", "operator_stop"})
        if row["outcome"] not in ("success", "failure"):
            raise ValueError("A synthetic outcome must be success or failure.")
        if not isinstance(row["operator_stop"], bool):
            raise ValueError("Operator stop must be an explicit boolean.")
        return cls(
            str(row["outcome"]), integer(row["duration_seconds"], 0, 3600), row["operator_stop"]
        )


@dataclass
class Budget:
    limit: int
    elapsed: int = 0

    def checkpoint(self, step: str, outcome: Outcome | None) -> dict[str, object]:
        remaining = self.limit - self.elapsed
        if outcome is None:
            status = "unknown"
            spent = 0
        else:
            spent = min(outcome.duration_seconds, remaining)
            if outcome.duration_seconds >= remaining:
                status = "timeout"
            elif outcome.operator_stop:
                status = "stopped"
            else:
                status = outcome.outcome
        self.elapsed += spent
        return {"step": step, "status": status, "elapsed_seconds": self.elapsed}


def rollback(
    outcomes: dict[str, Outcome], timeout_seconds: int
) -> tuple[bool, list[dict[str, object]]]:
    """Always require both modeled restoration and its independent verification."""
    budget = Budget(timeout_seconds)
    trace = [budget.checkpoint("rollback", outcomes.get("rollback"))]
    if trace[-1]["status"] != "success":
        return False, trace
    trace.append(budget.checkpoint("verify_rollback", outcomes.get("verify_rollback")))
    return trace[-1]["status"] == "success", trace
