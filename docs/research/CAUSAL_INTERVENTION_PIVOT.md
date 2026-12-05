# SwarmMind causal intervention feasibility

**NO-GO for a full CausalTwin pivot before SpectoV's 6 December 2026 deadline.** The smallest defensible AI-01 submission is a narrow, simulation-only decision audit for one bridge bay. Proceed with that bounded submission only if an end-to-end slice and its negative controls reproduce by 4 December. Otherwise submit the diagnosis work only if the organizer permits that narrower challenge fit, or forgo AI-01. This checkpoint contains an assessment, a read-only numerical probe, and a proposed benchmark. The planning engine and demo are future work.

SwarmMind's physical archive reports scope flooding and full exchange matching across 200 paired trials. The subsequent 39-cell disclosure benchmark found no cell with 5% lower loss against its frozen comparator. The direct-sensor control saved bytes at equal loss, while the primary complementarity case and bridge transfer failed their gates. Neither discovery policy is a dependency for this pivot. [Research reassessment](CORE_RESEARCH_REASSESSMENT.md) · [Held-out disclosure report](QUERY_DISCLOSURE_BENCHMARK_REPORT.md)

## What the implementation actually represents

| Layer | Explicit in source | Boundary |
|---|---|---|
| Mechanical plant | Fixed-end linear chain with four lumped masses by default and five spring positions. Spring stiffness is nominal stiffness times remaining damage fraction times a clipped linear temperature multiplier. `K=Dᵀdiag(k)D`, `M=mI`, `C=0.02M+0.0005K`. | Small harmonic response under assumed supports. A stiffness edit also changes the stiffness-proportional damping term. No geometry-based repair model, fatigue life, nonlinear failure, moving load spectrum, deterioration, or transition dynamics. |
| Response | One point load at the queried location and one excitation of 3 Hz. Complex steady-state solver generates displacement, speed/acceleration proxies and a strain proxy (difference divided by 5). The reported lowest natural frequency is from the undamped eigenproblem. | Frequency is independent of load, gain and damping before observation. The current strain readout selects an indexed difference, rather than providing a full member-envelope check. Resonance makes some response amplitudes non-monotone under parameter changes. |
| Measurements | In `Bridge.observe`, affine sensor gain/drift and relative Gaussian noise follow the response. A seeded Bernoulli draw can make a measurement missing. | That raw observation function is distinct from the historical diagnosis likelihood. Altering gain in `Condition` by itself does not change a cached `physical_validation.model` likelihood or posterior. |
| Hypotheses and likelihoods | The diagnosis enumerates no damage, one or two springs at exactly 25% loss, calibration/drift flags, and 20/40 °C. The 4-mass model has 128 states. The 6-mass “ood” regime uses 232 states and changes the prior. Independent Gaussian readouts conditional on hypothesis cover normalized frequency/strain/reference displacement and three nuisance probes. The first two means receive shared +15% gain and +0.08 offset flags. | Factorized nuisance priors, hand-assigned noise and common observation model. Physical archive draws truth from the same finite model used for inference, including its “ood” regime. The later B02 benchmark separately shifts observed means and noise while retaining nominal inference. Neither supplies interventional ground truth. |
| Diagnosis and experiment selection | Exact finite posterior in the physical runner and log-weight update in the owner-dispatched runner. Subsets maximize five-bin expected reduction in binary damage loss. Posterior updates in the physical archive use continuous Gaussian observations. Output uses damage probability and an abstention band around [0.2, 0.8], with endpoint differences between runners. Localization is the most likely joint state's damage set. | Code comment calls the bins quantiles, but the implementation uses equal-width internal edges. The benchmark samples all six potential readouts at the start and reveals selected ones. Sensing is an information action. No repair effect, action cost, safety constraint, OOD class or separately calibrated uncertainty follows from the posterior. |
| Evidence | The physical archive records action IDs and received IDs. Owner-dispatched results include simulated owner, requester, token, value and execution sequence. The isolated project lifecycle separately implements authenticated and durable evidence. | The bridge runner neither integrates that protocol nor emits model versions, evidence hashes, measurement units and raw values for every archived episode. Attribution and posterior audit need a versioned evidence record. A signature would identify a key holder, while physical measurement validity requires additional evidence. |

[Mechanical source](../../bridge.py#L11) · [Physical model and runner](../../physical_validation.py#L12) · [Owner-dispatched results](../../local_diagnosis.py#L56) · [Protocol audit](PROTOCOL_END_TO_END_AUDIT.md)

The relevant graph can be read directly from the equations. The damage label is derived from the hypothesis. The prospective hazard node belongs to the benchmark design.

```mermaid
flowchart LR
    D["Local damage"] --> K["Spring stiffness"]
    T["Temperature"] --> K
    K --> C["Damping matrix"]
    K --> X["Clean harmonic response"]
    C --> X
    M["Mass"] --> C
    M --> X
    F["Force location, amplitude and frequency"] --> X
    K --> W["Clean natural frequency"]
    M --> W
    X --> Y["Sensor observations"]
    W --> Y
    S["Gain, drift and measurement noise"] --> Y
    X -.-> H["Proposed response-exceedance proxy"]
```

### What a defensible four-stage slice requires

1. **Diagnose.** Reuse the finite Gaussian likelihood engine, recording measurement ID, owner/source, raw value, units or normalization, model version, acceptance status, and posterior step. Report top mutually exclusive joint or grouped explanations and their residual mass, damage and location marginals, and evidence sensitivity (remove one accepted measurement and recompute). Calibrate coverage and reliability on a dedicated validation split. An explicit predictive-fit gate can route unsupported cases to review. This provides a warning under detected mismatch. Some out-of-model causes are observationally indistinguishable, and every in-model posterior is conditional on the finite support.
2. **Predict.** Infer a posterior over plausible baseline states from accepted evidence. Clone each state, replace only the chosen mechanism, retain the same background conditions and scenario draw for baseline and intervention, and re-solve descendants. Report baseline and intervention distributions, paired change and uncertainty intervals for clean physical response and sensor readout in distinct fields. Show model version, action assumptions and the evidence IDs associated with the inferred state. This gives model-conditional effects, with separate sensitivity to parameter uncertainty and alternative equations. It supplies no causal discovery from observations.
3. **Plan.** Enumerate a small, auditable catalog of individually feasible actions and at most two-action combinations. Compare a maximum response-threshold proxy, direct cost, service impact and action contraindications over competing posterior states. Choose least-cost qualifying mitigation, with explicit no-op and abstain/review. The two are different decisions when evidence is inadequate. A modeled sensor correction can be recommended as a diagnostic maintenance step outside the structural objective. It earns zero structural benefit.
4. **Stress.** Evaluate outcomes under independently specified evaluator equations, unseen parameter combinations, and observationally ambiguous mechanisms. Reject actions that are harmful or miss benefit under a plausible model family. Score overshoot, model rejections, and missed beneficial actions as well as successful decisions. Sampling and an uncertainty-set filter can support an empirical trade-off within the scenario distribution. They impose no engineering safety guarantee.

### Candidate action semantics and read-only check

| Candidate change | Meaning in this model | Conditions and risks |
|---|---|---|
| Restore some stiffness at spring j | Change one local damage parameter, keep the temperature factor, re-solve `K`, proportional `C`, and response. | An idealized restorative effect under an assumed efficacy distribution. No installation method, impact on supports, residual strength estimate or construction feasibility. Mistargeting a healthy spring yields no gain. |
| Lower declared harmonic force amplitude | Change `Condition.load` while holding frequency and placement fixed. | A stylized operating restriction with a service penalty. Linearity makes amplitude respond proportionally. This does not establish effects of traffic management in a bridge. |
| Reset gain or offset | Change the measurement map, preserving the physical state and response. | Directly interpretable as instrument maintenance in the toy model. Separate typed sensor objective. A likelihood refresh is needed for future observations. |
| Set temperature | Recompute the stiffness multiplier and proportional damping for a new ambient scenario. | An exogenous environment scenario. Exclude as an available action absent a mechanism and feasibility model. |
| Set damping | `Bridge` has no independent damping field. A model extension could define a local damper or separate coefficients and re-solve the harmonic response. | A global Rayleigh-coefficient edit is a sensitivity analysis. It cannot stand in for an installed device. Keep out of the minimum action catalog. |

The probe called the existing `Bridge.observe` with zero noise at index 0, `Bridge()`, spring 0 damage 0.25, other springs undamaged, temperature 40 °C, load 1,000 and gain 1.15. For clean response, it repeated each call on the same condition with gain 1 and drift 0. These are deliberately selected arithmetic checks. Uncertainty was held fixed. The strain proxy is omitted below because the same-location readout in this configuration scales with displacement.

| Scenario | Clean frequency Hz | Clean displacement mm | Frequency readout Hz | Clean displacement change |
|---|---:|---:|---:|---:|
| Baseline | 4.077869 | 0.885334 | 4.689550 | 0 |
| Reset gain to 1 | 4.077869 | 0.885334 | 4.077869 | 0 |
| Set spring 0 damage to zero | 4.310058 | 0.621301 | 4.956567 | −0.264032 mm |
| Reduce force by 20% | 4.077869 | 0.708267 | 4.689550 | −0.177067 mm |
| Increase force by 20% (negative control) | 4.077869 | 1.062400 | 4.689550 | +0.177067 mm |
| Set temperature to 20 °C (environment scenario) | 4.161958 | 0.821968 | 4.786252 | −0.063365 mm |

Evidence in an actual simulated episode would constrain spring condition, temperature and sensor gain through the structural and nuisance measurements. The values above assume those variables directly. Agreement with this solve verifies the wiring of a counterfactual implementation. Independent generator regimes are needed to test generalization even within simulation. See the [proposed benchmark](CAUSAL_INTERVENTION_BENCHMARK.md) and [prior art](CAUSAL_INTERVENTION_PRIOR_ART.md).

## SpectoV feasibility and smallest submission

As of **2 December 2026 in the user's time zone**, the public rules, timeline and form agree on **6 December 2026**, four calendar days later. A cutoff time and time zone were not shown on those pages. Treat 5 December as the internal packaging cutoff and verify any organizer-channel instructions separately. AI-01 asks for heterogeneous time series and events, ongoing construction/update of a causal representation, relationship discovery, intervention simulation, downstream effects and minimal mitigation with confidence. Updating state beliefs in a fixed, declared physics graph earns only a subset of that brief. The public form asks for registration and project IDs, a viewable deck link, source link, and demo video of at most five minutes. Submission eligibility and registration status were unverified. The event is individual. Disclose pre-existing SwarmMind code, event-period changes and significant AI/third-party tools. [Rules and judging](https://snh.hiringspectov.com/rules/) · [Timeline](https://snh.hiringspectov.com/#timeline) · [AI-01](https://snh.hiringspectov.com/tracks/ai/) · [Submission form](https://snh.hiringspectov.com/submission/) · [PPT format](https://snh.hiringspectov.com/submission/format/)

| Official criterion | Weight | Evidence to earn credit in the narrow slice |
|---|---:|---|
| Technical Implementation | 25 | Replayable observation-to-decision trace, typed interventions, recorded unit and negative controls, and held-out prediction accuracy. |
| Innovation & Originality | 20 | A domain-specific evidence-to-decision audit, including a visible model-disagreement or no-effect rejection. Cite known Bayesian and robust optimization, and show the measured incremental value of the audit. |
| Problem Solving & Impact | 20 | Show the decision between inspection, doing nothing and a modeled mitigation. Price wrong and unnecessary intervention. |
| User Experience | 15 | Let the user reveal evidence, change an action and inspect predictions and the rejected alternatives from one interactive screen or CLI. |
| Scalability & Feasibility | 10 | Disclose hypothesis and action search growth, cap the demo to one fixture, give measured run times once built. |
| Presentation & Demonstration | 10 | A short replay with one positive and one refusal case, a matched baseline, and a clear statement of simulator scope. |

A narrow slice is a time-boxed estimate of **2–3 focused build days plus packaging** for one participant familiar with this repository, conditional on stable units, fixtures and evaluation. On 2–3 December, design the small catalog and run exact arithmetic checks plus an independent variant. By 4 December, require a cold-start replay, one held-out run, and the sensor/physical separation and harmful-action refusals. On 5 December, package and record. If that gate fails, use diagnosis and evidence replay as the fallback, clearly labeled partial fit. Robust claims across several structural regimes, continuous graph discovery, model validation, and a polished interface are beyond this window. A rubric-aligned evidence plan cannot predict a score.

The strongest main comparator is **exact Bayesian expected utility over the same action catalog, posterior and costs**, with identical feasibility gates. Exact robust enumeration is the reference for any proposed robust approximation. A truth-aided oracle is an evaluation ceiling. The defensible differentiator to test is a replayable audit trail that separates state changes from sensor changes and records why plausible alternative models reverse an action. Whether that improves decisions is still open. The most convincing demo is a sensor reading that improves after calibration while the displayed physical hazard stays flat, followed by a model disagreement that causes an explainable refusal. The largest risks are false physical credibility, evaluating the model against itself, and treating confident diagnosis as adequate support for action. [Demo storyboard](CAUSAL_INTERVENTION_DEMO.md) · [Risk register](CAUSAL_INTERVENTION_RISKS.md)
