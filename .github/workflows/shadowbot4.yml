```yaml
name: Shadowbot 4 Advanced CI

on:
  push:
    branches: [main]
    paths-ignore:
      - "docs/**"
      - "README.md"
      - "training/artifacts/**"
      - "training/data/**"
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: shadowbot4-advanced-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  native:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Set up Python and test Elo chat parser
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Python syntax and Elo parser tests
        run: |
          python -m pip install python-chess requests numpy
          python -m py_compile bot.py elo_picker.py game_insights.py tablebase.py training/train_nnue.py training/build_teacher_dataset.py training/generate_selfplay.py railway/publish_nnue.py shadowbot4/generate_selfplay.py shadowbot4/train_nnue3.py shadowbot4/export_nnue3.py
          python -m unittest discover -s tests -p "test_nnue_memory.py" -v
          python -m unittest discover -s tests -p "test_elo_picker.py" -v
          python -m unittest discover -s tests -p "test_fair_play.py" -v
          python -m unittest discover -s tests -p "test_game_insights.py" -v
          python -m unittest discover -s tests -p "test_tablebase.py" -v
          python -m unittest discover -s tests -p "test_nnue3_training.py" -v
          python -m unittest discover -s tests -p "test_shadowbot4_selfplay.py" -v

      - name: Configure Release
        run: cmake -S shadowbot4 -B build-shadowbot4 -DCMAKE_BUILD_TYPE=Release

      - name: Build engine and tests
        run: cmake --build build-shadowbot4 --config Release --parallel 2

      - name: Audit native x86_64 Release binary
        run: |
          test "$(uname -m)" = "x86_64"
          file build-shadowbot4/shadowbot4 | tee native-binary-type.txt
          grep -Eiq 'ELF 64-bit.*x86-64' native-binary-type.txt

      - name: Perft and NNUE incremental tests
        run: ctest --test-dir build-shadowbot4 --output-on-failure

      - name: UCI and bench smoke test
        shell: bash
        run: |
          output="$(printf 'uci\nisready\nposition startpos\nbench 8\nquit\n' | ./build-shadowbot4/shadowbot4)"
          echo "$output"
          grep -q 'uciok' <<< "$output"
          grep -q 'readyok' <<< "$output"

          opts="$(printf 'uci\nsetoption name Hash value 16\nsetoption name Threads value 1\nsetoption name Move Overhead value 25\nisready\nquit\n' | ./build-shadowbot4/shadowbot4)"
          echo "$opts"
          grep -q 'option name Hash type spin default 64 min 1 max 2048' <<< "$opts"
          grep -q 'option name Threads type spin default 1 min 1 max 1' <<< "$opts"
          grep -q 'option name UCI_LimitStrength type check default false' <<< "$opts"
          grep -q 'option name UCI_Elo type spin default 3000 min 100 max 3000' <<< "$opts"
          grep -q 'Hash set to 16 MB' <<< "$opts"
          grep -q 'Move Overhead set to 25 ms' <<< "$opts"
          grep -q 'option name OutOfBook type check default false' <<< "$opts"

          outbook="$(printf 'setoption name OutOfBook value true\nisready\nquit\n' | ./build-shadowbot4/shadowbot4)"
          echo "$outbook"
          grep -q 'OutOfBook true' <<< "$outbook"

          limited="$( { printf 'uci\nsetoption name UCI_LimitStrength value true\nsetoption name UCI_Elo value 100\nposition startpos\ngo depth 12\n'; sleep 1; printf 'quit\n'; } | ./build-shadowbot4/shadowbot4 )"
          echo "$limited"
          grep -q 'UCI_LimitStrength true' <<< "$limited"
          grep -q 'UCI_Elo set to 100' <<< "$limited"
          grep -q 'bestmove' <<< "$limited"

          grep -Eq 'bench depth [1-8] nodes [0-9]+ time [0-9]+ nps [1-9][0-9]*' <<< "$output"

  docker-build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Build the production Railway Docker image
        run: docker build --pull -t shadowbot4-railway .

      - name: Smoke-test the C++ engine inside the production image
        shell: bash
        run: |
          output="$(printf 'uci\nisready\nposition startpos\ngo depth 4\nquit\n' | docker run -i --rm --entrypoint /app/build-sb4/shadowbot4 shadowbot4-railway)"
          echo "$output"
          grep -q 'id name Shadowbot 4.0' <<< "$output"
          grep -q 'uciok' <<< "$output"
          grep -q 'readyok' <<< "$output"
          grep -q 'bestmove' <<< "$output"

  windows-x64:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4

      - name: Set up MSYS2 UCRT64
        uses: msys2/setup-msys2@v2
        with:
          msystem: UCRT64
          update: true
          install: >-
            mingw-w64-ucrt-x86_64-gcc
            mingw-w64-ucrt-x86_64-cmake
            mingw-w64-ucrt-x86_64-ninja
            mingw-w64-ucrt-x86_64-file

      - name: Configure static Windows Release
        shell: msys2 {0}
        run: cmake -S shadowbot4 -B build-shadowbot4-win64 -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_EXE_LINKER_FLAGS="-static -static-libgcc -static-libstdc++"

      - name: Build Windows engine and tests
        shell: msys2 {0}
        run: cmake --build build-shadowbot4-win64 --parallel 2

      - name: Windows perft, UCI and bench smoke tests
        shell: msys2 {0}
        run: |
          ctest --test-dir build-shadowbot4-win64 --output-on-failure
          exe=./build-shadowbot4-win64/shadowbot4-win64.exe
          file "$exe" | tee windows-binary-type.txt
          grep -Eiq 'PE32\+ executable.*x86-64' windows-binary-type.txt

          output="$(printf 'uci\nisready\nposition startpos\nperft 5\nquit\n' | "$exe")"
          echo "$output"
          grep -q 'id name Shadowbot 4.0' <<< "$output"
          grep -q 'id author oddossososo' <<< "$output"
          grep -q 'uciok' <<< "$output"
          grep -q 'readyok' <<< "$output"
          grep -q '4865609' <<< "$output"

          kiwi="$(printf 'position fen r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1\nperft 4\nquit\n' | "$exe")"
          echo "$kiwi"
          grep -q '4085603' <<< "$kiwi"

          bench="$(printf 'position startpos\nbench 8\nquit\n' | "$exe")"
          echo "$bench"
          grep -Eq 'bench depth [1-8] nodes [0-9]+ time [0-9]+ nps [1-9][0-9]*' <<< "$bench"

      - name: Audit Windows executable imports
        shell: msys2 {0}
        run: |
          objdump -p ./build-shadowbot4-win64/shadowbot4-win64.exe > imports.txt
          grep 'DLL Name:' imports.txt
          if grep -Eiq 'libstdc\+\+|libgcc|libwinpthread|libatomic' imports.txt; then
            echo "Unexpected MinGW runtime DLL dependency detected."
            exit 1
          fi
          echo "No MinGW runtime DLL imports detected."

      - name: Upload standalone Windows executable and README
        uses: actions/upload-artifact@v4
        with:
          name: shadowbot4-win64-standalone
          path: |
            build-shadowbot4-win64/shadowbot4-win64.exe
            shadowbot4/README.md
          if-no-files-found: error

  cutechess:
    runs-on: ubuntu-latest
    needs: native
    steps:
      - uses: actions/checkout@v4

      - name: Install Cute Chess and Stockfish
        run: |
          sudo apt-get update
          sudo apt-get install -y git cmake ninja-build qt6-base-dev qt6-svg-dev stockfish
          git clone --depth=1 https://github.com/cutechess/cutechess.git /tmp/cutechess
          cmake -S /tmp/cutechess -B /tmp/cutechess/build -DWITH_TESTS=OFF -DCMAKE_BUILD_TYPE=Release
          cmake --build /tmp/cutechess/build --target cli --parallel 2

      - name: Build Release engine
        run: |
          cmake -S shadowbot4 -B build-shadowbot4 -DCMAKE_BUILD_TYPE=Release
          cmake --build build-shadowbot4 --config Release --parallel 2

      - name: Run 20-game Stockfish 2200 match
        run: |
          mkdir -p artifacts
          /tmp/cutechess/build/cutechess-cli \
            -engine name=Shadowbot4 cmd=./build-shadowbot4/shadowbot4 proto=uci \
            -engine name=Stockfish cmd=stockfish proto=uci option.UCI_LimitStrength=true option.UCI_Elo=2200 \
            -each tc=5+0.05 \
            -rounds 20 -repeat -concurrency 2 \
            -pgnout artifacts/shadowbot4-vs-stockfish-2200.pgn \
            -recover \
            | tee artifacts/match-summary.txt
          test "$(grep -c 'Finished game' artifacts/match-summary.txt)" -ge 20

      - name: Run 100-game 10s+0.1s self-play stability gauntlet
        run: |
          /tmp/cutechess/build/cutechess-cli \
            -engine name=Shadowbot4White cmd=./build-shadowbot4/shadowbot4 proto=uci \
            -engine name=Shadowbot4Black cmd=./build-shadowbot4/shadowbot4 proto=uci \
            -each tc=10+0.1 \
            -rounds 100 -repeat -concurrency 2 \
            -pgnout artifacts/shadowbot4-selfplay-100.pgn \
            -recover \
            | tee artifacts/selfplay-100-summary.txt
          test "$(grep -c 'Finished game' artifacts/selfplay-100-summary.txt)" -ge 100
          if grep -Eiq 'illegal move|time forfeit|forfeit on time|crash|segmentation fault|engine died|disconnected' artifacts/selfplay-100-summary.txt; then
            echo "Stability gauntlet detected an engine failure."
            exit 1
          fi

      - name: Upload match and stability reports
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: shadowbot4-match-and-stability-reports
          path: artifacts/
          if-no-files-found: warn
```