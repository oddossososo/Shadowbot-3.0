#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <sstream>
#include <string>
#include "chess.hpp"

namespace marlin {
constexpr int INF = 1000000;
constexpr int MATE = 100000;
constexpr int MAX_PLY = 64;
constexpr int VALUES[] = {100, 320, 335, 500, 900, 0};
chess::Board board;
std::uint64_t nodes = 0;
bool stopped = false;
std::chrono::steady_clock::time_point deadline;
bool use_deadline = false;

int evaluate(const chess::Board& b) {
    int score = 0;
    for (int i = 0; i < 64; ++i) {
        chess::Piece p = b.at(chess::Square(i));
        if (p == chess::Piece::NONE) continue;
        const int type = static_cast<int>(p.type());
        if (type < 0 || type > 5) continue;
        const int file = i % 8, rank = i / 8;
        const int relative_rank = p.color() == chess::Color::WHITE ? rank : 7 - rank;
        int value = VALUES[type];
        if (type == 1 || type == 2)
            value += (6 - std::abs(3 - file) - std::abs(3 - rank)) * 5;
        if (type == 0) value += relative_rank * 7;
        score += p.color() == chess::Color::WHITE ? value : -value;
    }
    return b.sideToMove() == chess::Color::WHITE ? score : -score;
}

inline bool time_up() {
    if (!use_deadline || stopped) return stopped;
    if ((nodes & 2047ULL) == 0 && std::chrono::steady_clock::now() >= deadline)
        stopped = true;
    return stopped;
}

int quiescence(chess::Board& b, int alpha, int beta, int ply) {
    ++nodes;
    if (time_up()) return evaluate(b);
    const int stand_pat = evaluate(b);
    if (ply >= MAX_PLY - 1) return stand_pat;
    if (stand_pat >= beta) return stand_pat;
    if (stand_pat > alpha) alpha = stand_pat;

    chess::Movelist moves;
    chess::movegen::legalmoves<chess::movegen::MoveGenType::CAPTURE>(moves, b);
    for (const auto& move : moves) {
        b.makeMove(move);
        const int score = -quiescence(b, -beta, -alpha, ply + 1);
        b.unmakeMove(move);
        if (stopped) return alpha;
        if (score >= beta) return score;
        if (score > alpha) alpha = score;
    }
    return alpha;
}

int search(chess::Board& b, int depth, int alpha, int beta, int ply, bool pv_node) {
    ++nodes;
    if (time_up()) return evaluate(b);
    if (b.isHalfMoveDraw() || b.isInsufficientMaterial()) return 0;
    if (ply >= MAX_PLY - 1) return evaluate(b);

    const bool in_check = b.inCheck();
    if (in_check && depth > 0) ++depth;
    if (depth <= 0) return quiescence(b, alpha, beta, 0);

    chess::Movelist moves;
    chess::movegen::legalmoves(moves, b);
    if (moves.empty()) return in_check ? -MATE + ply : 0;

    std::stable_sort(moves.begin(), moves.end(), [&](const chess::Move& x, const chess::Move& y) {
        return b.isCapture(x) && !b.isCapture(y);
    });

    int best_score = -INF;
    int move_count = 0;
    for (const auto& move : moves) {
        b.makeMove(move);
        int score;
        if (move_count == 0) {
            score = -search(b, depth - 1, -beta, -alpha, ply + 1, pv_node);
        } else {
            score = -search(b, depth - 1, -alpha - 1, -alpha, ply + 1, false);
            if (!stopped && score > alpha && score < beta)
                score = -search(b, depth - 1, -beta, -alpha, ply + 1, pv_node);
        }
        b.unmakeMove(move);
        if (stopped) return best_score == -INF ? evaluate(b) : best_score;
        ++move_count;
        best_score = std::max(best_score, score);
        alpha = std::max(alpha, score);
        if (alpha >= beta) break;
    }
    return best_score;
}

void set_position(const std::string& command) {
    const auto moves_pos = command.find(" moves ");
    const std::string base = moves_pos == std::string::npos ? command : command.substr(0, moves_pos);
    if (base.find("startpos") != std::string::npos) {
        board = chess::Board();
    } else {
        const auto fen_pos = base.find("fen ");
        if (fen_pos == std::string::npos || !board.setFen(base.substr(fen_pos + 4))) {
            std::cout << "info string invalid FEN\n";
            return;
        }
    }
    if (moves_pos == std::string::npos) return;
    std::istringstream input(command.substr(moves_pos + 7));
    std::string uci_move;
    while (input >> uci_move) {
        chess::Movelist legal;
        chess::movegen::legalmoves(legal, board);
        bool found = false;
        for (const auto& move : legal) {
            if (chess::uci::moveToUci(move) == uci_move) {
                board.makeMove(move);
                found = true;
                break;
            }
        }
        if (!found) {
            std::cout << "info string ignored invalid move " << uci_move << "\n";
            break;
        }
    }
}

void go(const std::string& command) {
    int max_depth = 8;
    int move_time = -1;
    int wtime = -1, btime = -1, winc = 0, binc = 0;
    std::istringstream input(command);
    std::string token;
    while (input >> token) {
        if (token == "depth") input >> max_depth;
        else if (token == "movetime") input >> move_time;
        else if (token == "wtime") input >> wtime;
        else if (token == "btime") input >> btime;
        else if (token == "winc") input >> winc;
        else if (token == "binc") input >> binc;
    }
    max_depth = std::clamp(max_depth, 1, MAX_PLY - 2);
    int budget = move_time;
    if (budget < 0) {
        const int remaining = board.sideToMove() == chess::Color::WHITE ? wtime : btime;
        const int increment = board.sideToMove() == chess::Color::WHITE ? winc : binc;
        if (remaining >= 0) budget = std::max(20, remaining / 22 + (increment * 3) / 4 - 30);
    }

    chess::Movelist legal;
    chess::movegen::legalmoves(legal, board);
    if (legal.empty()) {
        std::cout << "bestmove 0000\n";
        return;
    }

    chess::Move best_move = legal[0];
    int previous_score = 0;
    nodes = 0;
    stopped = false;
    use_deadline = budget >= 0;
    if (use_deadline)
        deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(std::max(10, budget));

    for (int depth = 1; depth <= max_depth && !stopped; ++depth) {
        int window = depth >= 4 ? 25 : INF;
        int alpha = depth >= 4 ? std::max(-INF, previous_score - window) : -INF;
        int beta = depth >= 4 ? std::min(INF, previous_score + window) : INF;
        int iteration_score = -INF;
        chess::Move iteration_best = best_move;

        for (;;) {
            int a = alpha;
            int best = -INF;
            for (const auto& move : legal) {
                if (time_up()) break;
                board.makeMove(move);
                int score;
                if (best == -INF) {
                    score = -search(board, depth - 1, -beta, -a, 1, true);
                } else {
                    score = -search(board, depth - 1, -a - 1, -a, 1, false);
                    if (!stopped && score > a && score < beta)
                        score = -search(board, depth - 1, -beta, -a, 1, true);
                }
                board.unmakeMove(move);
                if (stopped) break;
                if (score > best) {
                    best = score;
                    iteration_best = move;
                }
                a = std::max(a, score);
            }
            if (stopped) break;
            iteration_score = best;
            if (iteration_score <= alpha && alpha > -INF) {
                window *= 2;
                alpha = std::max(-INF, previous_score - window);
                continue;
            }
            if (iteration_score >= beta && beta < INF) {
                window *= 2;
                beta = std::min(INF, previous_score + window);
                continue;
            }
            break;
        }
        if (!stopped && iteration_score != -INF) {
            best_move = iteration_best;
            previous_score = iteration_score;
            std::cout << "info depth " << depth << " score cp " << iteration_score
                      << " nodes " << nodes << "\n";
        }
    }
    const auto elapsed = use_deadline ? std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now() - (deadline - std::chrono::milliseconds(std::max(10, budget)))).count() : 0;
    std::cout << "info nodes " << nodes << " time " << elapsed << "\n";
    std::cout << "bestmove " << chess::uci::moveToUci(best_move) << "\n";
    use_deadline = false;
}
}

int main() {
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line == "uci") {
            std::cout << "id name Marlin 2.0\nid author Marlin Project\nuciok\n";
        } else if (line == "isready") {
            std::cout << "readyok\n";
        } else if (line.rfind("position ", 0) == 0) {
            marlin::set_position(line);
        } else if (line.rfind("go", 0) == 0) {
            marlin::go(line);
        } else if (line == "ucinewgame") {
            marlin::board = chess::Board();
        } else if (line == "quit") {
            break;
        }
    }
    return 0;
}
