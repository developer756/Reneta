FROM mambaorg/micromamba:1.5.10-jammy

USER root

WORKDIR /app

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
      curl \
      git \
      libgl1 \
      libglib2.0-0 && \
    rm -rf /var/lib/apt/lists/*

ENV STRATA_BUILD_PROFILE=cloud-slim-v17

COPY --chown=$MAMBA_USER:$MAMBA_USER reneta_env /tmp/reneta_env
COPY --chown=$MAMBA_USER:$MAMBA_USER reneta_web/backend/requirements.cloud.txt /tmp/requirements.cloud.txt

RUN micromamba create -y -n reneta_runtime -f /tmp/reneta_env/web_runtime.yml && \
    micromamba run -n reneta_runtime pip install --no-cache-dir -r /tmp/requirements.cloud.txt && \
    echo "STRATA_BUILD_PROFILE=${STRATA_BUILD_PROFILE}" && \
    micromamba clean --all --yes

ENV PATH=/opt/conda/envs/reneta_runtime/bin:/opt/conda/bin:${PATH}
ENV STRATA_ENGINE_PROJECT_ROOT=/app
ENV CONDA_DEFAULT_ENV=reneta_runtime

COPY reneta_runtime ./reneta_runtime
COPY reneta_web/backend/ ./

EXPOSE 8080

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}"]
