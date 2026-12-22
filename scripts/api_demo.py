"""Run the real harness app under a demo name:

    HARNESS_ENV=development uvicorn scripts.api_demo:app --reload

This used to be a toy approve-everything endpoint. It now re-exports the
actual decision layer, so nothing in this repo approves purchases without
the mandate checks.
"""
from harness.main import app

__all__ = ["app"]
