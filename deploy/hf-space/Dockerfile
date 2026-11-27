# Sourcebound API on a Hugging Face Space (Docker SDK, free CPU tier: 16 GB RAM).
#
# The Space repo holds only this Dockerfile + README.md. The code is pulled from
# the public GitHub repo at build time, so no binary files are pushed to HF.
# Rebuild the Space ("Factory reboot") after pushing to GitHub to pick up changes.
FROM python:3.11-slim

RUN useradd -m -u 1000 user
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/home/user/hf_cache \
    PYTHONPATH=/home/user/app \
    READ_ONLY=true

RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

ARG SOURCEBOUND_REF=main
ADD https://github.com/Kavsiii/Sourcebound/archive/refs/heads/${SOURCEBOUND_REF}.tar.gz /tmp/src.tgz
RUN mkdir -p /tmp/src /home/user/app \
    && tar xzf /tmp/src.tgz -C /tmp/src --strip-components=1 \
    && cp -r /tmp/src/backend/app /tmp/src/backend/shared /tmp/src/backend/demo_data \
             /tmp/src/backend/requirements.txt /home/user/app/ \
    && rm -rf /tmp/src /tmp/src.tgz

WORKDIR /home/user/app
# CPU-only torch first: the default Linux wheel pulls ~2 GB of CUDA libraries.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt
RUN chown -R user:user /home/user

USER user
# Bake the embedding + reranker weights into the image so cold starts only load them.
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; \
    SentenceTransformer('BAAI/bge-large-en-v1.5'); CrossEncoder('BAAI/bge-reranker-v2-m3')"

EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.api.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
