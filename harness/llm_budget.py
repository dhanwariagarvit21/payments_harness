import os
from datetime import date

from harness import db


class BudgetExceeded(RuntimeError):
    pass


def max_calls_per_day() -> int:
    return int(os.environ.get("HARNESS_LLM_MAX_CALLS_PER_DAY", "100"))


def check_allowed():
    if db.llm_calls_on(date.today().isoformat()) >= max_calls_per_day():
        raise BudgetExceeded("daily LLM call cap reached")


def record(model, usage):
    db.log_llm_usage(date.today().isoformat(), model,
                     getattr(usage, "input_tokens", 0), getattr(usage, "output_tokens", 0))