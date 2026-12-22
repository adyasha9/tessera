"""Rules scorer tests. Run: .venv/bin/python -m unittest tests.test_score -v

HUMAN and PHONE are hand-written examples, not recordings of real people.
AUTOMATED_BROWSER is the payload recorded from an automated browser in step 2.
"""

import unittest

from api.features import Features
from api.score import CONFIG, score_session

HUMAN = {
    "webdriver": False, "headless_flag_count": 0, "untrusted_event_count": 0,
    "time_to_first_interaction_ms": 3200.0,
    "keystroke_count": 140, "key_interval_mean_ms": 190.0, "key_interval_std_ms": 118.0,
    "key_interval_min_ms": 31.0, "key_interval_cv": 0.62,
    "backspace_count": 6, "correction_ratio": 0.045,
    "mouse_available": True, "mouse_sample_count": 90, "mouse_distance_px": 2900.0,
    "mouse_straightness": 0.87, "mouse_curvature_rad": 0.4,
    "mouse_velocity_variance": 0.5, "mouse_direction_changes": 21,
    "field_focus_count": 4, "field_blur_count": 4, "window_blur_count": 0,
    "total_fill_time_ms": 48000.0, "fastest_field_ms_per_char": 210.0,
    "duration_length_correlation": 0.8,
    "paste_count": 0, "fields_without_keys_count": 0, "fields_without_input_count": 0,
}

NO_MOUSE = {
    "mouse_available": False, "mouse_sample_count": None, "mouse_distance_px": None,
    "mouse_straightness": None, "mouse_curvature_rad": None,
    "mouse_velocity_variance": None, "mouse_direction_changes": None,
}
NO_KEYBOARD = {
    "keystroke_count": None, "key_interval_mean_ms": None, "key_interval_std_ms": None,
    "key_interval_min_ms": None, "key_interval_cv": None, "backspace_count": None,
    "correction_ratio": None, "fields_without_keys_count": None,
}
PHONE = {**HUMAN, **NO_MOUSE, **NO_KEYBOARD}

AUTOMATED_BROWSER = {
    "webdriver": False, "headless_flag_count": 0, "untrusted_event_count": 0,
    "time_to_first_interaction_ms": 6611.4,
    "keystroke_count": 35, "key_interval_mean_ms": 1.61, "key_interval_std_ms": 0.258,
    "key_interval_min_ms": 1.3, "key_interval_cv": 0.16,
    "backspace_count": 1, "correction_ratio": 0.029,
    "mouse_available": True, "mouse_sample_count": 1, "mouse_distance_px": 0,
    "mouse_straightness": None, "mouse_curvature_rad": None,
    "mouse_velocity_variance": None, "mouse_direction_changes": None,
    "field_focus_count": 4, "field_blur_count": 4, "window_blur_count": 0,
    "total_fill_time_ms": 101.7, "fastest_field_ms_per_char": 0.711,
    "duration_length_correlation": -0.457,
    "paste_count": 0, "fields_without_keys_count": 1, "fields_without_input_count": 0,
}

UNIFORM = {"key_interval_cv": 0.05, "key_interval_std_ms": 5.0, "key_interval_mean_ms": 100.0}
AUTOFILLED = {"fields_without_keys_count": 2, "fields_without_input_count": 2,
              "untrusted_event_count": 4, "fastest_field_ms_per_char": 0.0}


def score(base, **changes):
    # Going through Features proves each example is a payload the API would accept.
    return score_session(Features(**{**base, **changes}).model_dump())


class VerdictTests(unittest.TestCase):
    def test_clean_human_is_allowed(self):
        result = score(HUMAN)
        self.assertEqual(result["verdict"], "ALLOW")
        self.assertGreaterEqual(result["score"], 0.70)

    def test_webdriver_is_blocked_even_when_behavior_looks_human(self):
        result = score(HUMAN, webdriver=True)
        self.assertEqual(result["verdict"], "BLOCK")
        self.assertLessEqual(result["score"], CONFIG["automation_cap"])
        self.assertEqual(result["explanations"][0]["signal"], "automation")

    def test_headless_browser_is_blocked(self):
        self.assertEqual(score(HUMAN, headless_flag_count=1)["verdict"], "BLOCK")

    def test_automated_browser_from_step_2_is_blocked(self):
        self.assertLess(score(AUTOMATED_BROWSER)["score"], 0.40)


class KeystrokeTests(unittest.TestCase):
    def test_uniform_timing_is_penalized_and_explained(self):
        result = score(HUMAN, **UNIFORM)
        self.assertLess(result["score"], CONFIG["allow_at"])
        top = result["explanations"][0]
        self.assertEqual(top["signal"], "keystroke_timing")
        self.assertIn("too uniform (CV 0.05, human typical 0.4-1.2)", top["text"])

    def test_more_uniform_timing_never_scores_higher(self):
        scores = [score(HUMAN, key_interval_cv=cv)["score"] for cv in (0.5, 0.3, 0.25, 0.2, 0.1)]
        self.assertEqual(scores, sorted(scores, reverse=True))


class MissingSignalTests(unittest.TestCase):
    def test_phone_without_mouse_or_keyboard_is_allowed(self):
        self.assertEqual(score(PHONE)["verdict"], "ALLOW")

    def test_missing_signals_cost_nothing(self):
        self.assertEqual(score(PHONE)["score"], score(HUMAN)["score"])

    def test_remaining_weights_grow_when_signals_are_missing(self):
        full = score(HUMAN, **UNIFORM)["explanations"][0]["effect"]
        no_mouse = score(HUMAN, **UNIFORM, **NO_MOUSE)["explanations"][0]["effect"]
        self.assertLess(no_mouse, full)

    def test_phone_autofill_is_challenged_not_blocked(self):
        result = score(PHONE, fastest_field_ms_per_char=0.0, fields_without_input_count=4)
        self.assertEqual(result["verdict"], "CHALLENGE")

    def test_scripted_fill_on_a_phone_is_blocked(self):
        result = score(PHONE, time_to_first_interaction_ms=None, field_focus_count=0,
                       field_blur_count=0, total_fill_time_ms=None,
                       fastest_field_ms_per_char=0.0, fields_without_input_count=4)
        self.assertEqual(result["verdict"], "BLOCK")

    def test_empty_payload_is_challenged_not_allowed(self):
        result = score({})
        self.assertEqual(result["verdict"], "CHALLENGE")
        self.assertEqual(result["explanations"][0]["signal"], "low_evidence")


class AutofillTests(unittest.TestCase):
    def test_autofill_with_human_signs_is_a_small_penalty(self):
        result = score(HUMAN, **AUTOFILLED)
        self.assertEqual(result["verdict"], "ALLOW")
        self.assertLessEqual(score(HUMAN)["score"] - result["score"], 0.15)

    def test_instant_typed_field_gets_no_autofill_discount(self):
        self.assertLess(score(HUMAN, fastest_field_ms_per_char=0.0)["score"],
                        score(HUMAN, **AUTOFILLED)["score"])


class ExplanationTests(unittest.TestCase):
    def test_always_three_and_worst_first(self):
        for payload in (HUMAN, PHONE, AUTOMATED_BROWSER, {}):
            result = score(payload)
            self.assertEqual(len(result["explanations"]), 3)
            self.assertTrue(0 <= result["score"] <= 1)
        effects = [e["effect"] for e in score(AUTOMATED_BROWSER)["explanations"]]
        self.assertEqual(effects, sorted(effects))

    def test_correlation_does_not_affect_rules(self):
        self.assertEqual(score(HUMAN, duration_length_correlation=-1.0), score(HUMAN))


if __name__ == "__main__":
    unittest.main()
