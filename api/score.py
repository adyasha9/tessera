"""Rules baseline: starts at 1.0 and subtracts a penalty for each bot-like signal.

Each signal reports a badness from 0 (human-like) to 1 (bot-like), or None when it could
not be observed. Penalty = badness x weight. Unobserved signals cost nothing, and the
remaining weights are scaled up to make up for them. Nothing is learned from data here.
"""

# Pairs written (bot, human) are ramps: badness is 1 at the first value, 0 at the second,
# and changes linearly in between. "typical" ranges only appear in explanations.
CONFIG = {
    # Verdict thresholds
    "allow_at": 0.70,
    "challenge_at": 0.40,

    # Signal 1, automation fingerprint, is a hard cap rather than a weight.
    "automation_cap": 0.20,

    # Largest possible penalty per signal. They add up to 1.80, not 1.00, so that a few
    # strong signals can block without every signal having to look bad.
    "weights": {
        "keystroke_timing": 0.45,
        "fill_speed": 0.35,
        "mouse_path": 0.35,         # a perfectly straight path is close to impossible by hand
        "first_interaction": 0.20,
        "paste_or_script": 0.20,
        "focus": 0.15,
        "corrections": 0.10,      # plenty of careful typists never press backspace
    },

    # Missing signals
    "max_weight_scale": 1.5,      # limit on scaling, so one odd signal cannot decide alone
    "min_observed_weight": 0.80,  # with less evidence than this, never ALLOW...
    "low_evidence_cap": 0.69,     # ...but CHALLENGE instead

    # Autofill and password managers fill fields instantly, without key presses. Badness
    # for that is multiplied by the first number when typing rhythm or mouse movement
    # looks human, and by the second when neither does.
    "autofill_factor_with_human_signs": 0.20,
    "autofill_factor_alone": 0.60,
    "human_sign_below": 0.25,     # badness under this counts as looking human

    # Signal 2: first interaction
    "first_interaction_ms": (200, 800),
    # Signal 3: keystroke timing. The worse of the two counts.
    "key_cv": (0.15, 0.35),
    "key_mean_ms": (30, 80),      # 80 ms per key is about 150 words per minute
    "key_cv_typical": "0.4-1.2",
    "key_mean_typical": "120-350 ms",
    # Signal 4: corrections. Zero only means something after this many key presses.
    "corrections_min_keys": 40,
    # Signal 5: mouse path. The worse of the two counts.
    "mouse_straightness": (0.995, 0.97),
    "mouse_velocity_variance": (0.005, 0.03),
    "mouse_never_moved": 0.50,    # only half: keyboard-only users are real people
    # Signal 7: fill speed
    "fastest_field_ms_per_char": (15, 50),
    "fill_speed_typical": "100-600 ms",
    # Signal 8: paste
    "paste_count": (4, 0),
}


def ramp(value, limits):
    """Badness between 0 and 1. Works whichever way round the limits are."""
    bot, human = limits
    return min(1.0, max(0.0, (value - human) / (bot - human)))


# ---------- Signals: each returns (badness or None, plain-English explanation) ----------


def keystroke_timing(f):
    cv, average = f.get("key_interval_cv"), f.get("key_interval_mean_ms")
    if cv is None or average is None:
        return None, "too few keystrokes to measure typing rhythm"
    uniform = ramp(cv, CONFIG["key_cv"])
    fast = ramp(average, CONFIG["key_mean_ms"])
    rhythm = f"CV {cv:.2f}, human typical {CONFIG['key_cv_typical']}"
    speed = f"{average:.1f} ms between keys, human typical {CONFIG['key_mean_typical']}"
    if uniform == fast == 0:
        return 0.0, f"keystroke timing varies naturally ({rhythm})"
    if fast >= uniform:
        return fast, f"typing impossibly fast ({speed})" if fast == 1 else (
            f"typing unusually fast ({speed})")
    return uniform, f"keystroke timing too uniform ({rhythm})"


def corrections(f):
    ratio, keys = f.get("correction_ratio"), f.get("keystroke_count")
    if ratio is None:
        return None, "no typing to check for corrections"
    if ratio > 0:
        return 0.0, f"made corrections while typing ({ratio:.1%} of edits)"
    if keys is None or keys < CONFIG["corrections_min_keys"]:
        return None, "too little typing to expect corrections"
    return 1.0, f"no corrections in {keys} key presses"


def mouse_path(f):
    if not f.get("mouse_available"):
        return None, "no mouse on this device"
    if f.get("mouse_sample_count") == 0:
        return CONFIG["mouse_never_moved"], "a mouse is available but never moved"
    straightness, spread = f.get("mouse_straightness"), f.get("mouse_velocity_variance")
    if straightness is None or spread is None:
        return None, "too little mouse movement to judge its path"
    straight = ramp(straightness, CONFIG["mouse_straightness"])
    steady = ramp(spread, CONFIG["mouse_velocity_variance"])
    if straight == steady == 0:
        return 0.0, f"mouse path curves and changes speed naturally (straightness {straightness:.2f})"
    if straight >= steady:
        return straight, f"mouse path too straight ({straightness:.3f}, where 1 is a perfect line)"
    return steady, f"mouse speed too constant (velocity variance {spread:.3f})"


def first_interaction(f):
    delay = f.get("time_to_first_interaction_ms")
    if delay is None:
        return None, "no first interaction was observed"
    badness = ramp(delay, CONFIG["first_interaction_ms"])
    if badness == 0:
        return 0.0, f"took {delay / 1000:.1f} s to start, a normal pause"
    return badness, f"started {delay:.0f} ms after the page loaded, faster than people react"


def focus(f):
    count = f.get("field_focus_count")
    if count is None or f.get("fastest_field_ms_per_char") is None:
        return None, "no filled text fields to check for focus"
    if count == 0:
        return 1.0, "text fields were filled but never focused"
    return 0.0, f"text fields were focused normally ({count} times)"


def may_be_autofill(f):
    """True when some text arrived without typing. On touch devices with no key events
    fields_without_keys_count is null, so autofill cannot be ruled out there either."""
    without_keys = f.get("fields_without_keys_count")
    return (without_keys is None or without_keys > 0
            or bool(f.get("fields_without_input_count")) or bool(f.get("paste_count")))


def fill_speed(f, autofill_factor):
    speed = f.get("fastest_field_ms_per_char")
    if speed is None:
        return None, "no filled text fields to time"
    badness = ramp(speed, CONFIG["fastest_field_ms_per_char"])
    detail = f"{speed:.1f} ms per character, human typical {CONFIG['fill_speed_typical']}"
    if badness == 0:
        return 0.0, f"fields were filled at a believable speed (fastest {detail})"
    if may_be_autofill(f):
        return badness * autofill_factor, f"a field was filled very fast, possibly by autofill ({detail})"
    return badness, f"a field was filled too fast for its length ({detail})"


def paste_or_script(f, autofill_factor):
    no_keys = f.get("fields_without_keys_count")
    no_input = f.get("fields_without_input_count")
    scripted = f.get("untrusted_event_count")
    pastes = f.get("paste_count")
    if no_keys is None and no_input is None and scripted is None and pastes is None:
        return None, "paste and script activity was not measured"
    found = []
    if pastes:
        found.append((ramp(pastes, CONFIG["paste_count"]), f"pasted {pastes} time(s)"))
    if no_input:
        found.append((autofill_factor, f"{no_input} field(s) changed without any input event "
                                       "(a script, or possibly autofill)"))
    if no_keys:
        found.append((autofill_factor, f"{no_keys} field(s) filled without typing "
                                       "(a script, or possibly autofill)"))
    if scripted:
        found.append((autofill_factor, f"{scripted} input event(s) came from a script "
                                       "(a bot, or possibly a password manager)"))
    if not found:
        return 0.0, "no pasted or script-filled fields"
    return max(found, key=lambda item: item[0])


def automation(f):
    """Signal 1. Returns an explanation if the browser shows it is automated."""
    if f.get("webdriver"):
        return "browser reports it is automated (navigator.webdriver is true)"
    if f.get("headless_flag_count"):
        return f"browser looks headless ({f['headless_flag_count']} flag(s) found)"
    return None


# ---------- Scoring ----------


def verdict_for(score):
    if score >= CONFIG["allow_at"]:
        return "ALLOW"
    return "CHALLENGE" if score >= CONFIG["challenge_at"] else "BLOCK"


def score_session(f):
    """Score one feature dict. Returns the score, verdict and top-3 explanations.

    duration_length_correlation is left out on purpose: with four text fields, even
    unrelated numbers often correlate strongly. It is stored for the model only.
    """
    signals = {
        "keystroke_timing": keystroke_timing(f),
        "corrections": corrections(f),
        "mouse_path": mouse_path(f),
        "first_interaction": first_interaction(f),
        "focus": focus(f),
    }
    looks_human = any(
        signals[name][0] is not None and signals[name][0] < CONFIG["human_sign_below"]
        for name in ("keystroke_timing", "mouse_path")
    )
    factor = CONFIG["autofill_factor_with_human_signs" if looks_human else "autofill_factor_alone"]
    signals["fill_speed"] = fill_speed(f, factor)
    signals["paste_or_script"] = paste_or_script(f, factor)

    # Renormalize: share the weight of unobserved signals among the observed ones.
    weights = CONFIG["weights"]
    observed = sum(weights[name] for name, (badness, _) in signals.items() if badness is not None)
    scale = min(sum(weights.values()) / observed, CONFIG["max_weight_scale"]) if observed else 0

    penalties = {
        name: badness * weights[name] * scale
        for name, (badness, _) in signals.items() if badness is not None
    }
    score = max(0.0, 1.0 - sum(penalties.values()))

    # Largest penalty first, then human-like signals by weight, then unobserved ones.
    ranked = sorted(signals, key=lambda name: (
        name not in penalties, -penalties.get(name, 0), -weights[name]))
    explanations = [
        {"signal": name, "effect": round(-penalties.get(name, 0), 3) + 0.0, "text": signals[name][1]}
        for name in ranked
    ]

    def cap(limit, name, text):
        nonlocal score
        capped = min(score, limit)
        explanations.insert(0, {"signal": name, "effect": round(capped - score, 3), "text": text})
        score = capped

    if observed < CONFIG["min_observed_weight"]:
        cap(CONFIG["low_evidence_cap"], "low_evidence",
            "too little interaction was observed to be confident either way")
    if automated := automation(f):
        cap(CONFIG["automation_cap"], "automation", automated)

    score = round(score, 3)
    return {"score": score, "verdict": verdict_for(score), "explanations": explanations[:3]}
