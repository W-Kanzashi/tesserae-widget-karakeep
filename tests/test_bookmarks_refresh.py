"""Seam 1: Refresh (TTL vs "With dashboard" vs fresh) and resilience (stale payloads)."""
from __future__ import annotations

import time

import pytest


@pytest.fixture
def clock(monkeypatch):
    """A controllable wall clock (seconds since the epoch)."""
    now = [time.time()]
    monkeypatch.setattr(time, "time", lambda: now[0])

    def advance(seconds: float) -> None:
        now[0] += seconds
    return advance


def _hits(fake_karakeep) -> int:
    return sum(r["path"] == "/api/v1/bookmarks" for r in fake_karakeep.requests)


def test_with_dashboard_fetches_on_every_render(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    host.fetch({})
    host.fetch({"refresh": "dashboard"})

    assert _hits(fake_karakeep) == 2


@pytest.mark.parametrize("minutes", ["5", "15", "60"])
def test_a_refresh_interval_serves_cached_bookmarks_until_it_expires(host, fake_karakeep, clock, minutes):
    host.add_instance("Home", fake_karakeep.base_url)
    first = host.fetch({"refresh": minutes})

    clock(int(minutes) * 60 - 5)
    again = host.fetch({"refresh": minutes})
    assert _hits(fake_karakeep) == 1
    assert again == first
    assert "stale" not in again

    clock(10)
    host.fetch({"refresh": minutes})
    assert _hits(fake_karakeep) == 2


def test_fresh_render_bypasses_the_refresh_interval(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)
    host.fetch({"refresh": "60"})

    host.fetch({"refresh": "60"}, ctx={"fresh": True})

    assert _hits(fake_karakeep) == 2


def _break(fake_karakeep, how: str) -> None:
    if how == "unreachable":  # Karakeep goes down: connection refused
        fake_karakeep.shutdown()
        fake_karakeep.server_close()
    else:  # the API Key was revoked
        fake_karakeep.api_key = "rotated"


@pytest.mark.parametrize("refresh", ["dashboard", "5"])
@pytest.mark.parametrize("how", ["unreachable", "unauthorized"])
def test_a_failed_fetch_serves_the_last_good_bookmarks_marked_stale_with_their_age(
        host, fake_karakeep, clock, refresh, how):
    host.add_instance("Home", fake_karakeep.base_url)
    good = host.fetch({"refresh": refresh})
    assert "stale" not in good

    clock(2 * 3600)
    _break(fake_karakeep, how)
    out = host.fetch({"refresh": refresh})

    assert "error" not in out
    assert out["items"] == good["items"]
    assert out["stale"]["age_s"] == 7200
    assert out["stale"]["error_code"] == how


def test_last_good_payload_is_kept_in_the_widget_data_dir_without_the_api_key(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)
    host.fetch({})

    data_dir = host.registry.get("karakeep_bookmarks").data_dir
    files = [p for p in data_dir.iterdir() if p.is_file()]
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert "good-key" not in text


def test_each_cell_keeps_its_own_last_good_payload(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)
    host.fetch({"source": "all"})
    fake_karakeep.api_key = "rotated"

    out = host.fetch({"source": "favourites"})

    assert out["error_code"] == "unauthorized"


@pytest.mark.parametrize("how", ["unreachable", "unauthorized"])
def test_with_nothing_cached_a_failure_is_an_error_card(host, fake_karakeep, how):
    host.add_instance("Home", fake_karakeep.base_url)
    _break(fake_karakeep, how)

    out = host.fetch({})

    assert out["error_code"] == how  # client.js: "Can't reach Karakeep" / "API key rejected"
    assert "items" not in out and "stale" not in out


def test_configuration_errors_are_never_hidden_behind_old_bookmarks(host, fake_karakeep):
    fake_karakeep.route("/api/v1/lists/l1", {"id": "l1", "name": "Reading"})
    fake_karakeep.route("/api/v1/lists/l1/bookmarks", fixture_name="GET_bookmarks_page1")
    home = host.add_instance("Home", fake_karakeep.base_url)
    host.add_instance("Work", fake_karakeep.base_url)  # never a fallback for a removed Instance
    options = {"instance": home, "source": "list", "list_id": "l1"}
    host.fetch(options)

    fake_karakeep.route("/api/v1/lists/l1", status=404, text="List not found")
    assert host.fetch(options)["error_code"] == "list_missing"

    assert host.client.post(f"/plugins/karakeep_core/instances/{home}/delete").status_code in (302, 303)
    out = host.fetch(options)
    assert out["error_code"] == "instance_missing"
    assert "items" not in out


def test_a_timed_out_fetch_serves_the_last_good_bookmarks_marked_stale(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)
    good = host.fetch({})
    fake_karakeep.route("/api/v1/bookmarks", fixture_name="GET_bookmarks_page1", delay=5.0)

    out = host.fetch({})

    assert out["items"] == good["items"]
    assert out["stale"]["error_code"] == "unreachable"


def test_refresh_is_an_advanced_option_defaulting_to_with_dashboard(host):
    (opt,) = [o for o in host.registry.get("karakeep_bookmarks").manifest["cell_options"]
              if o["name"] == "refresh"]
    assert opt["type"] == "select" and opt.get("advanced") is True
    assert opt["default"] == "dashboard"
    assert [(c["value"], c["label"]) for c in opt["choices"]] == [
        ("dashboard", "With dashboard"), ("5", "5 minutes"), ("15", "15 minutes"), ("60", "60 minutes")]
