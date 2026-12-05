"""Present persisted decisions and corrections from the local history store."""
from html import escape
from math import ceil, floor, isfinite
from urllib.parse import quote


BOUNDARY_TEXT = ("The measurements are synthetic and the geometry is illustrative. "
                 "The causal model is fixed. The evidence covers the pilot only.")
HEADLINES = {"Repair": "The model sees a case for repair.",
             "Pending": "New evidence is in. The planner is rereading it.",
             "Defer": "The evidence no longer supports acting yet.",
             "Recommendation unchanged": "The new reading didn't change the picture.",
             "Cannot assess": "There isn't enough valid evidence to judge."}
CONFLICTS = {"bench-vs-target": "Bench result and target measurement disagree",
             "sensor-vs-structural": "Displacement reading and modeled structural response disagree",
             "none": "No recorded conflict"}
LEGACY_ACTIONS = {"structural_intervention": "Repair", "defer": "Defer", "sensor_correction": "Correct sensor"}
VALUES = {"before_mm": ("Before-pilot displacement", " mm"), "after_mm": ("After-pilot displacement", " mm"),
          "before_k": ("Before-pilot stiffness fraction", ""), "after_k": ("After-pilot stiffness fraction", ""),
          "fraction": ("Pilot dose fraction", ""), "value": ("Reading", "")}
UNCERTAINTIES = {"displacement_error": ("Displacement uncertainty per reading", " mm"),
                 "stiffness_error": ("Stiffness uncertainty", ""), "error_bound": ("Bench uncertainty", ""),
                 "sigma": ("Measurement uncertainty", "")}
ACTION_RANGES = {"structural_intervention": "Repair", "sensor_correction": "Correct sensor", "defer": "Defer"}
RANGE_BASES = {"before_pilot": "Action ranges use the model run before the pilot check.",
               "pilot_qualified": "Action ranges include the modeled pilot and bench efficacy bounds."}


def _number(value):
    return type(value) is int or (type(value) is float and isfinite(value))


def _text(value):
    return escape(str(value)) if value is not None else "Not recorded"


def _measurement(value, unit="", *, uncertainty=False):
    if _number(value):
        return f"{'± ' if uncertainty else ''}{value}{unit}"
    if value is None or value == "":
        return "Not recorded"
    return f"Invalid value <code>{_text(value)}</code>"


def _pilot(trace):
    return next((entry for entry in (trace or {}).get("evidence", [])
                 if "after_mm" in entry.get("values", {}) or "before_mm" in entry.get("values", {})), {})


def _reading_value(row, key, *, uncertainty=False):
    number = row.get("uncertainty" if uncertainty else "values", {}).get(key)
    return f"{number:g}" if _number(number) else "not recorded"


def _story(trace, outcome, parent=None):
    pilot = _pilot(trace)
    after = _reading_value(pilot, "after_mm")
    if outcome == "Repair":
        return ("Given the evidence recorded so far, repairing carried the lowest expected loss "
                "of the options the planner was allowed to choose.")
    if outcome == "Pending":
        before = _reading_value(_pilot(parent), "after_mm")
        error = _reading_value(pilot, "displacement_error", uncertainty=True)
        return (f"The reading changed from {before} mm to {after} mm (+/-{error} mm). "
                "The original decision stays on the record while the planner reassesses.")
    if outcome == "Defer":
        if parent and trace.get("conflict") == "sensor-vs-structural":
            return (f"The corrected reading of {after} mm falls outside what the model expected after the pilot. "
                    "The planner chose to wait instead of commit.")
        return f"The recorded after-pilot reading was {after} mm. The planner chose to wait instead of commit."
    if outcome == "Recommendation unchanged":
        if trace.get("action") == "structural_intervention":
            return (f"The corrected reading of {after} mm is still compatible with the model, "
                    "so the planner's recommendation stands.")
        return f"The planner kept its recommendation after reviewing the recorded reading of {after} mm."
    if outcome == "Cannot assess":
        check = trace.get("reason") or "not recorded"
        return f"The value entered couldn't be used: {check}. The planner declines to guess."
    return None


def _decision_copy(trace, outcome, parent=None):
    story = _story(trace, outcome, parent)
    headline = HEADLINES.get(outcome)
    reason = (None if outcome == "Pending" else trace.get("reason")) or "not recorded"
    return (f'<p class="ledger-headline">{_text(headline)}</p>' if headline else "") + (
        f'<p class="ledger-story">{_text(story)}</p>' if story else ""
    ) + (f'<div class="planner-words"><p>In the planner\'s own words</p>'
         f'<p class="ledger-reason" data-reason>{_text(reason)}</p></div>')


def _evidence_details(trace):
    entries = []
    for row in trace.get("evidence", []):
        fields = [(label, _measurement(row["values"][key], unit))
                  for key, (label, unit) in VALUES.items() if key in row.get("values", {})]
        fields.extend((label, _measurement(row["uncertainty"][key], unit, uncertainty=True))
                      for key, (label, unit) in UNCERTAINTIES.items() if key in row.get("uncertainty", {}))
        fields.append(("Capture timestamp (synthetic)", _text(row.get("timestamp"))))
        entries.append(f"<div><h4>{_text(row.get('source'))}</h4>{_readings(fields)}</div>")
    if not entries:
        return ""
    return (f'<details class="ledger-evidence"><summary>How this decision was reached '
            f'<small>(decision trace)</small></summary>{"".join(entries)}</details>')


def _readings(fields):
    return '<dl class="ledger-readings">' + "".join(
        f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in fields
    ) + "</dl>"


def _bounds(value):
    return (isinstance(value, (list, tuple)) and len(value) == 2
            and all(_number(item) for item in value) and value[0] <= value[1])


def _interval(bounds):
    if not _bounds(bounds):
        return "Unavailable"
    return f'<span title="{bounds[0]} to {bounds[1]} mm">{bounds[0]:.4f}–{bounds[1]:.4f} mm</span>'


def _scene_details(trace, *, correction=False, record_label="Latest record"):
    ranges = {} if correction else (trace.get("model_ranges") or {})
    intervals = ranges.get("action_intervals_mm") or {}
    pilot = _pilot(trace)
    measurement = pilot.get("values", {}).get("after_mm")
    uncertainty = pilot.get("uncertainty", {}).get("displacement_error")
    uncertainty_text = (f"±{uncertainty:g} mm per reading" if _number(uncertainty) else "Uncertainty unavailable")
    reading_text = (f'<strong title="{measurement} mm">{measurement:.4f} mm</strong>'
                    if _number(measurement) else "<strong>Unavailable</strong>")
    outcome = trace.get("outcome") or LEGACY_ACTIONS.get(trace.get("action"))
    if correction:
        summary = "Reassessment pending" if trace.get("status") == "pending" else "Correction recorded"
    else:
        summary = outcome or "Unavailable"
    reason = trace.get("reason") or "Unavailable"
    conflict = CONFLICTS.get(trace.get("conflict")) if trace.get("conflict") != "none" and not correction else None
    explanation = (f'<p class="fork-explanation">{_text(conflict)}</p>'
                   f'<details class="fork-reason"><summary>Planner reason</summary><p data-fork-reason>{_text(reason)}</p></details>'
                   if conflict else f'<p class="fork-explanation" data-fork-reason>{_text(reason)}</p>')
    basis = RANGE_BASES.get(ranges.get("basis"))
    valid = [interval for interval in intervals.values() if _bounds(interval)] if basis else []
    low = floor(min(0, *(interval[0] for interval in valid)) * 5) / 5 if valid else 0
    high = ceil(max(.2, *(interval[1] for interval in valid)) * 5) / 5 if valid else 1
    rows = []
    for action, label in ACTION_RANGES.items():
        bounds = intervals.get(action)
        if basis and _bounds(bounds):
            start, end = bounds
            bar = f'<span class="range-bar" data-low="{start}" data-high="{end}" hidden></span>'
            value = _interval(bounds)
        else:
            bar, value = "", "Unavailable"
        rows.append(f'<div class="range-row" data-action="{action}"><b>{label}</b>'
                    f'<span class="range-track" aria-hidden="true">{bar}</span><span>{value}</span></div>')
    ticks = ''.join(f'<span>{low + (high-low)*i/4:.3g}</span>' for i in range(5)) if valid else ""
    variants = []
    for envelope in ranges.get("pilot_envelopes") or []:
        compatibility = envelope.get("compatible")
        flag = {True: "Compatible", False: "Not compatible"}.get(compatibility, "Unavailable")
        variants.append(f"""<div class="fork-variant" data-compatible="{str(compatibility).lower()}">
          <h4>{_text(envelope.get('model') or 'Variant unavailable')} <span>{flag}</span></h4>
          {_readings([('Modeled before-pilot displacement', _interval(envelope.get('before'))),
                      ('Modeled pilot reduction', _interval(envelope.get('reduction')))])}</div>""")
    return f"""<header class="fork-summary">
        <p class="fork-record" data-record-context>{_text(record_label)}</p>
        <h2 class="fork-decision" data-fork-outcome>{_text(summary)}</h2>
        {explanation}
      </header>
      <section class="range-chart" aria-label="Modeled action ranges" data-axis-low="{low}" data-axis-high="{high}">
        <h3>Modeled clean displacement by action <span>mm</span></h3>
        <p>{_text(basis or 'Modeling basis unavailable.')} {'Intervals show the 5th to 95th percentiles.' if basis else ''}</p>
        {''.join(rows)}<div class="range-axis" aria-hidden="true"><span></span><div>{ticks}</div><span></span></div>
      </section>
      <div class="pilot-rail" aria-label="Recorded after-pilot reading">
        <h3>Recorded after-pilot reading</h3><div>{reading_text}<span>{_text(uncertainty_text)}</span></div>
        <p>Measured on the pilot. Displayed separately from the modeled action ranges.</p>
      </div>
      <details class="fork-pilot"><summary>Pilot envelopes by mechanical variant</summary>
        <p>Before-pilot displacement and pilot reduction are separate quantities.</p>
        {''.join(variants) or '<p>Unavailable</p>'}
      </details>"""


def _scene_snapshot(trace, *, correction=False):
    return f'<template data-fork-record>{_scene_details(trace, correction=correction)}</template>'


def _fork(history, controls, filmstrip):
    pending = history.get("pending_decision")
    entries = history["decisions"]
    latest = pending or (entries[-1]["trace"] if entries else {})
    selected = f"Latest decision · #{latest['decision_id']}" if entries and not pending else "Pending correction" if pending else "No recorded decision"
    return f"""<section class="fork" aria-labelledby="fork-title" data-fork>
      <header><h2 id="fork-title">The Fork</h2>
        <div class="fork-scrub" data-fork-controls hidden>
          <label for="fork-position">Recorded timeline</label>
          <input id="fork-position" type="range" min="0" max="0" value="0" step="1">
          <output for="fork-position" data-fork-position></output>
        </div></header>
      <div class="fork-layout ledger-wrap">
        <div class="fork-details" data-fork-details>{_scene_details(latest, correction=bool(pending), record_label=selected)}</div>
        <figure class="fork-figure">
          <figcaption>Illustrative bridge</figcaption>
          <div class="fork-viewport" data-fork-viewport>
            <canvas data-fork-bridge aria-hidden="true"></canvas>
            <p class="fork-unavailable" data-fork-unavailable hidden>Bridge view unavailable. Recorded ranges remain visible.</p>
          </div>
          <label class="bridge-picker" hidden>Inspect component <select data-bridge-component></select></label>
          <p class="bridge-note" data-bridge-note>Study bay · Recorded evidence shown in the chart and ledger.</p>
          {controls}
        </figure>
      </div>
      {filmstrip}
    </section>"""


def _delta(previous, current):
    def values(row):
        return (row.get("values", {}).get("after_mm"), row.get("uncertainty", {}).get("displacement_error"),
                row.get("source"), row.get("timestamp"))

    labels = ("After-pilot displacement", "Uncertainty per reading", "Source", "Capture timestamp (synthetic)")
    rows = []
    for index, (label, old, new) in enumerate(zip(labels, values(previous), values(current))):
        if index < 2:
            old, new = (_measurement(value, " mm", uncertainty=index == 1) for value in (old, new))
        else:
            old, new = _text(old), _text(new)
        rows.append(f'<tr><th scope="row">{label}</th><td>{old}</td><td>{new}</td></tr>')
    return f"""<table class="ledger-delta">
      <caption>What changed <small>(evidence delta)</small></caption>
      <thead><tr><th scope="col">Evidence</th><th scope="col">Before correction</th>
        <th scope="col">After correction</th></tr></thead>
      <tbody>{''.join(rows)}</tbody></table>"""


def _decision(trace, parent_trace=None):
    parent = trace.get("parent_decision_id")
    heading = "Original decision" if parent is None else "Successor decision"
    outcome = trace.get("outcome") or LEGACY_ACTIONS.get(trace.get("action"), "Outcome unavailable")
    decision_id = _text(trace["decision_id"])
    status = {"published": "Published", "final": "Final"}.get(trace.get("status"), "")
    link = (f'<a class="ledger-parent" href="#decision-{_text(parent)}">Based on decision {_text(parent)}</a>'
            if parent is not None else "")
    conflict = CONFLICTS.get(trace.get("conflict"))
    check = (f'<p class="ledger-conflict">Where the evidence disagrees <small>(conflict code)</small><br>{conflict}</p>'
             if conflict and trace.get("conflict") != "none" else "")
    outcome_line = ('<p class="ledger-outcome">Not enough to judge</p><small data-outcome>Cannot assess</small>'
                    if outcome == "Cannot assess" else f'<p class="ledger-outcome" data-outcome>{_text(outcome)}</p>')
    pilot = _pilot(trace)
    reading = _measurement(pilot.get("values", {}).get("after_mm"), " mm")
    return f"""<article class="ledger-plate" id="decision-{decision_id}" tabindex="-1">
      <header><h2>{heading}</h2><span>{status} · Decision {decision_id}</span></header>
      {outcome_line}
      {_decision_copy(trace, outcome, parent_trace)}
      {check}{link}
      {_readings([('After-pilot displacement', reading)])}
      {_evidence_details(trace)}
      {_scene_snapshot(trace)}
    </article>"""


def _correction(trace, parent, waiting):
    revision = _text(trace["revision"])
    if not waiting:
        trace = dict(trace, status="recorded")
    return f"""<article class="ledger-plate ledger-correction" id="correction-{revision}" tabindex="-1">
      <header><h2>Correction</h2><span>{"Pending reassessment" if waiting else "Recorded evidence"}</span></header>
      {f'<p class="ledger-reason">{_text(trace.get("reason"))}</p>' if waiting else ''}
      {_decision_copy(trace, 'Pending', parent) if waiting else ''}
      {_delta(_pilot(parent), _pilot(trace))}
      {_scene_snapshot(trace, correction=True)}
    </article>"""


def render_updates(history):
    active = history.get("pending_decision")
    traces = {entry["trace"]["decision_id"]: entry["trace"] for entry in history["decisions"]}
    corrections = {trace["revision"]: trace for trace in history.get("pending_records", [])}
    if active:
        corrections[active["revision"]] = active
    successors = {entry["revision"]: entry["trace"] for entry in history["decisions"]
                  if entry["trace"].get("parent_decision_id") is not None}
    updates = []
    for revision in sorted(corrections.keys() | successors.keys()):
        trace = corrections.get(revision) or dict(successors[revision], revision=revision)
        waiting = bool(active and active["decision_id"] == trace["decision_id"])
        updates.append(_correction(trace, traces.get(trace.get("parent_decision_id")), waiting))
        if revision in successors:
            successor = successors[revision]
            updates.append(_decision(successor, traces.get(successor.get("parent_decision_id"))))
    return "".join(updates)


def render_ledger(history):
    case = history["case"]
    decisions = history["decisions"]
    original = _decision(decisions[0]["trace"]) if decisions else "<p>No decision has been published yet.</p>"
    latest_pilot = _pilot(decisions[-1]["trace"]) if decisions else {}
    error = latest_pilot.get("uncertainty", {}).get("displacement_error")
    waiting = history["status"] == "pending_reassessment"
    last_error = history["job"]["last_error"]
    button = "Resume reassessment" if waiting else "Reassess"
    revision = history["job"]["revision"] if waiting else ""
    controls = ""
    if case["stage"] == "target" and (latest_pilot or waiting):
        controls = f"""<aside class="ledger-controls" aria-labelledby="reassess-title">
          <h2 id="reassess-title">Reassess the reading</h2>
          <p>Enter a corrected after-pilot displacement and its uncertainty.</p>
          <form data-reassessment data-case="{_text(case['name'])}" data-revision="{revision}">
            <fieldset data-correction-fields{' hidden disabled' if waiting else ''}>
              <label for="after-mm">Corrected reading <span>mm</span></label>
              <input id="after-mm" name="after_mm" type="text" inputmode="decimal" autocomplete="off">
              <label for="uncertainty">Uncertainty per reading <span>mm</span></label>
              <input id="uncertainty" name="uncertainty" type="text" inputmode="decimal" autocomplete="off"
                     value="{error if _number(error) else ''}">
            </fieldset>
            <button type="submit">{button}</button>
          </form>
          <p class="ledger-live" role="status" data-operation>{'Reassessment pending.' if waiting else ''}
            {' The last attempt did not complete.' if last_error else ''}</p>
        </aside>"""
    origin_link = (f'<a href="#decision-{_text(decisions[0]["trace"]["decision_id"])}">Original decision</a>'
                   if decisions else "")
    filmstrip = f'''<nav class="ledger-index ledger-wrap" aria-label="Select a record">{origin_link}
      <span data-ledger-links>{record_links(history)}</span></nav>'''
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Dolphin · Decision history</title>
  <link rel="stylesheet" href="/decision-ledger.css">
  <script type="module" src="/decision-ledger.js"></script>
  <script type="module" src="/decision-fork.js"></script>
</head>
<body class="decision-ledger">
  <header class="ledger-top"><div class="ledger-wrap">
    <a class="ledger-brand" href="/">Dolphin</a>
    <nav aria-label="Main navigation"><a href="/decision-history?case={quote(case['name'], safe='')}" aria-current="page">Decision history</a>
      <a href="/investigation">Structural investigation</a><a href="/transfer">Transfer investigation</a>
      <a href="/decision-history/open">Open case</a><!-- product-navigation --></nav>
  </div></header>
  <aside class="ledger-boundary" aria-label="Claim boundaries"><p class="ledger-wrap">
    <strong>Read this first</strong> {_text(BOUNDARY_TEXT)}</p></aside>
  <main>
    <header class="ledger-intro ledger-wrap"><h1>Decision history</h1><p>Case <code>{_text(case['name'])}</code></p></header>
    {_fork(history, controls, filmstrip)}
    <div class="ledger-desk ledger-wrap">
      <section class="ledger-timeline" aria-label="Recorded decisions and corrections">
        {original}
        <div data-ledger-updates>{render_updates(history)}</div>
      </section>
    </div>
  </main>
</body>
</html>"""


def record_links(history):
    active = history.get("pending_decision")
    correction_revisions = {trace["revision"] for trace in history.get("pending_records", [])}
    if active:
        correction_revisions.add(active["revision"])
    traces = {entry["trace"]["decision_id"]: entry["trace"] for entry in history["decisions"]}
    decisions = {entry["revision"]: entry["trace"] for entry in history["decisions"]
                 if entry["trace"].get("parent_decision_id") is not None}
    links = []
    for revision in sorted(correction_revisions | decisions.keys()):
        links.append(f'<a href="#correction-{_text(revision)}">Corrected reading</a>')
        if revision in decisions:
            trace = decisions[revision]
            decision_id = _text(trace["decision_id"])
            parent = traces.get(trace.get("parent_decision_id"))
            before, after = (_pilot(record).get("values", {}).get("after_mm") for record in (parent, trace))
            thread = (f"{before:.4f} → {after:.4f} mm" if _number(before) and _number(after)
                      else "Reading change not recorded")
            links.append(f'<a href="#decision-{decision_id}" data-successor>Decision {decision_id}'
                         f'<small>{_text(trace.get("outcome"))} · {_text(thread)}</small></a>')
    return "".join(links)
