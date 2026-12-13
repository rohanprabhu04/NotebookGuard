# Pinned CPU-based ML sandbox image (Owner: Member 4)
# Runs as non-root user, supports --network=none, --read-only rootfs with /tmp tmpfs,
# dropped capabilities, and memory/CPU/PID limits.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MPLBACKEND=Agg \
    HOME=/tmp/sandboxhome \
    IPYTHONDIR=/tmp/ipython \
    MPLCONFIGDIR=/tmp/matplotlib \
    JUPYTER_CONFIG_DIR=/tmp/jupyter \
    JUPYTER_DATA_DIR=/tmp/jupyter_data \
    JUPYTER_RUNTIME_DIR=/tmp/jupyter_runtime

WORKDIR /workspace

COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt

# Create deterministic non-root runner user and immutable runner location
RUN useradd --create-home --uid 10001 --shell /bin/bash sandboxuser \
    && mkdir -p /opt/notebookguard /workspace /work \
    && chmod 0755 /opt/notebookguard /workspace /work

COPY runner.py /opt/notebookguard/runner.py
RUN chmod 0644 /opt/notebookguard/runner.py

USER sandboxuser

ENTRYPOINT ["python", "/opt/notebookguard/runner.py"]
