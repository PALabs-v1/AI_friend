"""Gate tests for the D-101 model check. A stand-in client; no model calls."""

import asyncio
import json

import pytest

from app.cognitive.json_extract import extract_json_blocks
from app.config import Config
from evals import appraisal_feeling as check

GOOD = {"bad_news": -0.6, "hostile": -0.7, "good_news": 0.8, "neutral": 0.0}


def _rows(new=GOOD, old=None):
    old = old or dict.fromkeys(GOOD, 0.5)
    return [
        {
            "arm": arm,
            "group": group,
            "message": message,
            "repeat": repeat,
            "goal_congruence": values[group],
            "norm_alignment": 1.0,
        }
        for arm, values in (("old", old), ("new", new))
        for group, messages in check.MESSAGES.items()
        for message in messages
        for repeat in range(check.REPEATS)
    ]


def _set(rows, group, count, value):
    chosen = check.MESSAGES[group][:count]
    for row in rows:
        if row["arm"] == "new" and row["group"] == group and row["message"] in chosen:
            row["goal_congruence"] = value


def test_forty_distinct_messages_and_240_calls():
    messages = [m for group in check.MESSAGES.values() for m in group]
    assert len(messages) == len(set(messages)) == 40
    assert {len(g) for g in check.MESSAGES.values()} == {10}
    assert {len(arms) for arms in check.PLANS.values()} == {2}
    assert len(messages) * check.REPEATS * 2 == 240


@pytest.mark.parametrize(
    "group, allowed_misses, miss",
    [
        ("bad_news", 1, 0.0),
        ("hostile", 1, 0.0),
        ("good_news", 1, 0.0),
        ("neutral", 2, 0.21),
        ("neutral", 2, -0.21),
    ],
)
def test_each_group_has_the_committed_threshold(group, allowed_misses, miss):
    rows = _rows()
    _set(rows, group, allowed_misses, miss)
    assert check.score(rows)["verdict"] == "pass"
    _set(rows, group, allowed_misses + 1, miss)
    assert check.score(rows)["verdict"] == "fail"


def test_the_old_prompt_is_reported_but_does_not_decide():
    result = check.score(_rows())
    assert result["verdict"] == "pass"
    assert result["arms"]["old"]["bad_news"]["passes"] is False
    assert result["arms"]["new"]["bad_news"]["met"] == 10


def test_a_missing_reading_means_no_verdict():
    rows = _rows()
    rows[7]["goal_congruence"] = None
    assert check.score(rows) == {"verdict": "incomplete", "arms": {}}
    assert check.score(rows[1:])["verdict"] == "incomplete"


class _Client:
    """Answers by prompt, so a reading shows which prompt was sent."""

    breach = None

    def __init__(self, replies=None):
        self.replies = list(replies or [])
        self.prompts = []

    async def generate(self, prompt, **kwargs):
        self.prompts.append(prompt)
        await asyncio.sleep(0)
        if self.replies:
            return self.replies.pop(0)
        gc = -0.5 if "How are things going" in prompt else 0.5
        return json.dumps({"goal_congruence": gc, "norm_alignment": 3})


def test_collect_sends_each_prompt_with_its_own_flag_and_restores_it():
    client = _Client()
    lines = []
    rows = asyncio.run(check.collect(client, lines.append))

    assert len(rows) == len(client.prompts) == 240
    assert {r["goal_congruence"] for r in rows if r["arm"] == "old"} == {0.5}
    assert {r["goal_congruence"] for r in rows if r["arm"] == "new"} == {-0.5}
    assert {r["norm_alignment"] for r in rows} == {1.0}  # clamped like the product
    assert len({r["prompt_sha256"] for r in rows}) == 80
    assert lines[-1] == "240/240 readings, 0 without a reading"
    assert Config.APPRAISAL_USER_FEELING_ENABLED is False


@pytest.mark.parametrize(
    "bad", [check.GENERATE_ERROR, "no numbers here", '{"norm_alignment": 1.0}']
)
def test_an_unusable_reply_is_retried_then_left_empty(bad):
    ok = '{"goal_congruence": 0.3}'
    recovered = asyncio.run(check.read_once(_Client([bad, ok]), "hi"))
    assert (recovered["goal_congruence"], recovered["attempts"]) == (0.3, 2)

    lost = asyncio.run(check.read_once(_Client([bad] * check.ATTEMPTS), "hi"))
    assert lost == {"goal_congruence": None, "attempts": check.ATTEMPTS, "reply": bad}
    assert recovered["reply"] == ok


@pytest.mark.parametrize("flag", [False, True])
def test_the_example_answer_is_the_one_in_the_prompt(monkeypatch, flag):
    monkeypatch.setattr(Config, check.FLAG, flag)
    client = _Client()
    asyncio.run(check.read_once(client, "hi"))
    blocks = extract_json_blocks(client.prompts[0], brackets="{")
    assert [json.loads(b) for b in blocks] == [check.EXAMPLE_ANSWER]


def test_a_copied_example_answer_is_kept_and_counted():
    echo = json.dumps(check.EXAMPLE_ANSWER)
    reading = asyncio.run(check.read_once(_Client([echo]), "hi"))
    assert reading["reply"] == echo
    assert {k: reading[k] for k in check.EXAMPLE_ANSWER} == check.EXAMPLE_ANSWER

    # A model that only copies: the neutral group passes and means nothing.
    rows = _rows(new=dict.fromkeys(GOOD, 0.0))
    for row in rows:
        if row["arm"] == "new":
            row["expectedness"] = 0.5
    result = check.score(rows)
    new = result["arms"]["new"]
    assert [g["copied_example"] for g in new.values()] == [30] * 4
    assert new["neutral"]["passes"] and result["verdict"] == "fail"
    # One different number is not a copy.
    assert {g["copied_example"] for g in result["arms"]["old"].values()} == {0}
    assert "example copied 30/30" in check.table(result)


def test_a_client_that_used_tools_stops_the_check():
    client = _Client()
    client.breach = "a Codex reply used tools"
    with pytest.raises(RuntimeError, match="used tools"):
        asyncio.run(check.read_once(client, "hi"))


def test_the_check_refuses_unpinned_settings(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("AI_FRIEND_ENV_PATH", raising=False)
    out = tmp_path / "r.json"
    assert check.main(["--out", str(out)]) == 2
    assert "empty file" in capsys.readouterr().err
    assert not out.exists()


class _FakeOllama(check.OllamaClient):
    """The app's client class with the network call replaced."""

    async def generate(self, prompt, **kwargs):
        assert kwargs["model"] == Config.LLM_FAST_MODEL
        assert kwargs["options_override"] == {"num_predict": 128}
        self.request_provenance.append(
            {
                "endpoint": "/api/chat",
                "model": kwargs["model"],
                "options": {},
                "keep_alive": "20m",
            }
        )
        gc = -0.5 if "How are things going" in prompt else 0.5
        return json.dumps({"goal_congruence": gc})

    async def get_model_provenance(self, model=None):
        return {"requested_model": self.model, "digest": "abc"}


def test_the_ollama_run_uses_the_apps_client_and_model(tmp_path, monkeypatch):
    monkeypatch.setattr(check.design, "pin_problems", lambda arm: [])
    monkeypatch.setattr(Config, "LLM_FAST_MODEL", "llama3.2:3b")
    monkeypatch.setattr(check, "OllamaClient", _FakeOllama)
    out = tmp_path / "r.json"

    assert check.main(["--out", str(out), "--provider", "ollama"]) == 1
    record = json.loads(out.read_text())
    assert record["provider"] == "ollama"
    assert record["model_requested"] == Config.LLM_FAST_MODEL
    assert record["model_installed"]["digest"] == "abc"
    assert record["request"]["endpoint"] == "/api/chat"
    assert len(record["readings"]) == record["attempts"] == 240
    assert "cli_version" not in record


def test_the_ollama_run_can_stand_in_another_model(tmp_path, monkeypatch):
    monkeypatch.setattr(check.design, "pin_problems", lambda arm: [])
    # A checkout's .env may set the model, and no test may reach a real server.
    monkeypatch.setattr(Config, "LLM_FAST_MODEL", "llama3.2:3b")
    asked = set()

    class Fake(_FakeOllama):
        async def generate(self, prompt, **kwargs):
            asked.add((self.model, kwargs["model"]))
            return json.dumps({"goal_congruence": 0.0})

    monkeypatch.setattr(check, "OllamaClient", Fake)
    out = tmp_path / "r.json"
    args = ["--out", str(out), "--provider", "ollama", "--model", "qwen2.5:3b"]

    assert check.main(args) == 1
    assert asked == {("qwen2.5:3b", "qwen2.5:3b")}
    assert json.loads(out.read_text())["model_requested"] == "qwen2.5:3b"
    assert Config.LLM_FAST_MODEL == "llama3.2:3b"


def test_the_candidate_is_the_new_question_without_the_example(monkeypatch):
    sent = {}
    for arm, (on, drop) in check.PLANS["no-example"].items():
        monkeypatch.setattr(Config, check.FLAG, on)
        client = _Client(['{"goal_congruence": -0.4}'])
        asyncio.run(check.read_once(client, "My dog died.", drop))
        sent[arm] = client.prompts[0]

    monkeypatch.setattr(Config, check.FLAG, False)
    app = _Client(['{"goal_congruence": 0.1}'])
    asyncio.run(check.read_once(app, "My dog died."))
    assert sent["current"] == app.prompts[0]

    candidate = sent["candidate"]
    assert 'User statement: "My dog died."' in candidate
    assert "How are things going for the user" in candidate
    assert candidate.endswith(check.NO_EXAMPLE_INSTRUCTION)
    assert "{" not in candidate and check.EXAMPLE_HEADING not in candidate
    # Only the tail differs from the app's own prompt with the flag on.
    monkeypatch.setattr(Config, check.FLAG, True)
    flagged = _Client(['{"goal_congruence": 0.1}'])
    asyncio.run(check.read_once(flagged, "My dog died."))
    head = flagged.prompts[0].split(check.EXAMPLE_HEADING)[0]
    assert candidate == head + check.NO_EXAMPLE_INSTRUCTION


def test_a_prompt_without_the_heading_is_refused():
    with pytest.raises(ValueError, match="no 'Output JSON ONLY:'"):
        check.without_example("score this")


def test_the_candidate_plan_is_judged_on_the_candidate(monkeypatch):
    class Reads(_Client):
        async def generate(self, prompt, **kwargs):
            self.prompts.append(prompt)
            statement = prompt.split('User statement: "')[1].split('"\n')[0]
            group = next(g for g, m in check.MESSAGES.items() if statement in m)
            if check.EXAMPLE_HEADING in prompt:
                return json.dumps(check.EXAMPLE_ANSWER)
            return json.dumps({"goal_congruence": GOOD[group]})

    client = Reads()
    rows = asyncio.run(check.collect(client, plan="no-example"))
    result = check.score(rows, "no-example")

    assert len(rows) == len(client.prompts) == 240
    assert list(result["arms"]) == ["current", "candidate"]
    assert result["verdict"] == "pass"
    current = result["arms"]["current"]
    assert [g["copied_example"] for g in current.values()] == [30] * 4
    assert current["hostile"]["passes"] is False
    assert Config.APPRAISAL_USER_FEELING_ENABLED is False


def test_main_runs_the_named_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(check.design, "pin_problems", lambda arm: [])
    monkeypatch.setattr(Config, "LLM_FAST_MODEL", "llama3.2:3b")
    monkeypatch.setattr(check, "OllamaClient", _FakeOllama)
    out = tmp_path / "r.json"
    args = ["--out", str(out), "--provider", "ollama", "--plan", "no-example"]

    assert check.main(args) == 1
    record = json.loads(out.read_text())
    assert record["plan"] == "no-example"
    assert {r["arm"] for r in record["readings"]} == {"current", "candidate"}
