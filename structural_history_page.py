"""Render stored synthetic decisions without invoking a planner or worker."""
from html import escape
from math import isfinite


DISCLOSURE = "Synthetic measurements · Illustrative geometry · Fixed causal model · Pilot evidence only."


def _mm(value, *, uncertainty=False):
    if type(value) not in (int, float) or not isfinite(value):
        return "Unavailable"
    return f"± {value:.3f} mm per reading" if uncertainty else f"{value:.6f} mm"


def _action(decision):
    outcome = decision.get("outcome")
    return outcome if outcome in ("Cannot assess", "Recommendation unchanged") else decision["label"]


def _planner_reasons(result):
    decision = result["decision"]
    if decision.get("outcome") in ("Cannot assess", "Recommendation unchanged") and decision.get("reason"):
        return [decision["reason"]]
    return result["transfer"]["reasons"] or result["decision"]["reasons"].get(result["decision"]["action"], [])


def _reason_list(reasons):
    return "<ul>" + "".join(f"<li>{escape(reason)}</li>" for reason in reasons) + "</ul>"


def _decision(entry, current_id):
    result = entry["result"]
    decision = result["decision"]
    transfer = result["transfer"]
    explanation = entry["explanation"]
    heading = "Original decision" if entry["predecessor"] is None else "Reassessment decision"
    current = " · Latest published decision" if entry["id"] == current_id else ""
    change = ""
    if explanation["action_changed"] is not None:
        change = ("<p>The planner changed its action.</p>" if explanation["action_changed"]
                  else "<p>The planner kept its previous action.</p>")

    reasons = _planner_reasons(result)
    if reasons:
        assessment = _reason_list(reasons)
    elif transfer["status"] == "supported_under_protocol":
        assessment = "<p>Transfer supported under the declared protocol.</p>"
    else:
        assessment = "<p>No additional transfer reason was recorded for this action.</p>"

    if transfer["interval"] is not None:
        low, high = transfer["interval"]
        assessment += f"<p>Qualified repair efficacy interval: {low:.1%} to {high:.1%}.</p>"

    return f"""
      <article class="panel">
        <p class="eyebrow">Revision {entry["revision"]}{current}</p>
        <h3>{heading}</h3>
        <p><strong>{escape(_action(decision))}</strong></p>
        {change}
        {assessment}
      </article>"""


def _correction(entry):
    return f"""
      <article class="panel">
        <p class="eyebrow">Evidence revision {entry["revision"]}</p>
        <h3>Corrected target observation</h3>
        <p>After-pilot displacement: <strong>{_mm(entry.get("previous_after_mm"))}
          → {_mm(entry.get("after_mm"))}</strong></p>
        <p>{escape(entry["reason"])}</p>
        <p class="muted">Acquisition <code>{escape(entry["acquisition"])}</code> ·
          Evidence version {entry["previous_evidence_id"]} → {entry["evidence_id"]}</p>
      </article>"""


def _pilot(entry):
    return entry["result"]["target"]["observation"] if entry else None


def _summary(history, message):
    decisions = history["decisions"]
    first = _pilot(decisions[0]) if decisions else None
    latest = decisions[-1]["result"] if decisions else None
    correction = history["corrections"][-1] if history["corrections"] else None
    original_value = _mm((first or {}).get("after_mm"))
    corrected_value = _mm(correction.get("after_mm")) if correction else "No correction recorded"
    uncertainty = _mm((first or {}).get("displacement_error"), uncertainty=True)
    defer_reasons = _planner_reasons(latest) if latest and latest["decision"]["action"] == "defer" else []
    deferral = f"<h3>Latest planner reasons for Defer</h3>{_reason_list(defer_reasons)}" if defer_reasons else ""
    return f"""
    <aside class="panel history-summary" aria-labelledby="history-status">
      <h2 id="history-status">What changed?</h2>
      <p class="history-disclosure">{DISCLOSURE}</p>
      <dl class="inspector-readings">
        <div><dt>Original after-pilot displacement</dt><dd>{original_value}</dd></div>
        <div><dt>Corrected after-pilot displacement</dt><dd>{corrected_value}</dd></div>
        <div><dt>Measurement uncertainty</dt><dd>{uncertainty}</dd></div>
      </dl>
      <p role="status">{message}</p>
      {deferral}
    </aside>"""


def _decision_snapshot(entry):
    result = entry["result"]
    pilot = _pilot(entry)
    action = escape(_action(result["decision"]))
    evidence = "<p>Target pilot evidence is unavailable at this stage.</p>"
    if pilot:
        evidence = f"""
        <p>Before pilot: <strong>{_mm(pilot.get("before_mm"))}</strong></p>
        <p>After pilot: <strong>{_mm(pilot.get("after_mm"))}</strong></p>
        <p>Measurement uncertainty: {_mm(pilot.get("displacement_error"), uncertainty=True)}</p>
        <p>Acquisition <code>{escape(pilot["acquisition"])}</code></p>"""
    reasons = _planner_reasons(result)
    assessment = _reason_list(reasons) if reasons else ""
    if result["transfer"]["status"] == "supported_under_protocol":
        assessment += "<p>Transfer supported under the declared protocol.</p>"
    return f"""<h3>Recorded target evidence</h3>{evidence}
        <h3>Recorded planner decision</h3><p><strong>{action}</strong></p>{assessment}"""


def _correction_snapshot(entry, previous):
    pilot = _pilot(previous)
    uncertainty = f'<p>Measurement uncertainty: {_mm(pilot.get("displacement_error"), uncertainty=True)}</p>' if pilot else ""
    prior = ""
    if previous:
        label = escape(_action(previous["result"]["decision"]))
        prior = f"<p>Previously published decision: <strong>{label}</strong></p>"
    return f"""
        <h3>Corrected target observation</h3>
        <p>After-pilot displacement: <strong>{_mm(entry.get("previous_after_mm"))}
          → {_mm(entry.get("after_mm"))}</strong></p>
        {uncertainty}
        <p>Correction reason: {escape(entry["reason"])}</p>
        <p>Acquisition <code>{escape(entry["acquisition"])}</code></p>
        <h3>Planner decision at this stage</h3>
        <p>Reassessment required after this correction.</p>{prior}"""


def _viewer(stages):
    choices = "".join(
        f'<button type="button" data-history-stage="{key}" aria-pressed="false">{label}</button>'
        for key, label, _, _ in stages
    )
    snapshots = "".join(
        f'<template id="{key}" data-asset="{escape(asset)}">{body}</template>'
        for key, _, asset, body in stages
    )
    return f"""
    <div class="history-viewer" hidden>
      <div class="history-stages" role="group" aria-label="Select a recorded stage" hidden>{choices}</div>
      <section class="studio history-studio" id="studio" data-bridge aria-labelledby="history-scene-title">
        <figure class="bridge-figure">
          <div class="drawing">
            <canvas tabindex="0" aria-label="Illustrative steel truss bridge" aria-describedby="history-camera-help"></canvas>
            <p class="drawing-fallback" hidden>Scene unavailable. Recorded evidence remains in the inspector and timeline.</p>
            <button type="button" class="bay-marker" data-bay-marker aria-controls="component-inspector"
                    aria-pressed="false" hidden>Study bay</button>
          </div>
          <div class="studio-toolbar"><h2 id="history-scene-title">Study bay</h2></div>
          <div class="scene-tools">
            <div class="camera-tools" data-camera-tools hidden>
              <button type="button" data-mode="orbit" aria-pressed="true">Orbit</button>
              <button type="button" data-mode="pan" aria-pressed="false">Pan</button>
              <button type="button" data-zoom="in" aria-label="Zoom in">+</button>
              <button type="button" data-zoom="out" aria-label="Zoom out">−</button>
              <button type="button" data-reset>Reset camera</button>
            </div>
            <div class="view-tools">
              <details class="component-menu">
                <summary>Components</summary>
                <label for="history-component">Inspect an object</label>
                <select id="history-component" data-picker aria-controls="component-inspector">
                  <option value="">Select a component</option>
                </select>
              </details>
            </div>
          </div>
          <figcaption><span>Representative geometry</span>
            <span id="history-camera-help">Drag to orbit · Shift-drag to pan · Scroll to zoom</span>
          </figcaption>
        </figure>
        <aside class="inspector" id="component-inspector" aria-labelledby="component-title" hidden>
          <header class="inspector-header">
            <div><p class="eyebrow" data-component-id></p><h2 id="component-title"></h2></div>
            <button class="inspector-close" data-close type="button" aria-label="Close inspector">×</button>
          </header>
          <p class="inspector-stage" data-selected-stage aria-live="polite"></p>
          <details class="inspector-details" open>
            <summary>Component details</summary>
            <div class="inspector-content" data-inspector-content></div>
          </details>
          <a class="inspector-record" href="#history-timeline">Open full record <span aria-hidden="true">↓</span></a>
        </aside>
      </section>
      {snapshots}
    </div>"""


def render_history(history):
    case = history["case"]
    pending = history["status"] == "pending_reassessment"
    if not pending:
        message = "Decision history is current."
    elif history["job"]["last_error"]:
        message = "Reassessment pending. The last attempt failed. Retry from the CLI."
    else:
        message = "Reassessment pending. Run the pending job from the CLI."
    if pending and history["decisions"]:
        message += " The latest published decision remains visible below."

    corrections = {item["revision"]: item for item in history["corrections"]}
    decisions = {item["revision"]: item for item in history["decisions"]}
    events, stages = [], []
    previous = None
    for revision in sorted(corrections.keys() | decisions.keys()):
        if revision in corrections:
            correction = corrections[revision]
            events.append(_correction(correction))
            pilot = _pilot(previous)
            stages.append((f"correction-{revision}", f"Correction · R{revision}",
                           pilot["asset"] if pilot else "", _correction_snapshot(correction, previous)))
        if revision in decisions:
            entry = decisions[revision]
            events.append(_decision(entry, case["current_decision"]))
            label = "Original decision" if entry["predecessor"] is None else "Successor decision"
            asset = entry["result"]["assumptions"]["pilot"]["asset"]
            stages.append((f"decision-{revision}", f"{label} · R{revision}", asset, _decision_snapshot(entry)))
            previous = entry
    viewer = _viewer(stages) if stages else ""
    timeline = "".join(events) if events else "<p>No decision has been published yet.</p>"
    return _page(f"""
    <header class="workspace-header">
      <p class="eyebrow">Synthetic transfer case</p>
      <h1>Decision history</h1>
      <p>Case <code>{escape(case["name"])}</code></p>
    </header>
    <div class="history-workspace">
      {_summary(history, message)}
      {viewer}
    </div>
    <section class="history-ledger" aria-labelledby="history-timeline">
      <h2 id="history-timeline">Evidence and decisions</h2>
      {timeline}
    </section>""", viewer=bool(stages))


def render_history_entry():
    return _page("""
    <header class="workspace-header">
      <h1>Decision history</h1>
      <p>Open a synthetic case saved by the structural transfer CLI.</p>
    </header>
    <form class="panel history-entry" method="get" action="/decision-history">
      <label for="case">Case name</label>
      <input id="case" name="case" type="text" placeholder="bay-a" required>
      <button type="submit">Open history</button>
    </form>""")


def _page(content, *, viewer=False):
    scene_script = '<script src="/history-viewer.js" type="module"></script>' if viewer else ""
    return f"""<!doctype html>
<html lang="en" class="structural-matte">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Decision history · SwarmMind</title>
  <link rel="stylesheet" href="/demo.css">
  {scene_script}
</head>
<body>
  <header class="site-header"><div class="masthead">
    <a class="wordmark" href="/">SwarmMind</a>
    <nav aria-label="Main navigation"><a href="/transfer">Transfer investigation</a></nav>
  </div></header>
  <main class="wrap" id="main">{content}
  </main>
</body>
</html>
"""
