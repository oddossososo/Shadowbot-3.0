FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake git unzip curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Build official Stockfish; its build fetches the compatible official NNUE networks.
RUN git clone --branch sf_19 --depth 1 https://github.com/official-stockfish/Stockfish.git /app/stockfish \
    && make -C /app/stockfish/src -j2 build ARCH=x86-64 \
    && test -x /app/stockfish/src/stockfish

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

# Extract the first Polyglot .bin entry regardless of its name inside the ZIP.
COPY komodo.zip .
RUN set -eu; \
    BOOK_ENTRY="$(unzip -Z1 komodo.zip | awk 'tolower(substr($0,length($0)-3)) == ".bin" {print; exit}')"; \
    test -n "$BOOK_ENTRY"; \
    unzip -p komodo.zip "$BOOK_ENTRY" > book.bin; \
    test -s book.bin; \
    test $(( $(stat -c%s book.bin) % 16 )) -eq 0; \
    rm komodo.zip

COPY CMakeLists.txt .
COPY src/ ./src/
RUN cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build --config Release --parallel 2

COPY bot.py learning.py selfplay.py .
ENV SHADOWBOT_ENGINE_PATH=/app/build/shadowbot
ENV STOCKFISH_ENGINE_PATH=/app/stockfish/src/stockfish
ENV SHADOWBOT_BOOK_PATH=/app/book.bin

CMD ["python", "-u", "bot.py"]
