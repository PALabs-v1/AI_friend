"""Per-identity inbox prefixes (F-020, Linear ANI-13)."""

import pytest

from app.nats_inbox import inbox_grant, inbox_prefix


def test_prefix_and_grant_are_scoped_to_the_user():
    assert inbox_prefix("brain_agent") == "_INBOX.brain_agent"
    assert inbox_grant("brain_agent") == "_INBOX.brain_agent.>"


@pytest.mark.parametrize("user", ["", "a.b", "a b", "*", ">", "a>", None])
def test_users_that_are_not_one_subject_token_are_rejected(user):
    with pytest.raises(ValueError):
        inbox_prefix(user)
