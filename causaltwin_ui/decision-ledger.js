const form = document.querySelector("[data-reassessment]");

if (form) {
  const fields = form.querySelector("[data-correction-fields]");
  const button = form.querySelector("button[type=submit]");
  const status = document.querySelector("[data-operation]");
  const links = document.querySelector("[data-ledger-links]");
  const updates = document.querySelector("[data-ledger-updates]");

  async function submit(stage, values) {
    const response = await fetch(`/api/decision-history/${stage}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ case: form.dataset.case, ...values }),
    });
    const result = await response.json();
    if (result.error) throw new Error(result.error);
    const active = document.activeElement;
    const target = active?.closest("[data-ledger-updates] article")?.id;
    if (updates.innerHTML !== result.updates) updates.innerHTML = result.updates;
    if (links.innerHTML !== result.links) links.innerHTML = result.links;
    if (target && !document.contains(active)) document.getElementById(target)?.focus({ preventScroll: true });
    form.dataset.revision = result.pending_revision ?? "";
    fields.hidden = Boolean(result.pending_revision);
    document.dispatchEvent(new Event("ledger:records"));
    return { ...result, ok: response.ok };
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    const values = Object.fromEntries(new FormData(form));
    let revision = Number(form.dataset.revision);
    button.disabled = true;
    fields.disabled = true;
    try {
      if (!revision) {
        status.textContent = "Recording correction…";
        const queued = await submit("correct", values);
        revision = queued.pending_revision;
        if (!queued.ok || !revision) {
          status.textContent = queued.message;
          return;
        }
        status.textContent = "Reassessment pending.";
        await new Promise((resolve) => window.setTimeout(resolve, 450));
      }
      status.textContent = "Reassessment pending.";
      const result = await submit("run", { revision });
      const outcome = updates.querySelector(".ledger-plate:last-child [data-outcome]");
      status.textContent = result.message || (outcome ? `Reassessment complete. ${outcome.textContent}.` : "Reassessment complete.");
      if (outcome && result.ok && !result.pending_revision) {
        outcome.closest("article").focus({ preventScroll: true });
      }
    } catch (error) {
      status.textContent = error instanceof TypeError ? "The local server could not be reached. Reload to check the ledger." : error.message;
    } finally {
      button.disabled = false;
      fields.disabled = fields.hidden;
      button.textContent = fields.hidden ? "Resume reassessment" : "Reassess";
    }
  });
}
