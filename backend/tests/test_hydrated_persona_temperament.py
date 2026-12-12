"""#224: numeric temperament follows the persona that identity hydration
resolves, not the boot-time profile StateService was built with.

The mood-pull fixture is arithmetic only: prior mood 0.20 pulled toward
0.60 gives 0.24 with alpha 0.10 and 0.32 with alpha 0.30.
"""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.cognitive.core import CognitiveService
from app.cognitive.identity import IdentityManager
from app.state.agent_state import StateService

LOCAL = {
    "name": "Boot",
    "core_personality": {"traits": ["Warm"], "adaptive_traits": ["Reserved"]},
    "valence_drift_rate": 0.1,
    "cortisol_halflife_s": 3000.0,
}
DURABLE = {
    "name": "Durable",
    "core_personality": {"traits": ["Warm"], "adaptive_traits": ["Settled"]},
    "valence_drift_rate": 0.3,
    "cortisol_halflife_s": 6000.0,
}


class _Store:
    def __init__(self, personality, history):
        self.personality = personality
        self.history = history

    async def get_agent_config(self):
        return {
            "personality": json.dumps(self.personality) if self.personality else "",
            "history": json.dumps(self.history) if self.history else "",
        }


def _service(tmp_path, store):
    (tmp_path / "personality.json").write_text(json.dumps(LOCAL), encoding="utf-8")
    (tmp_path / "history.json").write_text("{}", encoding="utf-8")
    identity = IdentityManager(base_path=str(tmp_path), persona_file=None)

    core = CognitiveService.__new__(CognitiveService)
    core.identity = identity
    core.identity_store = store
    core.state = StateService(
        graph_store=None,
        db_path=str(tmp_path / "state.db"),
        persona=identity.persona,
    )
    core.state.redis_client = None
    core.reappraisal = MagicMock(hydrate=AsyncMock())
    core.decision = MagicMock(hydrate=AsyncMock())
    core.memory_store = None
    core.seed_biography_once = AsyncMock(return_value=0)
    core.migrate_history_once = AsyncMock(return_value=0)
    core.self_knowledge = MagicMock(refresh_known_terms=AsyncMock())
    identity.identity_core.flush_pending_cache_sync = AsyncMock()
    return core


def _mood_pull(alpha, prior=0.20, target=0.60):
    return (1 - alpha) * prior + alpha * target


@pytest.mark.asyncio
async def test_prompt_and_coefficients_read_the_hydrated_profile(tmp_path):
    core = _service(tmp_path, _Store(DURABLE, {"relationship": "Old Friend"}))
    assert core.state.alpha == pytest.approx(0.1)
    assert _mood_pull(core.state.alpha) == pytest.approx(0.24)

    await core.initialize()

    assert core.identity.persona.name == "Durable"
    assert "Durable" in core.identity.get_persona_prompt("")
    assert core.state.persona is core.identity.persona
    assert core.state.alpha == pytest.approx(0.3)
    assert _mood_pull(core.state.alpha) == pytest.approx(0.32)
    assert core.state.current_state.cortisol_halflife_s == pytest.approx(6000.0)


@pytest.mark.asyncio
async def test_rebind_keeps_persisted_dynamic_state(tmp_path):
    """Mood, trust and the phasic hormone fields written before the restart
    survive; only the static temperament changes."""
    first = _service(tmp_path, None)
    first.state.current_state.mood = 0.42
    first.state.current_state.trust_benevolence = 0.81
    first.state.current_state.attachment = 0.37
    await first.state.persist_state()

    core = _service(tmp_path, _Store(DURABLE, {"relationship": "Old Friend"}))
    await core.initialize()

    assert core.state.alpha == pytest.approx(0.3)
    assert core.state.current_state.mood == pytest.approx(0.42)
    assert core.state.current_state.trust_benevolence == pytest.approx(0.81)
    assert core.state.current_state.attachment == pytest.approx(0.37)


@pytest.mark.asyncio
async def test_no_durable_record_keeps_the_boot_profile(tmp_path):
    core = _service(tmp_path, _Store(None, None))
    await core.initialize()
    assert core.identity.persona.name == "Boot"
    assert core.state.alpha == pytest.approx(0.1)
    assert core.state.current_state.cortisol_halflife_s == pytest.approx(3000.0)


@pytest.mark.asyncio
async def test_repeated_hydration_is_stable(tmp_path):
    core = _service(tmp_path, _Store(DURABLE, {"relationship": "Old Friend"}))
    await core.initialize()
    core.state.current_state.mood = 0.5
    await core.initialize()
    assert core.state.alpha == pytest.approx(0.3)
    assert core.state.current_state.cortisol_halflife_s == pytest.approx(6000.0)


def test_rebind_touches_only_static_temperament(tmp_path):
    state = StateService(graph_store=None, db_path=str(tmp_path / "s.db"))
    state.current_state.mood = 0.33
    state.current_state.baseline_valence = 0.12
    state.current_state.cortisol_phasic_peak = 0.4
    from app.persona import PersonaProfile

    resolved = PersonaProfile(valence_drift_rate=0.6, mood_decay_rate=0.2)
    state.rebind_temperament(resolved)

    assert state.alpha == pytest.approx(0.6)
    assert state.lambda_decay == pytest.approx(0.2)
    assert state.current_state.mood == pytest.approx(0.33)
    assert state.current_state.baseline_valence == pytest.approx(0.12)
    assert state.current_state.cortisol_phasic_peak == pytest.approx(0.4)
