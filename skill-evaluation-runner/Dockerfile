# Supply an administrator-reviewed base containing python3, node and npm.
# The base and the final runtime image must both be addressed by SHA-256.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG CODEX_VERSION=0.163.0
USER root
RUN command -v python3 && command -v node && command -v npm \
    && npm install --global --ignore-scripts @openai/codex@${CODEX_VERSION} \
    && codex --version \
    && mkdir -p /workspace /opt/atp \
    && chown 10001:10001 /workspace
COPY runner.py /opt/atp/runner.py
RUN chmod 0555 /opt/atp/runner.py
USER 10001:10001
WORKDIR /workspace
ENTRYPOINT ["python3", "/opt/atp/runner.py"]
