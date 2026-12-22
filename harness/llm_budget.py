import os
from datetime import date

from harness import db


class BudgetExceeded(RuntimeError):
    pass


def max_calls_per_day() -> int:
    return int(os.environ.get("HARNESS_LLM_MAX_CALLS_PER_DAY", "100"))


def check_allowed():
    """Raise BudgetExceeded once today's recorded LLM calls hit the cap.

    Callers must check before every real model call (match and intake) and
    record() every attempt, so the cap is a real cost ceiling rather than
    documentation. Cached answers make no call and are not counted.
    """
    if db.llm_calls_on(date.today().isoformat()) >= max_calls_per_day():
        raise BudgetExceeded("daily LLM call cap reached")


def record(model, usage=None):
    db.log_llm_usage(date.today().isoformat(), model,
                     getattr(usage, "input_tokens", 0) or 0,
                     getattr(usage, "output_tokens", 0) or 0)
