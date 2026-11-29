"""The real-data dev tooling: opt-in integration tests and tools/dev_preview.py.

Both read ``KARAKEEP_URL`` / ``KARAKEEP_API_KEY``. These tests run them in a
subprocess with a controlled environment, pointing the variables at the fake
Karakeep, so CI checks the tooling without a real Instance.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import GOOD_KEY

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = "tests/test_integration_real.py"


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("KARAKEEP_")}
    env.update(extra)
    return env


def _run(args: list[str], **extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=ROOT, env=_env(**extra),
                          capture_output=True, text=True, timeout=60)


def _pytest(*args: str, **extra: str) -> subprocess.CompletedProcess:
    return _run(["-m", "pytest", "-q", "-rs", "-p", "no:randomly", *args], **extra)


# --------------------------------------------------------------------------- integration tests

def test_integration_tests_are_skipped_when_the_variables_are_unset():
    r = _pytest(INTEGRATION)

    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed" not in r.stdout and "skipped" in r.stdout
    assert "KARAKEEP_URL" in r.stdout  # the skip reason says how to opt in


def test_integration_tests_are_skipped_when_only_one_variable_is_set(fake_karakeep):
    r = _pytest(INTEGRATION, KARAKEEP_URL=fake_karakeep.base_url)

    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed" not in r.stdout and "skipped" in r.stdout
    assert fake_karakeep.requests == []


def test_integration_tests_run_against_the_instance_the_variables_name(fake_karakeep):
    r = _pytest(INTEGRATION, KARAKEEP_URL=fake_karakeep.base_url, KARAKEEP_API_KEY=GOOD_KEY)

    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed" in r.stdout and "skipped" not in r.stdout
    assert any(req["auth"] == f"Bearer {GOOD_KEY}" for req in fake_karakeep.requests)


def test_integration_tests_fail_loudly_when_the_instance_rejects_the_key(fake_karakeep):
    r = _pytest(INTEGRATION, KARAKEEP_URL=fake_karakeep.base_url, KARAKEEP_API_KEY="wrong")

    assert r.returncode == 1
    assert "unauthorized" in r.stdout
