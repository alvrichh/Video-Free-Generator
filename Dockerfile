FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1 \
    PORT=7860

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home video

WORKDIR /opt/vfg
COPY pyproject.toml README.md LICENSE ./
COPY video_free_generator/ ./video_free_generator/
RUN python -m pip install --disable-pip-version-check --no-cache-dir '.[chatgpt]'

USER video
WORKDIR /home/video
EXPOSE 7860
CMD ["python", "-m", "video_free_generator.chatgpt_server"]
