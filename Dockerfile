FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    SHADOWBOT_ALLOW_RATED=false \
    SHADOWBOT_SELFPLAY=0
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ninja-build ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

# Build the Shadowbot 4.0 C++20 engine, not the legacy root/src engine.
COPY . .
RUN cmake -S shadowbot4 -B build-sb4 -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build-sb4 --parallel "$(nproc)" \
    && test -x /app/build-sb4/shadowbot4

ENV SHADOWBOT_ENGINE_PATH=/app/build-sb4/shadowbot4
ENV SHADOWBOT_NNUE_PATH=/app/training/artifacts/shadowbot4-sbnnue3.nnue
ENV SHADOWBOT_BOOK_PATH=/app/book.bin
ENV SHADOWBOT_BOOK_ZIP=/app/DCbook_large.zip

# Railway is production-only: no idle self-play or background training workload.
# NNUE self-play/training runs on GitHub Actions instead.
ENV SHADOWBOT_SELFPLAY=0

CMD ["python", "-u", "bot.py"]
