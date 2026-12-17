"""Canonical definitions are versioned without granting operational authority."""

import hashlib
import json
from dataclasses import replace

import pytest

from mrml.data.ig_empirical_policy import (
    APPROVED,
    CANONICAL,
    SHA256,
    SUCCESSOR,
    SUCCESSOR_CANONICAL,
    SUCCESSOR_SHA256,
    decode_empirical_policy,
    encode_empirical_policy,
)


def test_original_policy_bytes_and_selection_remain_fixed():
    assert hashlib.sha256(CANONICAL.encode("ascii")).hexdigest() == (
        "e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5"
    )
    assert SHA256 == "e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5"
    assert encode_empirical_policy() == CANONICAL
    assert decode_empirical_policy(CANONICAL, SHA256) == APPROVED
    assert APPROVED.version == "0.1.0"
    assert APPROVED.closing_wire.method == "DELETE"
    assert decode_empirical_policy(SUCCESSOR_CANONICAL, SUCCESSOR_SHA256) == SUCCESSOR
    for canonical, digest in (
        (CANONICAL, SUCCESSOR_SHA256),
        (SUCCESSOR_CANONICAL, SHA256),
        (SUCCESSOR_CANONICAL + " ", SUCCESSOR_SHA256),
    ):
        with pytest.raises(ValueError):
            decode_empirical_policy(canonical, digest)


def test_successor_is_deterministic_and_separate():
    assert encode_empirical_policy(SUCCESSOR) == SUCCESSOR_CANONICAL
    assert encode_empirical_policy(replace(SUCCESSOR)) == SUCCESSOR_CANONICAL
    assert hashlib.sha256(SUCCESSOR_CANONICAL.encode("ascii")).hexdigest() == (
        "22f5e2ccd65f11b352e0691c225afe5cd9ae630337abe8e86fc47b5472ca502c"
    )
    assert SUCCESSOR_SHA256 == (
        "22f5e2ccd65f11b352e0691c225afe5cd9ae630337abe8e86fc47b5472ca502c"
    )
    assert SUCCESSOR_SHA256 != SHA256


def test_only_version_and_close_transport_representation_differ():
    old_encoding, old = json.loads(CANONICAL)
    new_encoding, new = json.loads(SUCCESSOR_CANONICAL)
    assert old_encoding == new_encoding
    assert old.pop("version") == "0.1.0"
    assert new.pop("version") == "0.1.1"
    old_close = old.pop("closing_wire")
    new_close = new.pop("closing_wire")
    assert old == new
    assert old_close.pop("method") == "DELETE"
    assert new_close.pop("method") == "POST"
    assert new_close.pop("headers") == [["_method", "DELETE"]]
    assert old_close == new_close
    assert new_close["version"] == "1"
    assert new["path"] == "/positions/otc"
