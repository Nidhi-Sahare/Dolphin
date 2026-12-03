"""Render stored synthetic decisions without invoking a planner or worker."""
from html import escape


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

    reasons = transfer["reasons"] or decision["reasons"].get(decision["action"], [])
    if reasons:
        assessment = "<ul>" + "".join(f"<li>{escape(reason)}</li>" for reason in reasons) + "</ul>"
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
        <p><strong>{escape(decision["label"])}</strong></p>
        {change}
        {assessment}
      </article>"""


def _correction(entry):
    return f"""
      <article class="panel">
        <p class="eyebrow">Evidence revision {entry["revision"]}</p>
        <h3>Corrected target observation</h3>
        <p>After-pilot displacement: <strong>{entry["previous_after_mm"]:.6f} mm
          → {entry["after_mm"]:.6f} mm</strong></p>
        <p>{escape(entry["reason"])}</p>
        <p class="muted">Acquisition <code>{escape(entry["acquisition"])}</code> ·
          Evidence version {entry["previous_evidence_id"]} → {entry["evidence_id"]}</p>
      </article>"""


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
    events = []
    for revision in sorted(corrections.keys() | decisions.keys()):
        if revision in corrections:
            events.append(_correction(corrections[revision]))
        if revision in decisions:
            events.append(_decision(decisions[revision], case["current_decision"]))
    timeline = "".join(events) if events else "<p>No decision has been published yet.</p>"
    return _page(f"""
    <header class="workspace-header">
      <p class="eyebrow">Synthetic transfer case</p>
      <h1>Decision history</h1>
      <p>Case <code>{escape(case["name"])}</code></p>
    </header>
    <section class="panel" aria-labelledby="history-status">
      <h2 id="history-status">Case status</h2>
      <p role="status">{message}</p>
    </section>
    <section aria-labelledby="history-timeline">
      <h2 id="history-timeline">Evidence and decisions</h2>
      {timeline}
    </section>""")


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


def _page(content):
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Decision history · SwarmMind</title>
  <link rel="stylesheet" href="/demo.css">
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
