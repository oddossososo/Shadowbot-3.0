#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>
#include "chess.hpp"

namespace marlin {
constexpr int MATE = 30000;
constexpr int INF = 32000;
constexpr int MAX_PLY = 64;
constexpr int VALUES[] = {100, 320, 335, 500, 900, 0};
chess::Board board;
std::uint64_t nodes = 0;
bool stopped = false;
std::chrono::steady_clock::time_point deadline;
bool use_deadline = false;

enum : std::uint8_t { TT_EXACT = 0, TT_ALPHA = 1, TT_BETA = 2 };
struct TTEntry {
    std::uint64_t key = 0;
    std::int16_t score = 0;
    std::uint8_t depth = 0;
    std::uint8_t flag = TT_EXACT;
    chess::Move best_move{};
};
static_assert(sizeof(TTEntry) == 16, "TT entry must remain compact");
std::vector<TTEntry> transposition_table;
std::size_t tt_mask = 0;
std::size_t hash_mb = 64;
void resize_hash(std::size_t mb) {
    hash_mb = std::clamp<std::size_t>(mb, 1, 1024);
    const std::size_t requested = (hash_mb * 1024ULL * 1024ULL) / sizeof(TTEntry);
    std::size_t count = 1;
    while ((count << 1) <= requested) count <<= 1;
    transposition_table.assign(count, TTEntry{});
    tt_mask = count - 1;
}
inline int score_to_tt(int score, int ply) {
    if (score > MATE - MAX_PLY) return score + ply;
    if (score < -MATE + MAX_PLY) return score - ply;
    return score;
}
inline int score_from_tt(int score, int ply) {
    if (score > MATE - MAX_PLY) return score - ply;
    if (score < -MATE + MAX_PLY) return score + ply;
    return score;
}
inline TTEntry* tt_entry(std::uint64_t key) {
    return transposition_table.empty() ? nullptr : &transposition_table[key & tt_mask];
}
void tt_store(std::uint64_t key, int depth, int score, int ply, std::uint8_t flag, chess::Move move) {
    TTEntry* e = tt_entry(key);
    if (!e) return;
    if (e->key == key && depth < e->depth && flag != TT_EXACT) return;
    if (e->key != key || depth >= e->depth || flag == TT_EXACT) {
        e->key = key;
        e->score = static_cast<std::int16_t>(std::clamp(score_to_tt(score, ply), -32767, 32767));
        e->depth = static_cast<std::uint8_t>(std::clamp(depth, 0, 255));
        e->flag = flag;
        e->best_move = move;
    }
}
std::vector<std::uint64_t> hash_history;
inline void make_move(chess::Board& b, chess::Move move) {
    b.makeMove(move);
    hash_history.push_back(b.hash());
}
inline void unmake_move(chess::Board& b, chess::Move move) {
    if (!hash_history.empty()) hash_history.pop_back();
    b.unmakeMove(move);
}
bool is_repetition(const chess::Board& b) {
    if (hash_history.size() < 3) return false;
    const std::uint64_t key = b.hash();
    const std::size_t reversible = std::min<std::size_t>(b.halfMoveClock(), hash_history.size() - 1);
    const std::size_t earliest = hash_history.size() - 1 - reversible;
    std::size_t i = hash_history.size() - 3;
    for (;;) {
        if (i < earliest) break;
        if (hash_history[i] == key) return true;
        if (i < 2) break;
        i -= 2;
    }
    return false;
}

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
    if (b.halfMoveClock() >= 100 || b.isInsufficientMaterial() || is_repetition(b)) return 0;
    if (time_up()) return evaluate(b);
    const bool in_check = b.inCheck();
    const int stand_pat = evaluate(b);
    if (ply >= MAX_PLY) return stand_pat;
    if (!in_check) {
        if (stand_pat >= beta) return stand_pat;
        if (stand_pat > alpha) alpha = stand_pat;
    }

    chess::Movelist moves;
    if (in_check) chess::movegen::legalmoves(moves, b);
    else chess::movegen::legalmoves<chess::movegen::MoveGenType::CAPTURE>(moves, b);
    if (in_check && moves.empty()) return -MATE + ply;
    for (const auto& move : moves) {
        make_move(b, move);
        const int score = -quiescence(b, -beta, -alpha, ply + 1);
        unmake_move(b, move);
        if (stopped) return alpha;
        if (score >= beta) return score;
        if (score > alpha) alpha = score;
    }
    return alpha;
}

int search(chess::Board& b, int depth, int alpha, int beta, int ply, bool pv_node) {
    ++nodes;
    if (time_up()) return evaluate(b);
    if (b.halfMoveClock() >= 100 || b.isInsufficientMaterial() || is_repetition(b)) return 0;
    if (ply >= MAX_PLY) return evaluate(b);

    const int alpha_original = alpha;
    const std::uint64_t key = b.hash();
    TTEntry* entry = tt_entry(key);
    const bool tt_hit = entry && entry->key == key;
    chess::Move tt_move{};
    if (tt_hit) {
        tt_move = entry->best_move;
        if (!pv_node && entry->depth >= depth) {
            const int tt_score = score_from_tt(entry->score, ply);
            if (entry->flag == TT_EXACT ||
                (entry->flag == TT_ALPHA && tt_score <= alpha) ||
                (entry->flag == TT_BETA && tt_score >= beta))
                return tt_score;
        }
    }
    const bool in_check = b.inCheck();
    if (in_check && depth > 0) ++depth;
    if (depth <= 0) return quiescence(b, alpha, beta, ply);

    chess::Movelist moves;
    chess::movegen::legalmoves(moves, b);
    if (moves.empty()) return in_check ? -MATE + ply : 0;

    std::stable_sort(moves.begin(), moves.end(), [&](const chess::Move& x, const chess::Move& y) {
        if (tt_hit && x == tt_move && y != tt_move) return true;
        if (tt_hit && y == tt_move && x != tt_move) return false;
        return b.isCapture(x) && !b.isCapture(y);
    });

    int best_score = -INF;
    chess::Move best_move{chess::Move::NO_MOVE};
    int move_count = 0;
    for (const auto& move : moves) {
        make_move(b, move);
        int score;
        if (move_count == 0) {
            score = -search(b, depth - 1, -beta, -alpha, ply + 1, pv_node);
        } else {
            score = -search(b, depth - 1, -alpha - 1, -alpha, ply + 1, false);
            if (!stopped && score > alpha && score < beta)
                score = -search(b, depth - 1, -beta, -alpha, ply + 1, pv_node);
        }
        unmake_move(b, move);
        if (stopped) return best_score == -INF ? evaluate(b) : best_score;
        ++move_count;
        if (score > best_score) { best_score = score; best_move = move; }
        alpha = std::max(alpha, score);
        if (alpha >= beta) break;
    }
    const std::uint8_t bound = best_score <= alpha_original ? TT_ALPHA :
                               best_score >= beta ? TT_BETA : TT_EXACT;
    tt_store(key, depth, best_score, ply, bound, best_move);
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
    hash_history.clear();
    hash_history.push_back(board.hash());
    if (moves_pos == std::string::npos) return;
    std::istringstream input(command.substr(moves_pos + 7));
    std::string uci_move;
    while (input >> uci_move) {
        chess::Movelist legal;
        chess::movegen::legalmoves(legal, board);
        bool found = false;
        for (const auto& move : legal) {
            if (chess::uci::moveToUci(move) == uci_move) {
                make_move(board, move);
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
    int max_depth = MAX_PLY;
    bool depth_limited = false;
    bool infinite = false;
    int move_time = -1;
    int wtime = -1, btime = -1, winc = 0, binc = 0;
    std::istringstream input(command);
    std::string token;
    while (input >> token) {
        if (token == "depth") { input >> max_depth; depth_limited = true; }
        else if (token == "infinite") infinite = true;
        else if (token == "movetime") input >> move_time;
        else if (token == "wtime") input >> wtime;
        else if (token == "btime") input >> btime;
        else if (token == "winc") input >> winc;
        else if (token == "binc") input >> binc;
    }
    max_depth = std::clamp(max_depth, 1, MAX_PLY);
    int budget = move_time;
    if (budget < 0 && !depth_limited && !infinite) {
        const int remaining = board.sideToMove() == chess::Color::WHITE ? wtime : btime;
        const int increment = board.sideToMove() == chess::Color::WHITE ? winc : binc;
        if (remaining >= 0) budget = std::max(10, remaining / 22 + (increment * 3) / 4 - 200);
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
    use_deadline = budget >= 0 && !infinite;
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
            const std::uint64_t root_key = board.hash();
            TTEntry* root_entry = tt_entry(root_key);
            if (root_entry && root_entry->key == root_key) {
                const chess::Move root_tt_move = root_entry->best_move;
                std::stable_sort(legal.begin(), legal.end(), [&](const chess::Move& x, const chess::Move& y) {
                    if (x == root_tt_move && y != root_tt_move) return true;
                    if (y == root_tt_move && x != root_tt_move) return false;
                    return board.isCapture(x) && !board.isCapture(y);
                });
            }
            for (const auto& move : legal) {
                if (time_up()) break;
                make_move(board, move);
                int score;
                if (best == -INF) {
                    score = -search(board, depth - 1, -beta, -a, 1, true);
                } else {
                    score = -search(board, depth - 1, -a - 1, -a, 1, false);
                    if (!stopped && score > a && score < beta)
                        score = -search(board, depth - 1, -beta, -a, 1, true);
                }
                unmake_move(board, move);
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
            tt_store(board.hash(), depth, iteration_score, 0, TT_EXACT, best_move);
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
    marlin::resize_hash(64);
    marlin::hash_history.push_back(marlin::board.hash());
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line == "uci") {
            std::cout << "id name Marlin 2.0\nid author Marlin Project\noption name Hash type spin default 64 min 1 max 1024\nuciok\n";
        } else if (line == "isready") {
            std::cout << "readyok\n";
        } else if (line.rfind("setoption name Hash value ", 0) == 0) {
            try {
                std::istringstream option(line.substr(std::string("setoption name Hash value ").size()));
                std::size_t value = 64;
                option >> value;
                marlin::resize_hash(value);
            } catch (...) {
                std::cout << "info string invalid Hash value\n";
            }
        } else if (line.rfind("position ", 0) == 0) {
            marlin::set_position(line);
        } else if (line.rfind("go", 0) == 0) {
            marlin::go(line);
        } else if (line == "ucinewgame") {
            marlin::board = chess::Board();
            marlin::hash_history.clear();
            marlin::hash_history.push_back(marlin::board.hash());
            std::fill(marlin::transposition_table.begin(), marlin::transposition_table.end(), marlin::TTEntry{});
        } else if (line == "quit") {
            break;
        }
    }
    return 0;
}
