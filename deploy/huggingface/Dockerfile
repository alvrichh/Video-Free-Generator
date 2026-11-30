# Hugging Face Space for the private phone page. Pin VFG_REF to a tested commit of the repository.
FROM python:3.12-slim-bookworm

ARG VFG_REF=723921d
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1 \
    PORT=7860

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home video

RUN python -m pip install --disable-pip-version-check --no-cache-dir \
    "video-free-generator[chatgpt] @ https://github.com/alvrichh/Video-Free-Generator/archive/${VFG_REF}.zip"

USER video
WORKDIR /home/video
EXPOSE 7860
CMD ["python", "-m", "video_free_generator.chatgpt_server"]
