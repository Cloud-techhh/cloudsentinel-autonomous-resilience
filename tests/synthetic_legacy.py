"""Test-only trust pins for an offline, synthetic five-record audit export."""
import json
from pathlib import Path
from unittest.mock import patch

from control_plane.audit import epoch

RAW = Path(__file__).with_name("synthetic-legacy.json")
PUBLIC = "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEtJYka3Ut98MFJLsQ/GrOppMwHRR0E1baov57JF1p83Fw2gfzV7+syy8XsEUotuSg/y+JqsRQ4kKn4KD9eEHlOw=="
FILE = "c93e891de1f16472eda49eacb498ee1aab536316dab69ffe7c930c7a30426fd5"
CHAIN = "f120bd96c5ca5ec81da01724d2c6d3b93fc61a76ae09430877c13b13383bc3f5"


def verify_signatures(records):
    for record in records:
        body = {"previous": record["previous"], "report": record["report"]}
        epoch.verify(epoch.decode(PUBLIC), "synthetic-legacy", body, record["signature"])


def validate(raw):
    # Only redirect the two trust anchors during this synchronous test.
    # Exercise the actual legacy verifier, including its byte and chain checks.
    with patch.multiple(epoch, FILE=FILE, LEGACY=CHAIN):
        result = epoch.legacy(raw)
    verify_signatures(json.loads(raw)["reports"])
    return result
