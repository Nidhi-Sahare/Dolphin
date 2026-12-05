# Dolphin

Dolphin is an interactive bridge investigation that shows how synthetic evidence changes a decision and keeps the reasoning behind earlier recommendations available for review.

Start on **Overview**, then open **Investigation** and select **Apply next evidence batch**. Each batch runs through the Python planner, updates the causal graph and recommendation, and shows the recorded intervention and sham measurements.

- **Repair reconsidered.** The run starts at **Cannot assess**. A matched trial supports **Repair · dose 0.50**. Later evidence withdraws that support and changes the recommendation to **Defer**.
- **Decision Receipt.** After Defer, select the earlier Repair batch and open its receipt. The original evidence, bounds, and recommendation are still available. The later recheck shows why that same choice lost support.
- **Sensor correction.** Switch cases and advance its own evidence run. The discrepancy between the primary sensor and the independent reference falls after a matched correction trial, supporting **Correct sensor · dose 1.00**.
- **Planner lab.** Change the target or starting readings to see how the same bundled trial qualifies or falls short under different conditions.

These investigations use simulated bridge data. Their recommendations are for research demonstrations.

## Run locally

Follow the [PowerShell launch commands](DEMO_README.md#open-the-bridge-investigation), then open `http://127.0.0.1:8765/`. The guide also covers the [browser smoke test](DEMO_README.md#reproduction) and the saved replay mode.

## Run with Docker

Build and start the image from the repository root.

```sh
docker build --platform linux/amd64 -t dolphin:local .
docker run --rm -p 127.0.0.1:8080:8080 dolphin:local
```

Open `http://127.0.0.1:8080/`. The [Dockerfile](Dockerfile) builds both SQLite replays from the bundled evidence. The [startup script](docker_start.py) serves Overview (`/`), Investigation (`/investigate`), and Planner lab (`/planner-lab`) on `0.0.0.0`. Set `PORT` to override `8080` and map the corresponding container port.

## Research

The [research archive](https://github.com/Nidhi-Sahare/Dolphin/blob/2cd38e0ad41608b3cbfca3a77d61dbca11286c01/docs/research/README.md) contains the earlier reports, benchmark instructions, and links to the original result exports. Use the [archived source snapshot](https://github.com/Nidhi-Sahare/Dolphin/tree/2cd38e0ad41608b3cbfca3a77d61dbca11286c01) to reproduce the broader research experiments.
