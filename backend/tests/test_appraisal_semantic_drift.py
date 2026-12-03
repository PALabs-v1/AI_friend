import asyncio
from unittest.mock import AsyncMock

import pytest

from app.cognitive.appraisal import AppraisalEngine
from app.config import AppSettings, Config

# The prompt as it was before D-101, byte for byte.
ORIGINAL_PROMPT = (
    "Analyze the user's statement for deep appraisal dimensions:\n"
    '        User statement: "MESSAGE"\n'
    "\n"
    "        Evaluate on a scale of -1.0 to 1.0:\n"
    "        1. goal_congruence (Is this statement matching the friendly, helpful "
    "social goals? Positive if friendly, negative if hostile)\n"
    "        2. norm_alignment (Does this align with social norms? 1.0 if perfectly "
    "polite, lower if offensive/toxic)\n"
    "        3. expectedness (How expected is this statement? 1.0 if very standard, "
    "-1.0 if surprising)\n"
    "\n"
    "        Output JSON ONLY:\n"
    "        {\n"
    '          "goal_congruence": 0.0,\n'
    '          "norm_alignment": 1.0,\n'
    '          "expectedness": 0.5\n'
    "        }"
)

# The wording Aniket approved (D-101), line by line.
APPROVED_QUESTION = [
    "1. goal_congruence (How are things going for the user,",
    "judging by this statement?",
    "Positive: happy, relieved, sharing good news.",
    "Negative: upset, worried, sharing bad news,",
    "or hostile toward you.",
    "0: neutral or no sign either way.)",
]


def _prompt(monkeypatch, flag: bool) -> str:
    monkeypatch.setattr(Config, "APPRAISAL_USER_FEELING_ENABLED", flag)
    llm_client = AsyncMock()
    llm_client.generate.return_value = '{"goal_congruence": 0.0}'
    asyncio.run(
        AppraisalEngine(identity_core_values=[]).appraise_semantic_drift(
            user_utterance="MESSAGE", llm_client=llm_client, current_pad={}
        )
    )
    return llm_client.generate.call_args.args[0]


def test_user_feeling_question_is_off_by_default():
    assert AppSettings.model_fields["APPRAISAL_USER_FEELING_ENABLED"].default is False


def test_flag_off_sends_the_original_prompt_byte_for_byte(monkeypatch):
    assert _prompt(monkeypatch, False) == ORIGINAL_PROMPT


def test_flag_on_changes_only_the_first_question(monkeypatch):
    old = ORIGINAL_PROMPT.splitlines()
    new = _prompt(monkeypatch, True).splitlines()
    first = next(i for i, line in enumerate(old) if "1. goal_congruence" in line)

    assert new[:first] == old[:first]
    question = new[first : first + len(APPROVED_QUESTION)]
    assert [line.strip() for line in question] == APPROVED_QUESTION
    assert new[first + len(APPROVED_QUESTION) :] == old[first + 1 :]


@pytest.mark.parametrize("flag", [False, True])
def test_a_negative_reading_lowers_mood_under_either_prompt(monkeypatch, flag):
    monkeypatch.setattr(Config, "APPRAISAL_USER_FEELING_ENABLED", flag)
    llm_client = AsyncMock()
    llm_client.generate.return_value = (
        '{"goal_congruence": -0.8, "norm_alignment": 1.0, "expectedness": 0.0}'
    )
    result = asyncio.run(
        AppraisalEngine(identity_core_values=[]).appraise_semantic_drift(
            user_utterance="I got laid off today.",
            llm_client=llm_client,
            current_pad={"valence": 0.1, "arousal": 0.0, "dominance": 0.5},
        )
    )
    # 0.1 + 0.2 * (-0.8 - 0.1)
    assert result["valence"] == pytest.approx(-0.08)


def test_semantic_drift_ignores_a_second_json_block_in_the_response():
    """H1 regression for `appraise_semantic_drift`: a greedy `\\{.*\\}` regex
    spans from the response's first `{` to its LAST `}`, so a model that
    appends a second JSON-looking aside after the real answer used to corrupt
    the parse and fall through to the sequential-float-extraction fallback
    instead of reading the model's actual appraisal values.
    """
    engine = AppraisalEngine(identity_core_values=[])
    llm_client = AsyncMock()
    llm_client.generate.return_value = (
        '{"goal_congruence": 0.7, "norm_alignment": 0.9, "expectedness": 0.2}\n'
        'For reference, a hostile example would look like {"goal_congruence": -1.0}.'
    )

    result = asyncio.run(
        engine.appraise_semantic_drift(
            user_utterance="thanks so much for your help",
            llm_client=llm_client,
            current_pad={"valence": 0.0, "arousal": 0.0, "dominance": 0.5},
        )
    )

    # target_p = goal_congruence = 0.7; new_p = 0.0 + 0.2 * (0.7 - 0.0) = 0.14
    # target_d = norm_alignment = 0.9; new_d = 0.5 + 0.2 * (0.9 - 0.5) = 0.58
    # If the parse instead fused both blocks (old greedy behavior), data stays
    # falsy and the function returns current_pad unchanged (0.0 / 0.5).
    assert result["valence"] == pytest.approx(0.14)
    assert result["dominance"] == pytest.approx(0.58)
