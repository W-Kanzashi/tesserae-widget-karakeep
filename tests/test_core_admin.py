"""Seam 2: karakeep_core's admin page (Flask test client) and its public lookup functions."""
from __future__ import annotations

import json

import pytest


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


# --------------------------------------------------------------------------- edit / rename / delete

def test_renaming_an_instance_keeps_its_id_key_and_cells_working(host, fake_karakeep):
    iid = host.add_instance("Home", fake_karakeep.base_url)

    r = host.client.post(f"/plugins/karakeep_core/instances/{iid}",
                         data={"name": "Living room", "base_url": fake_karakeep.base_url, "api_key": ""})

    assert r.status_code == 302
    with host.app.app_context():
        assert _core(host).server_module.list_instances() == [
            {"id": iid, "name": "Living room", "base_url": fake_karakeep.base_url}]
    out = host.fetch({"instance": iid})  # blank key on edit kept the stored good-key
    assert out["instance"] == "Living room"
    assert "error_code" not in out


def test_a_new_key_on_edit_replaces_the_stored_one(host):
    iid = host.add_instance("Home", "http://h", "old-key")
    host.client.post(f"/plugins/karakeep_core/instances/{iid}",
                     data={"name": "Home", "base_url": "http://h", "api_key": "new-key"})
    with host.app.app_context():
        assert _core(host).server_module.get_instance(iid)["api_key"] == "new-key"


def test_deleting_an_instance_leaves_the_others_and_breaks_its_cells_explicitly(host, fake_karakeep):
    home = host.add_instance("Home", fake_karakeep.base_url)
    work = host.add_instance("Work", fake_karakeep.base_url)

    r = host.client.post(f"/plugins/karakeep_core/instances/{home}/delete")

    assert r.status_code == 302
    with host.app.app_context():
        assert [i["id"] for i in _core(host).server_module.list_instances()] == [work]
    assert host.fetch({"instance": home})["error_code"] == "instance_missing"
    assert host.fetch({"instance": work})["instance"] == "Work"


def test_editing_or_deleting_an_unknown_instance_is_404(host):
    assert host.client.post("/plugins/karakeep_core/instances/nope",
                            data={"name": "x", "base_url": "http://h"}).status_code == 404
    assert host.client.post("/plugins/karakeep_core/instances/nope/delete").status_code == 404


# --------------------------------------------------------------------------- admin page

def test_admin_page_offers_edit_and_delete_without_echoing_the_key(host):
    iid = host.add_instance("Home", "http://192.168.1.20:3000", "s3cret-key-zq")

    page = host.client.get("/plugins/karakeep_core/").get_data(as_text=True)

    assert f'action="/plugins/karakeep_core/instances/{iid}"' in page
    assert f'action="/plugins/karakeep_core/instances/{iid}/delete"' in page
    assert f'action="/plugins/karakeep_core/instances/{iid}/test"' in page
    assert 'value="Home"' in page  # name and URL are prefilled for editing
    assert "s3cret" not in page and "key-zq" not in page  # the key is never rendered, not even masked
    assert "leave blank to keep" in page.lower()


def test_admin_page_explains_the_read_only_key_scopes(host):
    page = host.client.get("/plugins/karakeep_core/").get_data(as_text=True)
    for scope in ("bookmarks:read", "lists:read", "tags:read", "feeds:read", "assets:read"):
        assert scope in page


# --------------------------------------------------------------------------- test connection

def _test_connection(host, iid):
    r = host.client.post(f"/plugins/karakeep_core/instances/{iid}/test", follow_redirects=True)
    assert r.status_code == 200
    return r.get_data(as_text=True)


def test_test_connection_ok_uses_a_one_bookmark_read(host, fake_karakeep):
    iid = host.add_instance("Home", fake_karakeep.base_url)

    page = _test_connection(host, iid)

    assert 'class="flash flash--ok"' in page
    assert "Connected to Home" in page
    (req,) = fake_karakeep.requests
    assert (req["path"], req["query"].get("limit"), req["auth"]) == ("/api/v1/bookmarks", "1", "Bearer good-key")


def test_test_connection_reports_an_unreachable_server(host):
    import socket
    with socket.socket() as s:  # a port nothing listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    iid = host.add_instance("Home", f"http://127.0.0.1:{port}")

    page = _test_connection(host, iid)

    assert 'class="flash flash--error"' in page
    assert "Can&#39;t reach Home" in page
    assert "rejected" not in page
    assert "the Karakeep Instance is up" in page  # GLOSSARY: Instance, not "server"
    assert "server is up" not in page


def test_test_connection_reports_a_rejected_key(host, fake_karakeep):
    iid = host.add_instance("Home", fake_karakeep.base_url, api_key="wrong-key")

    page = _test_connection(host, iid)

    assert 'class="flash flash--error"' in page
    assert "API Key was rejected" in page
    assert "reach" not in page
    assert "wrong-key" not in page  # the key never reaches the browser


def test_test_connection_reports_a_key_missing_a_scope(host, fake_karakeep):
    fake_karakeep.route("/api/v1/bookmarks", status=403,
                        text="API key is missing required scope: bookmarks:read")
    iid = host.add_instance("Home", fake_karakeep.base_url)

    page = _test_connection(host, iid)

    assert 'class="flash flash--warn"' in page
    assert "missing a scope" in page and "bookmarks:read" in page
    assert "rejected" not in page


def test_test_connection_on_an_unknown_instance_is_404(host):
    assert host.client.post("/plugins/karakeep_core/instances/nope/test").status_code == 404


# --------------------------------------------------------------------------- base URL normalisation


@pytest.mark.parametrize("typed", [
    "http://192.168.1.20:3000",
    "http://192.168.1.20:3000/",
    "http://192.168.1.20:3000/api/v1",
    "http://192.168.1.20:3000/api/v1/",
    "  http://192.168.1.20:3000/api  ",
])
def test_base_url_is_normalised_on_add_and_edit(host, typed):
    iid = host.add_instance("Home", typed)
    with host.app.app_context():
        assert _core(host).server_module.list_instances()[0]["base_url"] == "http://192.168.1.20:3000"

    host.client.post(f"/plugins/karakeep_core/instances/{iid}",
                     data={"name": "Home", "base_url": typed.replace("192.168.1.20", "10.0.0.5"), "api_key": "good-key"})
    with host.app.app_context():
        assert _core(host).server_module.list_instances()[0]["base_url"] == "http://10.0.0.5:3000"


def test_changing_instance_origin_requires_reentering_api_key(host):
    iid = host.add_instance("Home", "http://192.168.1.20:3000", "s3cret")
    r = host.client.post(f"/plugins/karakeep_core/instances/{iid}",
                         data={"name": "Home", "base_url": "https://attacker.example", "api_key": ""},
                         follow_redirects=True)
    assert "Re-enter the API Key" in r.get_data(as_text=True)
    with host.app.app_context():
        assert _core(host).server_module.list_instances()[0]["base_url"] == "http://192.168.1.20:3000"


@pytest.mark.parametrize("bad", ["http://h:abc", "http://169.254.169.254", "http://0.0.0.0:3000", "http://user:pass@h"])
def test_base_url_rejects_bad_ports_metadata_and_userinfo(host, bad):
    r = host.client.post("/plugins/karakeep_core/instances",
                         data={"name": "Home", "base_url": bad, "api_key": "k"}, follow_redirects=True)
    assert "http://" in r.get_data(as_text=True)
    with host.app.app_context():
        assert _core(host).server_module.list_instances() == []


def test_api_key_rejects_control_characters(host):
    r = host.client.post("/plugins/karakeep_core/instances",
                         data={"name": "Home", "base_url": "http://192.168.1.20:3000", "api_key": "bad\r\nkey"},
                         follow_redirects=True)
    assert "printable ASCII" in r.get_data(as_text=True)
    with host.app.app_context():
        assert _core(host).server_module.list_instances() == []


def test_normalised_base_url_keeps_a_subpath(host):
    host.add_instance("Home", "https://example.org/karakeep/api/v1/")
    with host.app.app_context():
        assert _core(host).server_module.list_instances()[0]["base_url"] == "https://example.org/karakeep"


@pytest.mark.parametrize("bad", ["192.168.1.20:3000", "ftp://h", "http://", "javascript:alert(1)"])
def test_base_url_must_be_http_or_https(host, bad):
    r = host.client.post("/plugins/karakeep_core/instances",
                         data={"name": "Home", "base_url": bad, "api_key": "k"}, follow_redirects=True)
    assert "http://" in r.get_data(as_text=True)  # the warning shows the expected form
    with host.app.app_context():
        assert _core(host).server_module.list_instances() == []


# --------------------------------------------------------------------------- the cell's Instance dropdown

def test_instance_dropdown_follows_renames_and_removals_by_id(host):
    widget = host.registry.get("karakeep_bookmarks").server_module
    home = host.add_instance("Home", "http://h")
    work = host.add_instance("Work", "http://w")

    host.client.post(f"/plugins/karakeep_core/instances/{work}",
                     data={"name": "Office", "base_url": "http://w", "api_key": ""})
    host.client.post(f"/plugins/karakeep_core/instances/{home}/delete")

    with host.app.app_context():
        assert widget.choices("instances", options={"instance": work}) == [{"value": work, "label": "Office"}]


def test_instance_cell_option_is_fed_by_the_core_and_defaults_to_the_first_instance(host):
    (opt,) = [o for o in host.registry.get("karakeep_bookmarks").manifest["cell_options"]
              if o["name"] == "instance"]
    assert (opt["type"], opt["choices_from"], opt["default"]) == ("select", "instances", "")
    assert "first Instance" in opt["help"]  # "" means "the first Instance" in fetch()


def test_instances_file_holding_api_keys_is_never_readable_by_others(host, monkeypatch):
    """0600 from the moment the file exists, not chmod-ed after a world-readable create."""
    import os
    import stat

    seen: list[tuple[str, int]] = []
    real_chmod, real_replace = os.chmod, os.replace

    def spy(fn):
        def wrapper(path, *args, **kwargs):
            if os.path.exists(path):
                seen.append((str(path), stat.S_IMODE(os.stat(path).st_mode)))
            return fn(path, *args, **kwargs)
        return wrapper

    monkeypatch.setattr(os, "chmod", spy(real_chmod))
    monkeypatch.setattr(os, "replace", spy(real_replace))
    old_umask = os.umask(0)  # a permissive host umask must not matter
    try:
        host.add_instance("Home", "http://192.168.1.20:3000", "s3cret")
    finally:
        os.umask(old_umask)

    path = _core(host).data_dir / "instances.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert seen and all(mode == 0o600 for _, mode in seen), seen
