"""Seam 2: karakeep_core's admin page (Flask test client) and its public lookup functions."""
from __future__ import annotations

import json


def _core(host):
    return host.registry.get("karakeep_core")


def test_admin_page_adds_and_lists_an_instance(host):
    r = host.client.post("/plugins/karakeep_core/instances",
                         data={"name": "Home", "base_url": "http://192.168.1.20:3000", "api_key": "s3cret"})
    assert r.status_code == 302
    page = host.client.get("/plugins/karakeep_core/").get_data(as_text=True)
    assert "Home" in page
    assert "http://192.168.1.20:3000" in page
    assert "s3cret" not in page  # API Key is write-only


def test_instances_persist_in_core_data_dir_with_stable_ids(host):
    home = host.add_instance("Home", "http://192.168.1.20:3000", "k1")
    work = host.add_instance("Work", "https://cloud.karakeep.com", "k2")
    assert home and work and home != work

    saved = json.loads((_core(host).data_dir / "instances.json").read_text())
    assert [(i["id"], i["name"], i["api_key"]) for i in saved["instances"]] == [
        (home, "Home", "k1"), (work, "Work", "k2")]

    # A freshly loaded core (e.g. after a host restart) sees the same ids.
    from conftest import load_server
    reloaded = load_server("karakeep_core")
    with host.app.app_context():
        assert [i["id"] for i in reloaded.list_instances()] == [home, work]


def test_list_instances_never_exposes_the_api_key(host):
    host.add_instance("Home", "http://h", "s3cret")
    with host.app.app_context():
        rows = _core(host).server_module.list_instances()
    assert rows[0]["name"] == "Home"
    assert "api_key" not in rows[0]
    assert "s3cret" not in json.dumps(rows)


def test_admin_page_rejects_incomplete_instances(host):
    r = host.client.post("/plugins/karakeep_core/instances",
                         data={"name": "Home", "base_url": "", "api_key": "k"}, follow_redirects=True)
    assert "required" in r.get_data(as_text=True)
    with host.app.app_context():
        assert _core(host).server_module.list_instances() == []


def test_instance_dropdown_lists_instances_through_the_widget(host):
    widget = host.registry.get("karakeep_bookmarks").server_module
    with host.app.app_context():
        empty = widget.choices("instances", options={})
    assert len(empty) == 1 and empty[0]["note"] is True and empty[0]["value"] == ""

    home = host.add_instance("Home", "http://h", "k1")
    work = host.add_instance("Work", "http://w", "k2")
    with host.app.app_context():
        rows = widget.choices("instances")
    assert rows == [{"value": home, "label": "Home"}, {"value": work, "label": "Work"}]


def test_get_instance_returns_credentials_server_side_only(host):
    iid = host.add_instance("Home", "http://h", "k1")
    with host.app.app_context():
        core = _core(host).server_module
        assert core.get_instance(iid)["api_key"] == "k1"
        assert core.get_instance("nope") is None
