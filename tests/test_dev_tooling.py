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
    for name in ("lists", "tags", "feeds"):  # the dropdown tests read these
        fake_karakeep.route(f"/api/v1/{name}", fixture_name=f"GET_{name}")
    r = _pytest(INTEGRATION, KARAKEEP_URL=fake_karakeep.base_url, KARAKEEP_API_KEY=GOOD_KEY)

    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed" in r.stdout and "skipped" not in r.stdout
    assert any(req["auth"] == f"Bearer {GOOD_KEY}" for req in fake_karakeep.requests)


def test_integration_tests_fail_loudly_when_the_instance_rejects_the_key(fake_karakeep):
    r = _pytest(INTEGRATION, KARAKEEP_URL=fake_karakeep.base_url, KARAKEEP_API_KEY="wrong")

    assert r.returncode == 1
    assert "unauthorized" in r.stdout


# --------------------------------------------------------------------------- dev preview helper

SIZES = ["xs", "sm", "md", "lg"]
PAGE1_TITLES = ["Zero-cost abstractions in practice", "Pick up the parcels from the depot", "IMG_2041.jpg"]


def _preview(*args: str, **extra: str) -> subprocess.CompletedProcess:
    return _run(["tools/dev_preview.py", *args], **extra)


def test_dev_preview_prints_the_payload_of_every_size_from_the_instance(fake_karakeep):
    r = _preview(KARAKEEP_URL=fake_karakeep.base_url, KARAKEEP_API_KEY=GOOD_KEY)

    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert list(out) == SIZES
    assert out["xs"]["display"] == "count"  # xs cells always show Count
    for size in SIZES[1:]:
        assert [i["title"] for i in out[size]["items"]] == PAGE1_TITLES
    assert {req["auth"] for req in fake_karakeep.requests} == {f"Bearer {GOOD_KEY}"}


def test_dev_preview_renders_one_size_with_the_given_cell_options(fake_karakeep):
    r = _preview("--size", "sm", "--opts", '{"instance": "no-such-id"}',
                 KARAKEEP_URL=fake_karakeep.base_url, KARAKEEP_API_KEY=GOOD_KEY)

    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"sm": {"error": "This Karakeep Instance no longer exists.",
                                           "error_code": "instance_missing"}}


def test_dev_preview_explains_the_variables_when_they_are_unset():
    r = _preview()

    assert r.returncode == 2
    assert "KARAKEEP_URL" in r.stderr and "KARAKEEP_API_KEY" in r.stderr
    assert r.stdout == ""


def _core_instances(data_root: Path) -> list[dict]:
    from conftest import load_server

    return load_server("karakeep_core").list_instances(data_dir=data_root / "plugins" / "karakeep_core")


def _render_urls(stdout: str) -> list[str]:
    return [line for line in stdout.splitlines() if "/_test/render?" in line]


def test_dev_preview_adds_the_instance_to_a_tesserae_data_root_and_prints_render_urls(
        fake_karakeep, tmp_path):
    r = _preview("--tesserae-data-root", str(tmp_path),
                 KARAKEEP_URL=fake_karakeep.base_url, KARAKEEP_API_KEY=GOOD_KEY)

    assert r.returncode == 0, r.stderr
    (inst,) = _core_instances(tmp_path)
    assert inst["base_url"] == fake_karakeep.base_url
    urls = _render_urls(r.stdout)
    assert [u.split("&size=")[1].split("&")[0] for u in urls] == SIZES
    for url in urls:
        assert url.startswith("http://127.0.0.1:8765/_test/render?plugin=karakeep_bookmarks&size=")
        assert f"%22instance%22%3A%20%22{inst['id']}%22" in url  # opts={"instance": id}


def test_dev_preview_reuses_the_instance_it_already_added(fake_karakeep, tmp_path):
    env = {"KARAKEEP_URL": fake_karakeep.base_url, "KARAKEEP_API_KEY": GOOD_KEY}
    first = _preview("--tesserae-data-root", str(tmp_path), **env)
    second = _preview("--tesserae-data-root", str(tmp_path), "--host", "http://pi.local:8765", **env)

    assert second.returncode == 0, second.stderr
    assert len(_core_instances(tmp_path)) == 1
    assert [u.split("?", 1)[1] for u in _render_urls(first.stdout)] == \
           [u.split("?", 1)[1] for u in _render_urls(second.stdout)]
    assert all(u.startswith("http://pi.local:8765/_test/render?") for u in _render_urls(second.stdout))


def test_dev_preview_reuses_the_instance_however_the_base_url_is_spelled(fake_karakeep, tmp_path):
    for url in (fake_karakeep.base_url, fake_karakeep.base_url + "/api/v1/"):
        r = _preview("--tesserae-data-root", str(tmp_path), KARAKEEP_URL=url, KARAKEEP_API_KEY=GOOD_KEY)
        assert r.returncode == 0, r.stderr

    assert len(_core_instances(tmp_path)) == 1
