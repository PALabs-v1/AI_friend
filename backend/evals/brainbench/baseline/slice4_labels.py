"""Label-count probe for the slice 4 seed list. No model call, oracle labels only."""

from __future__ import annotations

import sys

from evals.lifesim.generate import build
from evals.lifesim.personas import PANEL

horizon = sys.argv[1] if len(sys.argv) > 1 else "60t"
print(list(PANEL))
for seed, arch in zip(range(1000, 1005), PANEL, strict=False):
    sim, turns, ann, _p, _a = build(seed, arch, horizon)
    pos = sum(a.user_valence > 0.1 for a in ann)
    neg = sum(a.user_valence < -0.1 for a in ann)
    print(seed, arch, len(turns), "pos", pos, "neg", neg, "|", turns[0].text[:60])
