# The QWL service, as one image: QWL, the service, and the workloads it may run, baked in.
# Build from the root of the repository (the context has to hold src/ and examples/ as well as service/):
#   docker build -f service/Dockerfile -t qwl-service .
#   docker run --rm -p 8000:8000 -e PORT=8000 -e QWL_SERVICE_PLANNER_KEYS=app=SHA256 -v qwl-home:/var/qwl qwl-service
# render.yaml at the root of the repository deploys it on Render.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# QWL from this repository, and the service with the versions it was tested with (service/requirements.txt).
WORKDIR /build
COPY pyproject.toml README.md LICENSE NOTICE ./qwl/
COPY src ./qwl/src
COPY service/pyproject.toml service/requirements.txt ./service/
COPY service/qwl_service ./service/qwl_service
RUN pip install -r service/requirements.txt "./qwl[ibm]" ./service && rm -rf /build

# The registered workloads: the service's own, and the MaxCut, portfolio-selection, amplitude-estimation,
# quantum-features, trade-settlement and portfolio-allocation examples, with the modules (and data) they call.
COPY service/workloads/ /app/workloads/
COPY examples/15-maxcut-vqe.qwl.yaml /app/workloads/maxcut-vqe.qwl.yaml
COPY examples/16-portfolio-selection.qwl.yaml /app/workloads/portfolio-selection.qwl.yaml
COPY examples/17-amplitude-estimation.qwl.yaml /app/workloads/amplitude-estimation.qwl.yaml
COPY examples/18-quantum-features.qwl.yaml /app/workloads/quantum-features.qwl.yaml
COPY examples/19-trade-settlement.qwl.yaml /app/workloads/trade-settlement.qwl.yaml
COPY examples/20-portfolio-allocation.qwl.yaml /app/workloads/portfolio-allocation.qwl.yaml
COPY examples/lib/__init__.py examples/lib/maxcut.py examples/lib/portfolio_selection.py examples/lib/amplitude_estimation.py examples/lib/quantum_features.py examples/lib/feature_data.json examples/lib/trade_settlement.py examples/lib/portfolio_allocation.py /app/workloads/lib/
COPY service/docker-entrypoint.sh /usr/local/bin/qwl-service-entrypoint

RUN useradd --create-home --shell /usr/sbin/nologin qwl && mkdir -p /var/qwl && chown qwl:qwl /var/qwl \
    && chmod 755 /usr/local/bin/qwl-service-entrypoint

# QWL_HOME is where the run records, saved plans and simulations live: mount persistent storage there.
# Hardware stays off unless the host sets QWL_SERVICE_HARDWARE=1 (and gives the IBM account as secrets).
ENV QWL_HOME=/var/qwl QWL_SERVICE_WORKLOADS=/app/workloads QWL_SERVICE_HOST=0.0.0.0 QWL_SERVICE_REQUIRE_KEYS=1
WORKDIR /app
EXPOSE 10000
ENTRYPOINT ["qwl-service-entrypoint"]
CMD ["python", "-m", "qwl_service"]
