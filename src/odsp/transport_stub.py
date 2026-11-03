# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Private stream transport. Designed, not wired.

The operator launches stdio sessions. A future private stream would carry an
authenticated subject and the host would map that subject to a launch policy.
This module does not listen, does not verify a Cloudflare Access JWT, and does
not hold a service token.
"""

from __future__ import annotations

from odsp.refusals import STREAM_NOT_ENABLED, Refusal


def stream_transport_status() -> dict[str, object]:
    return {
        "transport": "stdio",
        "stream": "stubbed",
        "wired": False,
        "mapping": "authenticated subject -> host-selected principal and launch policy",
    }


def serve_private_stream(*_args: object, **_kwargs: object) -> None:
    raise Refusal(
        STREAM_NOT_ENABLED,
        "The private stream is not wired. Launch the facade over stdio.",
    )
