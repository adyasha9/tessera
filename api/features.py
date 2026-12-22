"""Feature definitions. This class is the complete list of what Tessera accepts.

demo/human.js must send only these names. Anything else is rejected with a 422.
Null means "this could not be observed" (no mouse exists, too few keystrokes to
measure rhythm). Zero means "observed, and it was zero". Never swap one for the other.

Step 5 adds the model's feature engineering here.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt

# Strict types: "12" is not a number and true is not a count.
Count = Annotated[StrictInt, Field(ge=0)] | None
Measure = Annotated[StrictFloat, Field(ge=0, allow_inf_nan=False)] | None
Ratio = Annotated[StrictFloat, Field(ge=0, le=1, allow_inf_nan=False)] | None
Correlation = Annotated[StrictFloat, Field(ge=-1, le=1, allow_inf_nan=False)] | None


class Features(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 1. Automation fingerprint
    webdriver: StrictBool | None = None
    headless_flag_count: Count = None
    untrusted_event_count: Count = None  # events fired by scripts, not by the browser

    # 2. Time to first interaction
    time_to_first_interaction_ms: Measure = None

    # 3. Keystroke timing (intervals only; pauses over 2 s are excluded)
    keystroke_count: Count = None
    key_interval_mean_ms: Measure = None
    key_interval_std_ms: Measure = None
    key_interval_min_ms: Measure = None
    key_interval_cv: Measure = None

    # 4. Corrections
    backspace_count: Count = None
    correction_ratio: Ratio = None

    # 5. Mouse path
    mouse_available: StrictBool | None = None
    mouse_sample_count: Count = None
    mouse_distance_px: Measure = None
    mouse_straightness: Ratio = None  # 1 = perfectly straight strokes
    mouse_curvature_rad: Measure = None  # mean turn between samples
    mouse_velocity_variance: Measure = None  # (px/ms)^2
    mouse_direction_changes: Count = None  # turns sharper than 30 degrees

    # 6. Focus and blur
    field_focus_count: Count = None
    field_blur_count: Count = None
    window_blur_count: Count = None

    # 7. Fill duration vs answer length (free-text fields only)
    total_fill_time_ms: Measure = None
    fastest_field_ms_per_char: Measure = None
    duration_length_correlation: Correlation = None

    # 8. Paste and script-set values
    paste_count: Count = None
    fields_without_keys_count: Count = None  # filled with no typing and no paste
    fields_without_input_count: Count = None  # changed with no genuine input event
