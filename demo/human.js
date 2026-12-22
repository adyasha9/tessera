/*
 * Tessera collector.
 *
 * Integration: add data-tessera to your <form>, then include this script. On submit
 * it sends one flat set of numbers, booleans and nulls to /score, then fires a
 * "tessera:result" event on the form.
 *
 * Privacy: raw keystroke intervals and mouse points stay in memory in this tab and
 * are reduced to summary statistics before sending. Characters are never read. Answer
 * text is never read either, only its length.
 *
 * Null means "could not be observed"; zero means "observed, and it was zero".
 */
(() => {
  "use strict";

  const MOUSE_SAMPLE_MS = 50;      // keep at most one mouse point per 50 ms
  const MAX_MOUSE_POINTS = 1000;   // per session: 50 s of continuous movement
  const STROKE_GAP_MS = 200;       // a longer gap means the mouse stopped
  const MIN_TURN_STEP_PX = 3;      // angles between tiny steps are pixel noise
  const SHARP_TURN_RAD = Math.PI / 6;
  const TYPING_PAUSE_MS = 2000;    // a longer gap is thinking, not typing rhythm
  const MIN_SAMPLES = 5;           // fewer values than this give null, not a noisy statistic

  // Free-text inputs only. Password fields are left out on purpose.
  const TEXT_TYPES = new Set(["text", "search", "email", "url", "tel", "number"]);

  // Resolve the API from this script's own URL, so it works when embedded elsewhere.
  const endpoint = new URL("/score", document.currentScript.src);

  // ---------- Statistics ----------

  const sum = (values) => values.reduce((total, value) => total + value, 0);
  const mean = (values) => sum(values) / values.length;
  const variance = (values) => {
    const average = mean(values);
    return mean(values.map((value) => (value - average) ** 2));
  };
  const round = (value) => (Number.isFinite(value) ? Math.round(value * 1000) / 1000 : null);

  function correlation(xs, ys) {
    const spread = Math.sqrt(variance(xs) * variance(ys));
    if (spread === 0) return null;
    const mx = mean(xs);
    const my = mean(ys);
    const value = mean(xs.map((x, i) => (x - mx) * (ys[i] - my))) / spread;
    return Math.max(-1, Math.min(1, value));
  }

  // ---------- Device checks ----------

  function hasMouse() {
    return matchMedia("(any-hover: hover)").matches && matchMedia("(any-pointer: fine)").matches;
  }

  // Only the number of flags leaves the browser, never the user agent itself.
  function headlessFlagCount() {
    return [
      /Headless/i.test(navigator.userAgent),
      !navigator.languages || navigator.languages.length === 0,
      window.outerWidth === 0 && window.outerHeight === 0,
    ].filter(Boolean).length;
  }

  function isTextField(element) {
    return element instanceof HTMLTextAreaElement ||
      (element instanceof HTMLInputElement && TEXT_TYPES.has(element.type));
  }

  // ---------- Collector: one per form ----------

  function watch(form) {
    let session;

    function startSession() {
      session = {
        startedAt: performance.now(),
        firstInteractionAt: null,
        untrustedEvents: 0,
        keystrokes: 0,
        keyIntervals: [],
        lastKeyAt: null,
        insertions: 0,
        backspaces: 0,
        mousePoints: [],
        focuses: 0,
        blurs: 0,
        windowBlurs: 0,
        pastes: 0,
        activeField: null,
        activeSince: null,
        fields: new Map(),
      };
      for (const element of form.elements) {
        if (isTextField(element)) fieldState(element, element.value.length);
      }
    }

    function fieldState(element, initialLength = 0) {
      if (!session.fields.has(element)) {
        session.fields.set(element, {
          initialLength, focusedMs: 0, keyPending: false, typed: false, pasted: false, hadInput: false,
        });
      }
      return session.fields.get(element);
    }

    function openField(element, now) {
      if (session.activeField === element) return;
      closeField(now);
      session.activeField = element;
      session.activeSince = now;
      session.lastKeyAt = null; // moving between fields is not typing rhythm
    }

    function closeField(now) {
      if (session.activeField) {
        fieldState(session.activeField).focusedMs += now - session.activeSince;
      }
      session.activeField = null;
    }

    function noteInteraction() {
      session.firstInteractionAt ??= performance.now();
    }

    // Returns true for a genuine event on a text field. Scripted events are only counted.
    function accept(event) {
      if (!isTextField(event.target)) return false;
      if (!event.isTrusted) {
        session.untrustedEvents += 1;
        return false;
      }
      openField(event.target, performance.now());
      return true;
    }

    // Records WHEN a key went down, never WHICH key. This handler does not read
    // event.key, event.code, event.keyCode or event.which, not even to find backspaces.
    function onKeydown(event) {
      noteInteraction();
      if (event.repeat || !accept(event)) return; // ignore auto-repeat from a held key

      const now = event.timeStamp;
      if (session.lastKeyAt !== null) {
        const interval = now - session.lastKeyAt;
        if (interval <= TYPING_PAUSE_MS) session.keyIntervals.push(interval);
      }
      session.lastKeyAt = now;
      session.keystrokes += 1;
      fieldState(event.target).keyPending = true;
    }

    // Counts corrections from inputType, the browser's name for the kind of edit
    // ("insertText", "deleteContentBackward"). event.data holds the typed text and is
    // never read. This also works on phone keyboards, which often hide the key.
    function onInput(event) {
      noteInteraction();
      if (!accept(event)) return;

      const field = fieldState(event.target);
      const kind = event.inputType || "";
      if (/^delete.*Backward$/.test(kind)) {
        session.backspaces += 1;
      } else if (/^insert(Text|CompositionText|LineBreak)$/.test(kind)) {
        session.insertions += 1;
        // A field counts as typed only when a key press led to inserted text. A lone Tab
        // or Backspace is not enough, or bots could press one to hide a scripted fill.
        if (field.keyPending) field.typed = true;
      }
      field.keyPending = false;
      field.hadInput = true;
    }

    // Notes that a paste happened. event.clipboardData is never read.
    function onPaste(event) {
      noteInteraction();
      if (!accept(event)) return;
      session.pastes += 1;
      fieldState(event.target).pasted = true;
    }

    // pointermove, not mousemove: phones fire fake mousemove events on every tap.
    function onPointerMove(event) {
      if (event.pointerType !== "mouse" || !event.isTrusted) return;
      const points = session.mousePoints;
      if (points.length >= MAX_MOUSE_POINTS) return;
      const last = points[points.length - 1];
      if (last && event.timeStamp - last.t < MOUSE_SAMPLE_MS) return;
      points.push({ t: event.timeStamp, x: event.clientX, y: event.clientY });
    }

    function onFocusIn(event) {
      if (!isTextField(event.target)) return;
      session.focuses += 1;
      openField(event.target, performance.now());
    }

    function onFocusOut(event) {
      if (!isTextField(event.target)) return;
      session.blurs += 1;
      closeField(performance.now());
    }

    // ---------- Summaries ----------

    function keyFeatures(touchOnly) {
      const { keystrokes, keyIntervals, insertions, backspaces } = session;
      const edits = insertions + backspaces;
      const enough = keyIntervals.length >= MIN_SAMPLES;
      const average = enough ? mean(keyIntervals) : null;
      const deviation = enough ? Math.sqrt(variance(keyIntervals)) : null;
      return {
        // On a touch-only device, no key events means there may be no keyboard to observe.
        keystroke_count: keystrokes === 0 && touchOnly ? null : keystrokes,
        key_interval_mean_ms: enough ? round(average) : null,
        key_interval_std_ms: enough ? round(deviation) : null,
        key_interval_min_ms: enough ? round(Math.min(...keyIntervals)) : null,
        key_interval_cv: enough && average > 0 ? round(deviation / average) : null,
        backspace_count: edits > 0 ? backspaces : null,
        correction_ratio: edits > 0 ? round(backspaces / edits) : null,
      };
    }

    function mouseFeatures() {
      const points = session.mousePoints;
      const available = hasMouse() || points.length > 0;
      const features = {
        mouse_available: available,
        mouse_sample_count: available ? points.length : null,
        mouse_distance_px: null,
        mouse_straightness: null,
        mouse_curvature_rad: null,
        mouse_velocity_variance: null,
        mouse_direction_changes: null,
      };
      if (!available) return features;

      // Split the path into strokes wherever the mouse rested, so that several separate
      // trips across the page are not judged as one crooked line.
      const velocities = [];
      const turns = [];
      let distance = 0;
      let strokeDistance = 0; // distance covered inside strokes
      let chordDistance = 0;  // straight-line distance from each stroke's start to its end
      let strokeStart = points[0];
      let lastAngle = null;

      for (let i = 1; i < points.length; i += 1) {
        const from = points[i - 1];
        const to = points[i];
        const step = Math.hypot(to.x - from.x, to.y - from.y);
        const elapsed = to.t - from.t;
        distance += step;

        if (elapsed > STROKE_GAP_MS) {
          chordDistance += Math.hypot(from.x - strokeStart.x, from.y - strokeStart.y);
          strokeStart = to;
          lastAngle = null;
          continue;
        }
        strokeDistance += step;
        velocities.push(step / elapsed);
        if (step >= MIN_TURN_STEP_PX) {
          const angle = Math.atan2(to.y - from.y, to.x - from.x);
          if (lastAngle !== null) {
            const difference = Math.abs(angle - lastAngle);
            turns.push(Math.min(difference, 2 * Math.PI - difference));
          }
          lastAngle = angle;
        }
      }
      if (points.length > 0) {
        const end = points[points.length - 1];
        chordDistance += Math.hypot(end.x - strokeStart.x, end.y - strokeStart.y);
      }

      features.mouse_distance_px = round(distance);
      if (velocities.length >= MIN_SAMPLES) {
        features.mouse_velocity_variance = round(variance(velocities));
        if (strokeDistance > 0) {
          features.mouse_straightness = round(Math.min(1, chordDistance / strokeDistance));
        }
      }
      if (turns.length >= MIN_SAMPLES) {
        features.mouse_curvature_rad = round(mean(turns));
        features.mouse_direction_changes = turns.filter((turn) => turn > SHARP_TURN_RAD).length;
      }
      return features;
    }

    function fieldFeatures(now, touchOnly) {
      const lengths = [];
      const durations = [];
      let withoutKeys = 0;
      let withoutInput = 0;

      for (const [element, state] of session.fields) {
        const length = element.value.length; // the length only; the text is not kept
        const changed = state.hadInput || length !== state.initialLength;
        if (length === 0 || !changed) continue;
        const stillOpen = session.activeField === element ? now - session.activeSince : 0;
        lengths.push(length);
        durations.push(state.focusedMs + stillOpen);
        if (!state.typed && !state.pasted) withoutKeys += 1;
        if (!state.hadInput) withoutInput += 1;
      }

      const speeds = durations.map((duration, i) => duration / lengths[i]);
      const first = session.firstInteractionAt;
      return {
        total_fill_time_ms: first === null ? null : round(now - first),
        fastest_field_ms_per_char: speeds.length > 0 ? round(Math.min(...speeds)) : null,
        duration_length_correlation:
          lengths.length >= 3 ? round(correlation(durations, lengths) ?? NaN) : null,
        paste_count: session.pastes,
        // Dictation and some phone keyboards insert text without any key events.
        fields_without_keys_count: touchOnly && session.keystrokes === 0 ? null : withoutKeys,
        fields_without_input_count: withoutInput,
      };
    }

    function collect() {
      const now = performance.now();
      const mouse = mouseFeatures();
      const touchOnly = !mouse.mouse_available && navigator.maxTouchPoints > 0;
      const first = session.firstInteractionAt;
      return {
        webdriver: typeof navigator.webdriver === "boolean" ? navigator.webdriver : null,
        headless_flag_count: headlessFlagCount(),
        untrusted_event_count: session.untrustedEvents,
        time_to_first_interaction_ms: first === null ? null : round(first - session.startedAt),
        ...keyFeatures(touchOnly),
        ...mouse,
        field_focus_count: session.focuses,
        field_blur_count: session.blurs,
        window_blur_count: session.windowBlurs,
        ...fieldFeatures(now, touchOnly),
      };
    }

    async function send() {
      const features = collect(); // before any await, so the page cannot clear the form first
      let detail;
      try {
        const response = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ features }),
          keepalive: true, // let the request finish if the page navigates away
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        detail = { ok: true, result: await response.json() };
      } catch (error) {
        detail = { ok: false, error: String(error) };
      }
      // The host page decides what to do with the result; Tessera shows no UI.
      form.dispatchEvent(new CustomEvent("tessera:result", { detail }));
      // After a success, measure the next submission from scratch. After a failure, keep
      // the data so that a retry describes the same visit.
      if (detail.ok) startSession();
    }

    startSession();
    const early = { capture: true }; // run before the page's own handlers
    form.addEventListener("pointerdown", noteInteraction, early);
    form.addEventListener("keydown", onKeydown, early);
    form.addEventListener("input", onInput, early);
    form.addEventListener("paste", onPaste, early);
    form.addEventListener("focusin", onFocusIn, early);
    form.addEventListener("focusout", onFocusOut, early);
    form.addEventListener("submit", send, early);
    document.addEventListener("pointermove", onPointerMove, { capture: true, passive: true });
    window.addEventListener("blur", () => { session.windowBlurs += 1; });
  }

  function start() {
    document.querySelectorAll("form[data-tessera]").forEach(watch);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
