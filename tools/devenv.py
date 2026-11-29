"""Dev-only: the real Karakeep Instance named by environment variables.

``KARAKEEP_URL`` (base URL of a Karakeep server you own) and ``KARAKEEP_API_KEY``
(an API key for it) are read here and only here: by the opt-in integration tests
(``tests/test_integration_real.py``) and ``tools/dev_preview.py``. The production
plugins never read the environment (``tests/test_no_env_reads.py`` enforces it).
"""
from __future__ import annotations

import os
from typing import Mapping, NamedTuple

URL_VAR = "KARAKEEP_URL"
KEY_VAR = "KARAKEEP_API_KEY"
HOW_TO = f"set {URL_VAR} and {KEY_VAR} to run against a real Karakeep"


class RealInstance(NamedTuple):
    base_url: str
    api_key: str


def real_instance(environ: Mapping[str, str] | None = None) -> RealInstance | None:
    """The Instance both variables name, or ``None`` unless both are non-blank."""
    env = os.environ if environ is None else environ
    url, key = (env.get(URL_VAR) or "").strip(), (env.get(KEY_VAR) or "").strip()
    return RealInstance(url, key) if url and key else None
