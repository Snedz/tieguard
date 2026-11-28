"""Human approve token seam — no mutating Flagsmith calls without a token."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, TypeVar, Union

T = TypeVar("T")


@dataclass(frozen=True)
class DryRunResult:
    dry_run: bool
    action: str
    payload: Any

    def to_dict(self) -> dict[str, Any]:
        return {"dry_run": True, "action": self.action, "payload": self.payload}


GateResult = Union[DryRunResult, T]


def with_human_gate(
    action: str,
    dry_run_payload: Any,
    execute: Callable[[], T],
    *,
    approve_token: str | None = None,
) -> GateResult[T]:
    if not approve_token:
        return DryRunResult(dry_run=True, action=action, payload=dry_run_payload)
    return execute()