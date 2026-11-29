FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake git unzip \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

# Install the Komodo Polyglot opening book as Marlin's book.bin.
COPY komodo.zip .
RUN unzip -p komodo.zip komodo.bin > book.bin \
    && test -s book.bin \
    && test $(( $(stat -c%s book.bin) % 16 )) -eq 0 \
    && rm komodo.zip

COPY CMakeLists.txt .
COPY src/ ./src/
RUN cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build --config Release --parallel 2

COPY bot.py .
ENV MARLIN_ENGINE_PATH=/app/build/marlin
ENV MARLIN_BOOK_PATH=/app/book.bin

CMD ["python", "-u", "bot.py"]
