# W4D-B4.1 · IG mutation HTTP error diagnostics — 2026-12-15

## Purpose and boundary

The 2026-12-15 actual-demo experiment recorded HTTP 400 for the separately
approved native DELETE CLOSE. The durable outcome remained `unknown` with an
unresolved hold; its journal retained the response status and digest but not
the IG error code. The exact rejection reason remains unidentified.

Offline experiment D1 showed that the installed PycURL 7.49.1 / libcurl 8.24.0
combination transmitted the exact intended JSON body for both native DELETE
and POST with `_method: DELETE` to a localhost HTTP server. This evidence does
not establish that native DELETE caused the historical failure. B4.1 retains
the existing native POST v2 OPEN and native DELETE v1 CLOSE and improves
observability only.

This implementation strengthens **R5** (at most one dispatch attempt) and
**R6** (durable uncertainty and no automatic resend). The evidence is the
focused mocked-response diagnostics tests and the protected actual-demo
regression for a durably `unknown` HTTP 400 with its hold pending.
Non-goals are transport changes, policy or authority changes, migration,
recovery, retry, and another broker experiment. It does not accept B4 or the
rc1 lifecycle.

## Diagnostic event

For a completed protected actual-demo mutation receiving a non-200 HTTP
response, the admission service emits one best-effort systemd journal event:

```text
MESSAGE=ig_mutation_http_error version=1 attempt_id=<uuid> operation=OPEN|CLOSE http_status=<status> error_code=<code|null> response_sha256=<sha256>
```

The digest covers the exact response bytes and matches the digest recorded by
the existing outcome parser. Responses exceeding 8,192 bytes are not parsed,
even if their prefix is valid JSON. Parsing requires strict UTF-8 and a valid
JSON object, rejects duplicate keys and non-finite JSON constants, and accepts only a string
`errorCode` matching `error\.[A-Za-z0-9][A-Za-z0-9._-]{0,121}` (maximum 128
ASCII characters). Other response fields are discarded. Invalid, absent or
oversized codes become `null`; raw response or request bodies, credentials,
tokens, headers and exception text are never
logged. Parsing and journal emission are best-effort and cannot affect the
already-recorded outcome.

The event uses the admission service's ordinary systemd journal. A maintainer
can retrieve it with, for example:

```bash
journalctl -u mrml-admission.service --since "2026-12-15 00:00:00" \
  | grep 'ig_mutation_http_error'
```

This event is diagnostic only. It is not a broker acknowledgement, terminal
rejection classification, authorization, reconciliation result, or permission
to resend. In particular, a recognized error code on HTTP 400 does not alter
the durable `unknown` outcome or unresolved hold.

## Acceptance and invariants

The focused checks cover valid, absent, malformed, duplicate-key, wrong-type,
oversized, invalid-character, sensitive-extra-field and successful-response
cases. Connected protected execution is intended to verify that the HTTP 400
outcome and hold remain unchanged even if diagnostic emission raises. Transport failure
without a response continues through the existing unknown-outcome path and
does not create an HTTP diagnostic.

No schema or Alembic migration is part of this correction. The frozen
empirical policy remains version 0.1.0 with SHA-256
`e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5`.
Native POST v2 OPEN, native DELETE v1 CLOSE, exact approved request bytes,
wire digests, deadlines, dispatch fencing, one-shot behavior and independent
reconciliation are unchanged. No broker API request was made for this work.
