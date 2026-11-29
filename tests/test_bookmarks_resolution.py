"""Seam 1: how fetch() resolves the cell's Instance before talking to Karakeep."""
from __future__ import annotations


def test_unknown_instance_is_an_explicit_error_never_a_fallback(host, fake_karakeep):
    host.add_instance("Home", fake_karakeep.base_url)

    out = host.fetch({"instance": "deleted-id"})

    assert out["error_code"] == "instance_missing"
    assert fake_karakeep.requests == []


def test_no_instances_yet(host):
    assert host.fetch({})["error_code"] == "not_configured"


def test_core_disabled_or_missing(host):
    host.registry.plugins.pop("karakeep_core")
    assert host.fetch({})["error_code"] == "core_missing"
