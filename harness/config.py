import os

# Fail-closed defaults: unless HARNESS_ENV explicitly says development/test,
# the harness behaves like production — no demo payment aggregators seeded,
# no known-default signing key, and the data region must be set explicitly.
DEV_ENVS = {"dev", "development", "test"}


def harness_env() -> str:
    return os.environ.get("HARNESS_ENV", "production").strip().lower()


def is_dev_env() -> bool:
    return harness_env() in DEV_ENVS
