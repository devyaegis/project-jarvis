FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*

COPY assistant.py            /usr/local/bin/ai
COPY planner.py              /usr/local/bin/planner
COPY bridge_client.py        /usr/local/bin/bridge
COPY docker/build/habit.py   /usr/local/bin/habit
RUN chmod 755 /usr/local/bin/ai /usr/local/bin/planner /usr/local/bin/bridge /usr/local/bin/habit

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Stays idle; you talk to it with `ai` on the PC (docker exec).
CMD ["sleep", "infinity"]
