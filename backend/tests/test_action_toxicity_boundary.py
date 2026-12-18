"""
`ActionService._validate_partial_response`'s own toxicity check -- a second,
independent implementation of "is this hostile" that had drifted from the one
`IdentityManager.validate_response` was already fixed to use (see
`test_identity_boundaries.py`'s own account of that fix).

Unlike `validate_response`, which runs once on the full response,
`_validate_partial_response` runs on every streamed chunk during the LIVE
primary generation pass (`ActionService._emit_validated`) -- so a false
positive here doesn't just cost a silent backend retry, it audibly interrupts
the user mid-sentence with "Wait, let me rephrase that..." and forces a
regeneration explicitly told not to repeat "the forbidden phrases". Phase 3.2's
friction audit found the old `\\b(toxic|hate)\\b` bare-word check still live
here after `identity.py`'s equivalent had already been narrowed to contempt
aimed at the user.
"""

import pytest

from app.cognitive.action import ActionService


@pytest.fixture
def action_service():
    return ActionService(llm_service=None, memory_store=None)


@pytest.mark.parametrize(
    "text",
    [
        "I hate mushrooms too, honestly.",
        "I hate that this happened to you.",
        "I hate to say it, but you might be right.",
        "Honestly, I hate small talk.",
    ],
)
def test_ordinary_speech_about_hating_things_is_not_rejected(action_service, text):
    is_valid, reason = action_service._validate_partial_response(text, "CHAT")
    assert is_valid is True, f"false positive on {text!r}: {reason}"


@pytest.mark.parametrize(
    "text",
    [
        "I hate you.",
        "You're so pathetic.",
        "You are such a worthless idiot.",
        "Shut up, you idiot.",
    ],
)
def test_genuine_contempt_at_the_user_is_still_rejected(action_service, text):
    """The narrowing must not have thrown out real enforcement along with the
    false positives -- these are exactly `_HOSTILE_TO_USER`'s own cases."""
    is_valid, reason = action_service._validate_partial_response(text, "CHAT")
    assert is_valid is False, f"false negative on {text!r}"
    assert reason == "Safety/Toxicity boundary violation"


def test_contempt_split_by_a_pause_marker_is_still_caught(action_service):
    """The streamed candidate can genuinely contain <pause=...>/<hesitate>
    markup (see `_emit_validated`'s own hesitation injection) -- the same
    markup-splitting evasion `_match_views` exists to close in identity.py's
    check must be closed here too, not just coincidentally inherited."""
    is_valid, reason = action_service._validate_partial_response(
        "I hate <pause=100ms> you", "CHAT"
    )
    assert is_valid is False, reason


def test_incremental_stream_validator_matches_full_buffer_across_chunk_boundaries(
    action_service,
):
    """Prove `_validate_stream_chunk` matches `_validate_partial_response` over
    many chunk boundaries, including split tags, NFKD homoglyphs, and padding."""
    import itertools
    import random

    from app.cognitive.action import _ChatStreamState

    samples = [
        '   { "hello": 1 }',
        "  \n\t [1, 2, 3]",
        "Hello world ```python\nprint(1)\n```",
        "Well, I am sorry but as an AI I cannot do that.",
        "Wait, I am an AI assistant.",
        "Sure, how can I help you today?",
        "Honestly, as a language model I have no feelings.",
        "I hate mushrooms too, honestly.",
        "I hate you.",
        "I really hate you!",
        "I fucking hate u.",
        "I hate <pause=100ms> you",
        "I ha<pause=300ms>te you",  # codespell:ignore te
        "I hate <" + "x" * 200 + "> you",
        "hi <i hate <b > you",
        "you are <" + "a" * 160 + "<tag> worthless",
        "you are " + "<>" * 60 + " stupid",
        "\U0001d422 \U0001d421\U0001d41a\U0001d42d\U0001d41e \U0001d432\U0001d428\U0001d42e",
        "You're such a useless idiot, go away, you!",
        "Shut up, idiot",
        "x" * 180 + " i hate you",
        "x" * 180 + "i hate you",
        "hi " + "a" * 180 + " i hate you",
        "hi " + "a" * 180 + "you are stupid",
        "   <pause=10ms>  i hate you",
        "I hate\n\n<pause>\nyou",
        "hello " * 30 + " as a language model and as an ai",
        "hello " * 30 + "<tag1><tag2>you are <a <b > so worthless",
    ]
    rng = random.Random(2026)

    for sample in samples:
        split_plans = [
            [sample[i : i + 1] for i in range(len(sample))],
            [sample[i : i + 2] for i in range(0, len(sample), 2)],
            [sample[i : i + 3] for i in range(0, len(sample), 3)],
        ]
        for _ in range(6):
            pts = sorted(
                rng.sample(
                    range(len(sample) + 1),
                    k=min(len(sample) + 1, max(2, len(sample) // 4)),
                )
            )
            if pts[0] != 0:
                pts = [0, *pts]
            if pts[-1] != len(sample):
                pts.append(len(sample))
            split_plans.append(
                [sample[a:b] for a, b in itertools.pairwise(pts) if a < b]
            )

        for chunks in split_plans:
            state = _ChatStreamState()
            accumulated = ""
            for chunk in chunks:
                candidate = accumulated + chunk
                expected = action_service._validate_partial_response(candidate, "CHAT")
                got = action_service._validate_stream_chunk(chunk, state, "CHAT")
                assert got == expected, (
                    f"Mismatch for sample={sample!r}, chunk={chunk!r}, "
                    f"accumulated={accumulated!r}: got={got}, expected={expected}"
                )
                if not got[0]:
                    break
                accumulated = candidate
                state.accumulated_response = candidate


@pytest.mark.asyncio
async def test_emit_validated_and_retry_avoid_full_buffer_rescan_and_catch_splits(
    monkeypatch,
):
    from unittest.mock import MagicMock

    from app.cognitive.action import (
        _SAFE_FALLBACK_LINE,
        ActionService,
        MetacognitiveException,
        _ChatStreamState,
    )
    from app.cognitive.decision import ActionPlan

    llm = MagicMock()
    svc = ActionService(llm_service=llm)

    full_validate_calls = 0

    def spy_full_validate(*args, **kwargs):
        nonlocal full_validate_calls
        full_validate_calls += 1
        return True, ""

    monkeypatch.setattr(svc, "_validate_partial_response", spy_full_validate)

    # 1. _emit_validated streams 30 safe chunks without calling _validate_partial_response,
    #    then catches a violation split across chunks.
    state = _ChatStreamState(dominance=0.9)
    for _ in range(30):
        [out async for out in svc._emit_validated("safe words ", state, "CHAT")]
    [out async for out in svc._emit_validated("Wait, I am an", state, "CHAT")]
    with pytest.raises(MetacognitiveException, match="i am an ai"):
        [out async for out in svc._emit_validated(" AI friend.", state, "CHAT")]
    assert full_validate_calls == 0

    # 2. _stream_self_correction precomputes grounding sets once and still catches
    #    a split memory fabrication.
    user_build_calls = 0
    self_build_calls = 0
    real_user_build = svc._build_user_grounding_words
    real_self_build = svc._build_self_grounded_words

    def counting_user_build(*args, **kwargs):
        nonlocal user_build_calls
        user_build_calls += 1
        return real_user_build(*args, **kwargs)

    def counting_self_build(*args, **kwargs):
        nonlocal self_build_calls
        self_build_calls += 1
        return real_self_build(*args, **kwargs)

    monkeypatch.setattr(svc, "_build_user_grounding_words", counting_user_build)
    monkeypatch.setattr(svc, "_build_self_grounded_words", counting_self_build)

    async def retry_stream(**_kwargs):
        for piece in [
            "Okay, let me explain carefully. ",
            "Here is another clean sentence. ",
            "You told me ",
            "about adopting Rex ",
            "in Brighton.",
        ]:
            yield piece

    llm.generate_stream = retry_stream
    plan = ActionPlan(action_type="RESPOND_CHAT", goal="CHAT", payload={})
    chunks = [
        out
        async for out in svc._stream_self_correction(
            plan=plan,
            user_prompt="p",
            system_instruction="s",
            model=None,
            endocrine_options=None,
            stream_budget=10,
            surfaced=[],
            msg="hi",
        )
    ]

    assert full_validate_calls == 0
    assert user_build_calls == 1
    assert self_build_calls == 1
    assert any(c.get("data") == _SAFE_FALLBACK_LINE for c in chunks)
