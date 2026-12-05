# Dolphin research archive

These reports document the synthetic bridge models and earlier experiments behind Dolphin. Run the reproduction commands from the repository root.

- [Model assumptions](MODEL_ASSUMPTIONS.md), [integration](INTEGRATION.md), and [validation](VALIDATION.md)
- [Bridge intervention evaluation](EVALUATION_REPORT.md) and [staged transfer replay](LIVE_TRANSFER_REPLAY_REPORT.md)
- [Decision reliability results and archived exports](DECISION_RELIABILITY_REPORT.md)
- [Query-conditioned disclosure benchmark and archived exports](QUERY_DISCLOSURE_BENCHMARK_REPORT.md)
- [Earlier research reassessment](CORE_RESEARCH_REASSESSMENT.md) and [original prototype archive](../../historical/README.md)

## Earlier prototype demos and benchmarks

Use distinct output names to preserve the supplied results. The settings and seed ranges below reproduce the original demonstration runs. Timings can vary.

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

For the current site and its live evidence cases, see the [launch guide](../../DEMO_README.md#open-the-bridge-investigation).
