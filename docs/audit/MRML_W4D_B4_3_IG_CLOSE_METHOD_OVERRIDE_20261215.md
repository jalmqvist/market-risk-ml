# W4D-B4.3: IG CLOSE method-override investigation

## Empirical evidence

Two independently authorized actual IG demo experiments returned HTTP 400 for
native DELETE v1 CLOSE after acknowledged protected OPEN and the expected
independent OPEN reconciliation. Both responses had SHA-256
`3509184dcaebcc37d5011c65f25caed42c8060c4deed947c331247ec326814f8`.
The second experiment used revision `57847ce`, a fresh isolated database and
protected state, and a different deal, intent, authorization and session.
Its installed diagnostic was delivered successfully and reported a null
sanitized error code. The exact rejection reason remains unidentified.
Both CLOSE outcomes were durable unknowns with pending recovery holds, and
the positions remained open at observation. The operator subsequently
initiated manual closure of the second position through the demo web interface;
this is not a successful MRML CLOSE or terminal reconciliation, and final flat
inventory has not been independently confirmed here.

A previous controlled localhost experiment showed the installed PycURL/libcurl
combination sent the intended JSON body for native DELETE and POST with
`_method: DELETE`. IG documents the alternative method-override convention in
its [positions reference](https://labs.ig.com/reference/positions-otc.html)
and [FAQ](https://labs.ig.com/faq.html). The matching broker response digests do not establish the cause of the rejection.

## Independent HTTP experiment, 2026-12-16

The maintainer reports a separately authorized standalone Python requests 2.34.2
experiment against the intended IG demo account, without MRML imports or
PostgreSQL access. Initial positions and working orders were both zero. After a
fresh manual EUR/USD Mini OPEN of 0.10 through the IG demo web interface with
a protective stop, REST readback provided the exact position identity, direction
and quantity. One separately confirmed CLOSE
was sent as POST version 1 with `_method: DELETE`, an opposite direction, MARKET,
FILL_OR_KILL and numeric size 0.10; there was no mutation retry or fallback.

The CLOSE returned HTTP 200 with a deal reference and no error code. Independent
confirmation returned HTTP 200, ACCEPTED, CLOSED and SUCCESS, with FULLY_CLOSED
attributed to the original deal. Final positions and working orders were both
zero, and initial and final inventory response digests matched. The CLOSE response
SHA-256 was
`6eea4e156ab824d4ed609bef26767a6198440894619a6867d1cfb577a7b4283e`;
the confirmation response SHA-256 was
`16546971c9a2ffadcec67e8d8b998709a65d02392c3640a6ae4416afc9b0d998`.
Private evidence remains with the maintainer.

This demonstrates interoperability for the tested broker wire contract. It does
not identify the reason for the earlier DELETE rejection, demonstrate a protected
MRML lifecycle, or establish general operational readiness.

## Implementation and verification status

The successor policy and forward migration are partially implemented on the
development branch; protected integration and deployment acceptance remain open. The reviewed v0.1.0 policy digest remains
`e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5`.
A successor requires separate canonical bytes and digest, explicit operational
publication and approval, protected SQL and Python wire parity, a revised
catalog inventory, and preservation of historical approvals and recovery
records. Logical CLOSE classification must remain independent of HTTP method.
This record does not assert completion of migration, integration, or catalog
verification. The RC1 release gate remains an independently authorized actual
OPEN and full CLOSE, terminal reconciliation and independently verified flat
inventory.

## Completion update, 2026-12-17

PR #76 completed protected v0.1.1 integration, migration 0040, catalog and
packaging verification. The maintainer's full disposable PostgreSQL suite
passed (1,776 passed, 7 skipped). The subsequent isolated actual protected
OPEN/full CLOSE was accepted. See the [final acceptance](MRML_W4D_B4_4_ACTUAL_LIFECYCLE_ACCEPTANCE_20261217.md).
The historical HTTP 400 cause remains unknown; the successful wire contract
is not a finding about the original rejection's root cause.
