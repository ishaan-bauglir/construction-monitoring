"""Tier-2 engineering attribute battery (SigLIP2 zero-shot, no VLM).

Fixed construction vocabulary: identity / stage / condition / workface state.
Each attribute is a small caption set scored against the crop; winner + margin
stored so CSV stays columnar. Deterministic, offline, CPU-cheap (~100ms/set).
"""
from __future__ import annotations

ATTRIBUTE_SETS = {
    "identity": [
        "a reinforced concrete column",
        "a concrete shear wall",
        "a concrete floor slab",
        "steel reinforcement bars",
        "timber formwork panels",
        "scaffolding",
        "stacked construction materials",
    ],
    "stage": [
        "freshly poured wet concrete",
        "recently cast concrete with formwork still attached",
        "cured finished concrete surface",
        "bare formwork before pouring",
    ],
    "condition": [
        "intact undamaged concrete surface",
        "concrete surface with visible cracks",
        "concrete with rust staining",
        "concrete with exposed reinforcement",
        "weathered stained concrete surface",
    ],
    "workface": [
        "formwork still in place",
        "formwork removed",
        "reinforcement protruding for next pour",
        "active work area with equipment",
    ],
}

ENGINEER_LABELS = {
    "identity": "element_identity",
    "stage": "construction_stage",
    "condition": "condition",
    "workface": "workface_state",
}


def run_battery(crop, score_fn) -> dict:
    """score_fn(captions)->list[float]; returns {attr: {value, score, margin}}."""
    out = {}
    for attr, captions in ATTRIBUTE_SETS.items():
        try:
            scores = list(score_fn(captions))
        except Exception as exc:  # noqa: BLE001
            out[attr] = {"value": "unknown", "score": 0.0, "margin": 0.0,
                         "error": f"{type(exc).__name__}: {exc}"}
            continue
        if not scores:
            out[attr] = {"value": "unknown", "score": 0.0, "margin": 0.0}
            continue
        best = max(range(len(scores)), key=lambda k: scores[k])
        ordered = sorted(scores, reverse=True)
        margin = round(float(ordered[0] - ordered[1]), 4) if len(ordered) > 1 else 0.0
        out[attr] = {"value": captions[best], "score": round(float(scores[best]), 4),
                     "margin": margin}
    return out


def summarize(battery: dict) -> str:
    parts = []
    try:
        parts.append("identity: %s (%.2f)" % (battery["identity"]["value"],
                                              battery["identity"]["score"]))
        parts.append("stage: %s (%.2f)" % (battery["stage"]["value"],
                                           battery["stage"]["score"]))
        parts.append("condition: %s (%.2f)" % (battery["condition"]["value"],
                                               battery["condition"]["score"]))
        parts.append("workface: %s (%.2f)" % (battery["workface"]["value"],
                                              battery["workface"]["score"]))
    except (KeyError, TypeError):
        return "attribute battery incomplete"
    return " · ".join(parts)
