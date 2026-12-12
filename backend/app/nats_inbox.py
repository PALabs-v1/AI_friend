"""Per-identity reply inboxes for the NATS mesh (F-020, Linear ANI-13).

Every NATS client receives request replies and JetStream push deliveries on
an inbox subject. With the library default (`_INBOX.<random>`) every
identity in `nats-accounts.conf` had to be granted `_INBOX.>`, which let any
one agent subscribe to every other agent's replies and deliveries: a
compromised vision agent could read the brain's chat.input stream off its
push consumer's inbox.

Each identity now uses `_INBOX.<nats user>` as its inbox prefix and is
granted only `_INBOX.<nats user>.>`. The Rust agents build the same prefix
(`crates/*/src/main.rs::connect_nats`), and `scripts/check_nats_grants.py`
checks the grants against it.
"""

from __future__ import annotations

import re

INBOX_ROOT = "_INBOX"

# A NATS subject token must not be empty or contain spaces, dots or the
# wildcards * and >. Usernames in nats-accounts.conf are plain identifiers.
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def inbox_prefix(user: str) -> str:
    """The inbox prefix a client authenticated as `user` must connect with."""
    if not _TOKEN_RE.match(user or ""):
        raise ValueError(f"NATS user {user!r} cannot be used as an inbox subject token")
    return f"{INBOX_ROOT}.{user}"


def inbox_grant(user: str) -> str:
    """The subscribe permission that covers exactly that user's inboxes."""
    return f"{inbox_prefix(user)}.>"
