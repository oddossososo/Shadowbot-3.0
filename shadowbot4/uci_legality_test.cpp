#include "engine.hpp"
#include "attacks.hpp"
#include "movegen.hpp"
#include <array>
#include <iostream>
#include <string>

int main() {
    sb::init_attacks();
    sb::init_zobrist();
    const std::array<std::string, 3> fens{{
        "2k5/6B1/1p4p1/p1p1b2p/P1P4P/1P3Kp1/8/6R1 w - - 7 37",
        "r1b2k2/8/1ppp2r1/P5B1/P1P2PpP/3P2P1/8/5K1R w - - 1 37",
        "r2r4/7p/2pk1p2/p2P2p1/P6P/1Q1PRP1B/8/4K3 w - - 1 37"
    }};

    for (std::size_t i = 0; i < fens.size(); ++i) {
        sb::Position root;
        if (!root.set_fen(fens[i])) {
            std::cerr << "invalid regression FEN " << i + 1 << "\n";
            return 1;
        }
        sb::MoveList legal;
        sb::generate_legal(root, legal);
        if (legal.empty()) {
            std::cerr << "unexpected terminal regression FEN " << i + 1 << "\n";
            return 1;
        }

        sb4::Engine engine;
        sb4::Limits limits;
        limits.depth = 5;
        limits.node_limit = 100000;
        const auto result = engine.search(root, limits);
        bool found = false;
        for (const auto& move : legal) {
            if (move == result.best) {
                found = true;
                break;
            }
        }
        if (!found) {
            std::cerr << "engine returned illegal root move in regression FEN "
                      << i + 1 << ": " << sb::move_to_uci(result.best) << "\n";
            return 1;
        }
        std::cout << "FEN " << i + 1 << ": legal bestmove "
                  << sb::move_to_uci(result.best) << "\n";
    }
    return 0;
}
