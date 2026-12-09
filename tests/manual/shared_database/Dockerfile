ARG BASE=code-factory:local
FROM ${BASE}
USER root
RUN apt-get update && apt-get install -y --no-install-recommends procps && rm -rf /var/lib/apt/lists/*
USER factory
