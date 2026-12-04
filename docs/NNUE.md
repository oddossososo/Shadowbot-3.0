# Shadowbot NNUE training

This is Shadowbot's own network format, not a Stockfish \`.nnue\` file.

## Training

Install \`numpy\` and \`python-chess\` using \`pip install -r requirements.txt\`. Export completed games to PGN, then run:

\`\`\`sh
python tools/train_nnue.py \\
  --pgn teacher-games.pgn \\
  --teacher-engine /usr/games/stockfish \\
  --depth 10 --max-positions 5000 --epochs 80 \\
  --output shadowbot.nnue
\`\`\`

The teacher is called only by this offline training program. It does not choose, suggest, or override moves in live games. Use a sufficiently varied set of positions; at least 100 analysed positions are required, and thousands are strongly preferred.

## Loading

In a UCI GUI, set:

\`\`\`text
setoption name NNUEFile value /path/to/shadowbot.nnue
setoption name NNUEWeight value 50
\`\`\`

The weight is a blend percentage: 0 uses only the handcrafted evaluator, 100 uses only the neural output. The default 0 keeps the existing evaluator fully active until match tests validate the trained net. If no valid network is loaded, Shadowbot automatically keeps using its existing evaluator.

## Format and limitations

The \`SBNNUE1\` file contains a little-endian header (magic, input count 768, hidden count 32), followed by float32 input weights (768×32), hidden biases (32), output weights (32), and one output bias. Inputs are 12 piece types × 64 oriented squares. The hidden layer uses clipped ReLU [0,1] and the output is in centipawns.

This first version rebuilds the sparse hidden accumulator from the current board at each evaluation. Incremental accumulator updates, quantized SIMD inference, and paired-game Elo testing are not implemented yet. A successful build or network load does not prove a playing-strength gain.
