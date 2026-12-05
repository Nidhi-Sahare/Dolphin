FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1

WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY app/*.py app/ai01_held_out.jsonl app/ai01_sensor_case.jsonl app/transfer_replay_fixtures.json ./
COPY app/causaltwin_ui/ ./causaltwin_ui/
RUN mkdir replays \
    && python ai01_replay.py replay ai01_held_out.jsonl --db replays/repair.sqlite > /dev/null \
    && python ai01_replay.py replay ai01_sensor_case.jsonl --db replays/sensor.sqlite > /dev/null \
    && chmod -R a+rX /app

USER 10001:10001
EXPOSE 8080
CMD ["python", "docker_start.py"]
