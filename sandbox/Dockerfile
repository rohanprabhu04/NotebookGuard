# Pinned CPU-based ML sandbox image (Owner: Member 4)
# Must run as non-root user, no network, read-only rootfs where feasible, dropped capabilities.
FROM python:3.11-slim

WORKDIR /workspace

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm -f /tmp/requirements.txt

# Create non-root runner user
RUN useradd --create-home --shell /bin/bash sandboxuser
COPY runner.py /opt/notebookguard/runner.py

USER sandboxuser

ENTRYPOINT ["python", "/opt/notebookguard/runner.py"]
