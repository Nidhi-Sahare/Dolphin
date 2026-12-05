"""Start the hosted Dolphin site with the replays generated in the image."""
import os
from pathlib import Path

from causaltwin_server import main


if __name__ == "__main__":
    replays = Path(__file__).with_name("replays")
    main([
        "--host", "0.0.0.0",
        "--port", os.environ.get("PORT") or "8080",
        "--investigation-db", str(replays / "repair.sqlite"),
        "--sensor-investigation-db", str(replays / "sensor.sqlite"),
    ])
