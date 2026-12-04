"""Present persisted decisions and corrections from the local history store."""
from html import escape
import json
from math import isfinite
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
ACTION_RANGES = {"structural_intervention": "What the model expects if repaired",
                 "sensor_correction": "What the model expects if sensor corrected",
                 "defer": "What the model expects if deferred"}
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


def _interval(bounds):
    if not bounds:
        return "Unavailable"
    return f"{bounds[0]:.6g}–{bounds[1]:.6g} mm"


def _scene_details(trace, *, correction=False):
    ranges = {} if correction else trace.get("model_ranges", {})
    intervals = ranges.get("action_intervals_mm", {})
    pilot = _pilot(trace)
    measurement = pilot.get("values", {}).get("after_mm")
    uncertainty = pilot.get("uncertainty", {}).get("displacement_error")
    if _number(uncertainty):
        uncertainty_text = f" · {_measurement(uncertainty, ' mm', uncertainty=True)} per reading"
    else:
        uncertainty_text = ""
    outcome = trace.get("outcome") if ranges else None
    if correction:
        summary = "Reassessment pending" if trace.get("status") == "pending" else "Correction recorded"
    else:
        summary = outcome or "Unavailable"
    reason = f'<p data-fork-reason>{_text(trace.get("reason"))}</p>' if outcome == "Cannot assess" else ""
    basis = RANGE_BASES.get(ranges.get("basis"))
    explanation = f'<p>{basis} Ranges show the 5th to 95th percentiles of modeled displacement.</p>' if basis else ""
    variants = []
    for envelope in ranges.get("pilot_envelopes", []):
        flag = "Compatible" if envelope["compatible"] else "Not compatible"
        variants.append(f"""<div class="fork-variant" data-compatible="{str(envelope['compatible']).lower()}">
          <h4>{_text(envelope['model'])} <span>{flag}</span></h4>
          {_readings([('Modeled before-pilot displacement', _interval(envelope['before'])),
                      ('Modeled pilot reduction', _interval(envelope['reduction']))])}</div>""")
    return f"""<div class="fork-actions">
        <p class="fork-decision" data-fork-outcome>{_text(summary)}</p>{reason}
        {_readings([('After-pilot reading', _measurement(measurement, ' mm') + uncertainty_text)])}
        {_readings([(label, _interval(intervals.get(action))) for action, label in ACTION_RANGES.items()])}
        {explanation}
      </div>
      <div class="fork-pilot"><h3>Does the pilot result fit the model? <small>(pilot-compatible envelope, by mechanical variant)</small></h3>
        {''.join(variants) or '<p>Unavailable</p>'}
      </div>"""


def _scene_snapshot(trace, *, correction=False):
    ranges = {} if correction else trace.get("model_ranges", {})
    pilot = _pilot(trace)
    measurement = pilot.get("values", {}).get("after_mm")
    uncertainty = pilot.get("uncertainty", {}).get("displacement_error")
    data = dict(intervals=ranges.get("action_intervals_mm", {}), reading=measurement if _number(measurement) else None,
                uncertainty=uncertainty if _number(uncertainty) else None, envelopes=ranges.get("pilot_envelopes", []),
                outcome=trace.get("outcome") if ranges else None, action=trace.get("action"), reason=trace.get("reason"))
    payload = escape(json.dumps(data, allow_nan=False), quote=True)
    return f'<template data-fork-record="{payload}">{_scene_details(trace, correction=correction)}</template>'


def _fork(history, controls, filmstrip):
    pending = history.get("pending_decision")
    entries = history["decisions"]
    latest = pending or (entries[-1]["trace"] if entries else {})
    return f"""<section class="fork" aria-labelledby="fork-title" data-fork>
      <header><h2 id="fork-title">The Fork</h2>
        <div class="fork-scrub" data-fork-controls hidden>
          <label for="fork-position">Recorded timeline</label>
          <input id="fork-position" type="range" min="0" max="0" value="0" step="1">
          <output for="fork-position" data-fork-position></output>
        </div></header>
      <div class="fork-layout{' has-controls' if controls else ''}">
        <figure class="fork-figure">
          <div class="fork-viewport" data-fork-viewport>
            <canvas data-fork-bridge aria-hidden="true"></canvas>
            <canvas data-fork-overlay aria-hidden="true"></canvas>
            <p class="fork-scale">Displacement exaggerated ×6,000, modeled, illustrative geometry</p>
            <div class="fork-poster" aria-hidden="true"><p data-poster-outcome></p><p data-poster-reason></p></div>
            <p class="fork-unavailable" data-fork-unavailable hidden>Scene unavailable. Recorded ranges remain below.</p>
          </div>
          <figcaption>Amber marks the measured reading. Glass bands show what the model expects after each action.</figcaption>
        </figure>
        {controls}
      </div>
      {filmstrip}
      <div class="fork-details" data-fork-details>{_scene_details(latest, correction=bool(pending))}</div>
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
      <header><h2>Correction</h2><span>Revision {revision}</span></header>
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
  <title>Decision ledger · SwarmMind</title>
  <link rel="stylesheet" href="/decision-ledger.css">
  <script type="module" src="/decision-ledger.js"></script>
  <script type="module" src="/decision-fork.js"></script>
</head>
<body class="decision-ledger">
  <header class="ledger-top"><div class="ledger-wrap">
    <a class="ledger-brand" href="/">SwarmMind</a>
    <nav aria-label="Main navigation"><a href="/decision-history?case={quote(case['name'], safe='')}" aria-current="page">Decision history</a>
      <a href="/investigation">Structural investigation</a><a href="/transfer">Transfer investigation</a>
      <a href="/decision-history/open">Open case</a></nav>
  </div></header>
  <aside class="ledger-boundary" aria-label="Claim boundaries"><p class="ledger-wrap">
    <strong>Read this first</strong> {_text(BOUNDARY_TEXT)}</p></aside>
  <main>
    <header class="ledger-intro ledger-wrap"><h1>An unusual displacement reading in the study bay</h1><p>Case <code>{_text(case['name'])}</code></p></header>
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
        links.append(f'<a href="#correction-{_text(revision)}">Correction {_text(revision)}</a>')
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
