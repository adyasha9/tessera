# Evaluation plan (pre-registered)

Written on 2026-12-22, before any model was trained and before any human session was in the
dataset. The git history of this file shows what was decided when. Changes go in the log
at the end; earlier choices are never silently edited.

**Already known when this was written:** the rules baseline allows 86 of the 224 bot
sessions (38%), or 86 of the 184 that hide their automation flags (47%). The rules' mouse
weight was raised once after seeing `bot_smart` runs, and the developer's own session was
used as a check. The rules are now frozen, but their bot results are not a blind test.

## Question

How often does Tessera wrongly stop a real person, and how many bots does it let through?
Four scorers are compared on exactly the same sessions:

1. Rules baseline (nothing is trained)
2. Logistic regression
3. Random forest
4. Random forest without the `webdriver` feature (ablation)

## Data

- **Humans (label 1):** at least 30 sessions from at least 10 people, at least a third on
  phones, collected as described in COLLECTING.md. Training does not start below this
  without an explicit decision, recorded in the log.
  These sessions stay private in `data/human_sessions.jsonl`, which git ignores.
- **Bots (label 0):** the 224 sessions, 8 from each of 28 configs, already in the dataset.
- **Exclusions:** a session may be removed only before training, and only because it was a
  test entry, was saved under the wrong code, or its owner withdrew. Never because of its
  score. Each removal is logged.

## What is public and what is private

| Public | Private (ignored by git) |
|---|---|
| Code, this plan, the bot dataset, aggregate metrics, `api/model_card.json` | Human sessions, the scoring database, the trained model `api/model.joblib` |

The model is private because a trained random forest stores split values taken from its
training data, which could reveal details of individual human sessions.

**The tradeoff:** others can read and rerun the method with their own human sessions. They
cannot reproduce the exact numbers reported here or check them against the original data. A
fresh copy of the repo has no trained model, so it scores with the rules baseline until
someone trains one.

## Frozen choices

**Verdicts:** ALLOW at 0.70 or above, CHALLENGE from 0.40 to below 0.70, BLOCK below 0.40.
Scores are the model's output for "human". With class weighting these are not calibrated
probabilities, and the thresholds will not be moved to compensate.

**Features (15):** `key_interval_mean_ms`, `key_interval_std_ms`, `key_interval_min_ms`,
`key_interval_cv`, `correction_ratio`, `mouse_distance_px`, `mouse_straightness`,
`mouse_velocity_variance`, `mouse_direction_changes`, `time_to_first_interaction_ms`,
`total_fill_time_ms`, `duration_length_correlation`, `paste_count`, `field_blur_count`,
`webdriver`.

`window_blur_count` is left out because headless bots cannot switch windows, so it would
separate this dataset without saying anything about real attackers.

**Missing values:** replaced by the training folds' median, plus a missing/not-missing
column for each feature that has gaps. All preparation is fitted on training folds only.

| Model | Settings (scikit-learn; anything not listed is the default) |
|---|---|
| Logistic regression | standardized features, `C=1.0`, `max_iter=1000`, `class_weight="balanced"` |
| Random forest | `n_estimators=500`, `min_samples_leaf=2`, `class_weight="balanced"`, `random_state=42` |

There is no hyperparameter search. There is too little human data to tune on and still test
fairly.

## Method: grouped cross-validation

This replaces a single train/test split, which would test only about 8 human sessions.

- 10 folds, or one per person if there are fewer than 10 people.
- People and bot configs are each shuffled (seed 42) and dealt out evenly across the folds.
- Each fold is scored by a model that never saw those people or those configs. Every session
  is therefore tested exactly once, and all results come from these held-out scores.
- **Stability check:** repeat with 20 other shuffles and report the lowest and highest
  result. Repeats show sensitivity to the split. They are not extra evidence.

## What is reported

**Human false positives, two definitions:**

| Name | Meaning |
|---|---|
| Blocked | a human session scoring below 0.40 |
| Not allowed | a human session scoring below 0.70 (includes blocked) |

Each is given as a count with an exact (Clopper-Pearson) 95% interval, in two ways:

- **By person (the headline):** people with at least one false positive, out of all people.
- **By session:** false-positive sessions out of all human sessions. This interval is too
  narrow, because sessions from one person are not independent.

**Bots:** the share allowed (0.70 or above), overall, for bots that hide their automation
flags, and per config.

**Also:** ROC-AUC, the full table of label against verdict, and precision and recall for
catching bots, where "caught" means scoring below 0.70. Precision depends on this dataset's
mix of bots and humans and would differ on a real site.

**Subgroups:** phone, keyboard-only and fast-typist results are counts only, never rates.
From the features, phone means `mouse_available` is false; keyboard-only means a mouse is
available but `mouse_sample_count` is 0; fast typist means `key_interval_mean_ms` is
below 130.

## Choosing the model

The candidates are logistic regression and the full random forest, compared on ROC-AUC.
The difference gets a 95% bootstrap interval (2,000 resamples of whole people and whole bot
configs). If that interval includes zero it is a tie, and **logistic regression wins**
because it is simpler to explain. Otherwise the higher ROC-AUC wins.

The saved model is then retrained on all the data. The reported numbers describe the
cross-validated procedure, not that final model directly.

## Shortcut checks

A model can score well by learning how the data was collected. These are always reported:

1. **Missing values only:** train logistic regression on just the missing/not-missing
   columns. A high ROC-AUC would mean device type gives the label away.
2. **Phones:** compare scores for human phones and bot phones.
3. **Feature reliance:** permutation importance on held-out folds. One dominant feature is
   investigated.
4. **No `webdriver`:** the ablation above.

A shortcut that is found gets reported. If it leads to a change, both the original and
changed results are published.

## What this cannot show

- **A low false-positive rate.** Zero mistakes among 10 people still allows a true rate of
  up to 31% (up to 12% for 30 independent sessions). About 72 people with no mistakes
  would be needed to get below 5%.
- **Performance on the public.** The people are the developer's family and friends, using
  one demo form.
- **Performance on new kinds of bot.** Held-out configs still share code with the training
  ones, so real attackers may do better than these results suggest.

The README will call this a proof of concept.

## Security decisions that affect what is visible

Decided before any human data was collected. They do not change the evaluation method.

- **Scores and reasons never reach the browser.** `/score` returns only the verdict and a
  token. The token and `/verify` do not contain the score either, because a bot that got
  through could use it to improve. Evaluation reads scores on the server instead.
- **Each token works once.** A valid token is refused the second time it is presented.
  This stops one token vouching for many submissions. It does not stop someone completing
  the form again for each submission.

## Change log

| Date | Change | Reason | Had results been seen? |
|---|---|---|---|
| 2026-12-22 | First version | – | No |
| 2026-12-22 | Human sessions kept in a private file instead of the public dataset. Method unchanged. | Participants' privacy | No |
| 2026-12-22 | Trained model file kept private; `model_card.json` stays public. Method unchanged. | A forest stores values from its training data | No |
| 2026-12-22 | Scores removed from tokens and `/verify`; tokens made single-use. Method unchanged. | Security | No |
