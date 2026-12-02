#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <string>

namespace shadowbot {

// Original compact Shadowbot NNUE: 768 piece-square inputs, 32 clipped-ReLU
// hidden units, one centipawn output. The file format is documented in
// tools/train_nnue.py and is not compatible with Stockfish network files.
class Nnue {
public:
    static constexpr std::uint32_t INPUTS = 768;
    static constexpr std::uint32_t HIDDEN = 32;

    bool load(const std::string& path) {
        std::ifstream in(path, std::ios::binary);
        if (!in) return false;
        char magic[8]{};
        std::uint32_t inputs = 0, hidden = 0;
        in.read(magic, sizeof(magic));
        in.read(reinterpret_cast<char*>(&inputs), sizeof(inputs));
        in.read(reinterpret_cast<char*>(&hidden), sizeof(hidden));
        if (!in || std::string(magic, sizeof(magic)) != std::string("SBNNUE1\0", 8)
            || inputs != INPUTS || hidden != HIDDEN) return false;

        std::array<float, INPUTS * HIDDEN> w1{};
        std::array<float, HIDDEN> b1{};
        std::array<float, HIDDEN> w2{};
        float b2 = 0.0F;
        in.read(reinterpret_cast<char*>(w1.data()), sizeof(w1));
        in.read(reinterpret_cast<char*>(b1.data()), sizeof(b1));
        in.read(reinterpret_cast<char*>(w2.data()), sizeof(w2));
        in.read(reinterpret_cast<char*>(&b2), sizeof(b2));
        if (!in || in.peek() != std::char_traits<char>::eof()) return false;
        for (float v : w1) if (!std::isfinite(v)) return false;
        for (float v : b1) if (!std::isfinite(v)) return false;
        for (float v : w2) if (!std::isfinite(v)) return false;
        if (!std::isfinite(b2)) return false;
        weights1_ = w1;
        bias1_ = b1;
        weights2_ = w2;
        bias2_ = b2;
        loaded_ = true;
        return true;
    }

    template <typename Board>
    int evaluate_white(const Board& board) const {
        if (!loaded_) return 0;
        std::array<float, HIDDEN> hidden = bias1_;
        for (int square = 0; square < 64; ++square) {
            const auto piece = board.at(typename Board::Square(square));
            if (piece == Board::Piece::NONE) continue;
            const int type = static_cast<int>(piece.type());
            if (type < 0 || type > 5) continue;
            const int color = piece.color() == Board::Color::WHITE ? 0 : 1;
            const int oriented_square = color == 0 ? square : (square ^ 56);
            const std::size_t feature =
                static_cast<std::size_t>((color * 6 + type) * 64 + oriented_square);
            const float* row = weights1_.data() + feature * HIDDEN;
            for (std::size_t h = 0; h < HIDDEN; ++h)
                hidden[h] += row[h];
        }
        float output = bias2_;
        for (std::size_t h = 0; h < HIDDEN; ++h) {
            const float activation = std::clamp(hidden[h], 0.0F, 1.0F);
            output += activation * weights2_[h];
        }
        return static_cast<int>(std::clamp(output, -2000.0F, 2000.0F));
    }

    bool loaded() const { return loaded_; }

private:
    std::array<float, INPUTS * HIDDEN> weights1_{};
    std::array<float, HIDDEN> bias1_{};
    std::array<float, HIDDEN> weights2_{};
    float bias2_ = 0.0F;
    bool loaded_ = false;
};

} // namespace shadowbot
