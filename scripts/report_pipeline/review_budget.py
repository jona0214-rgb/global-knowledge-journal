"""Per-run budget guard. Estimates are deliberately conservative, not a billing guarantee."""
from __future__ import annotations
import contextvars
import json
import math
import os
import time
from dataclasses import dataclass, field

from .api_usage import LEDGER, stage_for

ACTIVE = contextvars.ContextVar("journal_budget", default=None)
OPERATION = contextvars.ContextVar("journal_budget_operation", default="")


class BudgetExceeded(RuntimeError):
    code = "report_review_budget_exhausted"
    def __init__(self, reason, stage):
        super().__init__(f"Report API budget blocked: {reason} ({stage})")
        self.field = stage
        self.reason = reason


@dataclass
class RunBudget:
    limit: int = 400_000
    reserve: int = 60_000
    time_seconds: int = 2100
    max_repair_calls: int = 6
    started: float = field(default_factory=time.monotonic)
    repair_started: bool = False
    final_repair_started: bool = False
    repair_calls: int = 0
    final_repair_calls: int = 0
    max_final_repair_calls: int = 2
    currently_final_repair: bool = False

    @classmethod
    def from_env(cls):
        result = cls(limit=int(os.getenv("REPORT_API_TOKEN_BUDGET","400000")),
                     reserve=int(os.getenv("REPORT_API_REPAIR_RESERVE","60000")),
                     time_seconds=int(os.getenv("REPORT_API_TIME_BUDGET_SECONDS","2100")),
                     max_repair_calls=int(os.getenv("REPORT_API_CLAIM_REPAIR_CALLS","6")))
        if not 0 < result.reserve < result.limit or result.time_seconds<=0 or result.max_repair_calls<=0:
            raise ValueError("invalid report API budget configuration")
        return result

    @staticmethod
    def estimate(kwargs):
        # Include schema, input, tools, and output ceiling; server overhead and
        # provider-side tool tokens may differ. Measured usage is authoritative.
        input_bytes=len(json.dumps(kwargs,ensure_ascii=False,default=str).encode("utf-8"))
        return math.ceil(input_bytes/2.5)+int(kwargs.get("max_output_tokens") or 4096)+512

    @staticmethod
    def used():
        return int(sum(e.get("total_tokens",0) for e in LEDGER.entries))

    def begin_repair(self, *, final=False):
        """Early prose/general repair must not consume the separate final
        repair reserve. Only a final-gate rejection unlocks it for repair."""
        self.repair_started=True
        self.currently_final_repair=final
        if final:self.final_repair_started=True

    def reserved_for(self, stage):
        if self.final_repair_started:
            # After final repair has begun, review may use the reserve.
            # Each further patch still leaves bounded headroom to recheck it.
            return min(35_000,self.reserve) if stage in {"claim_repair","quotation_repair"} else 0
        if stage=="final_quality_review":
            return self.reserve
        # Even after an early repair, retain recheck headroom; never
        # silently remove all reserves before the final gate.
        return min(35_000,self.reserve) if self.repair_started else self.reserve

    def before(self, stage, request):
        is_repair=stage in {"claim_repair","quotation_repair"}
        reserve=self.reserved_for(stage)
        estimate=self.estimate(request)
        used=self.used()
        reason=None
        if time.monotonic()-self.started>=self.time_seconds:
            reason="time_limit"
        elif is_repair and ((self.currently_final_repair and self.final_repair_calls>=self.max_final_repair_calls) or
                            (not self.currently_final_repair and self.repair_calls>=self.max_repair_calls)):
            reason="repair_call_limit"
        elif used+estimate+reserve>self.limit:
            reason="estimated_token_limit"
        print("Report API budget: "+json.dumps({"stage":stage,"used":used,"request_estimate":estimate,
              "reserved":reserve,"limit":self.limit,"repair_calls":self.repair_calls,
              "final_repair_started":self.final_repair_started,"final_repair_calls":self.final_repair_calls,
              "decision":reason or "allow"}))
        if reason:
            raise BudgetExceeded(reason,stage)
        if is_repair:
            if self.currently_final_repair:self.final_repair_calls+=1
            else:self.repair_calls+=1
            if stage=="claim_repair":self.repair_started=True

    def after(self, stage):
        if self.used()>self.limit:
            raise BudgetExceeded("measured_token_limit",stage)
        if time.monotonic()-self.started>=self.time_seconds:
            raise BudgetExceeded("time_limit",stage)


class BudgetedResponses:
    def __init__(self, responses, budget):
        self._responses=responses
        self._budget=budget
    def create(self, **kwargs):
        self._budget.before(stage_for(OPERATION.get()),kwargs)
        return self._responses.create(**kwargs)
    def __getattr__(self,name):
        return getattr(self._responses,name)


class BudgetedClient:
    def __init__(self,client,budget):
        self._client=client
        self.responses=BudgetedResponses(client.responses,budget)
    def __getattr__(self,name):
        return getattr(self._client,name)
