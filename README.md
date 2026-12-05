# Dolphin

Causal decision support for bridges. [Launch the bridge investigation](DEMO_README.md#open-the-bridge-investigation) at `http://127.0.0.1:8765/investigate`.

## Research backend

Synthetic bridge diagnosis research prototype; not a structural safety tool. Python 3.11+ recommended (tested with Python 3.13 and NumPy 2.3.5).

## Setup
Open the Dolphin site checkout, or extract the source archive and open the folder containing `causaltwin_server.py`. For the shared Windows workspace, follow the [PowerShell launch instructions](DEMO_README.md#open-the-bridge-investigation).

To create a standalone development environment, run:

```sh
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
python -B -m unittest -v
```

## Demos and benchmark reproduction
Run from the project directory. Use distinct output names to preserve supplied results.

```sh
python engine.py --demo
python coalition.py --demo
python integrated.py --demo
python engine.py --trials 20 --seed 1000 > reproduced_original.json
python coalition.py --trials 10 --seed 9000 > reproduced_coalition.json
python strict.py --trials 20 --seed 19000 > reproduced_strict.json
python integrated.py --trials 10 --seed 50000 --output reproduced_integrated.json
python physical_validation.py --trials 20 --seed 81000 --output reproduced_physical.jsonl
python physical_validation.py --network --trials 20 --seed 81000 --output reproduced_network.jsonl
```

Runtime measurements may vary. The historical timeout implementation is retained for reference, not a recommended benchmark. Configuration is embedded in the scripts (including REGIMES in physical_validation.py); no external configuration is required.

## Structure
- engine.py: original parity diagnostic model; results.json: original benchmark.
- coalition.py, fastsearch.py: peer proposals and exact parity-specific optimization; coalition_results.json.
- strict.py: controlled higher-order parity tests; strict_results.json.
- bridge.py: lumped-mass structural model.
- integrated.py: binary physical integration; integrated_results.json and integrated_demo.json.
- physical_validation.py: continuous Gaussian inference, synthetic priors, decision loss, physical and network benchmarks; physical_results.jsonl and physical_network.jsonl.
- test_*.py: current automated suite.
- historical/: original code, documentation, audit and results.
- INTEGRATION.md, VALIDATION.md: detailed assumptions and limitations.
- packaging_test.txt, benchmark_summary.json: packaging verification and derived result summary.

## Status and limitations
Executable synthetic research backend. Controlled parity complementarity is separate from physical validation. Physical DCIC has not demonstrated superiority over simpler coordinated policies. Physical inference uses a simplified structural model and Gaussian likelihoods; planning uses five bins. No field validation, independent held-out evaluation, security-enforced runtime isolation, complete distributed consensus, unknown-cause discovery, or comprehensive adversarial/ablation suite. Network unavailable-peer tests are not correlated packet-burst simulations. No frontend or LLM integration. See VALIDATION.md and INTEGRATION.md for further details. The exhaustive oracle is static, not an optimal adaptive policy. Historical results are preserved as supplied; they were not all rerun during packaging.
