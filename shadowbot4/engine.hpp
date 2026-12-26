#pragma once
static_assert(sizeof(void*) == 8, "64-bit build required");
#if !defined(__x86_64__) && !defined(_M_X64)
#error "Shadowbot 4.0 Release targets x86_64 only"
#endif
#include "movegen.hpp"
#include "nnue3.hpp"
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace nnue3 = shadowbot::nnue3;

namespace sb4 {
// True when the side to move can deliver checkmate on its next move.
bool opponent_has_mate_in_1(sb::Position position);
constexpr int INF=32000, MATE=30000, MAX_PLY=128;
struct Limits {
    int depth=64, movetime_ms=0, wtime_ms=-1, btime_ms=-1, winc_ms=0, binc_ms=0, move_overhead_ms=50;
    int elo=3000;
    bool strength_limit=false;
    bool out_of_book=false;
    std::uint64_t node_limit=0;
    int strength_tolerance_cp=0;
    std::vector<std::uint64_t> repetition_keys{};
};
struct SearchResult { sb::Move best=sb::Move::NO_MOVE; int score=0, depth=0, seldepth=0; std::uint64_t nodes=0; };
struct SearchTuning {
    int lmr_base=1;
    int lmr_move_divisor=3;
    int null_move_base=2;
    int null_move_depth_divisor=4;
    int null_move_eval_divisor=250;
    int futility_base=180;
    int futility_per_depth=110;
    int passed_pawn_scale=100;
};
class Engine {
public:
    void set_search_tuning(const SearchTuning& tuning) noexcept { tuning_=tuning; }
    Engine();
    void new_game();
    bool resize_hash(int megabytes);
    int hash_megabytes() const noexcept { return hash_mb_; }
    void stop() noexcept { stop_.store(true,std::memory_order_relaxed); }
    bool set_eval_file(const std::string& path);
    void set_hybrid_eval(bool enabled,int hce_weight_percent);
    const std::string& eval_file() const noexcept { return eval_file_; }
    bool nnue_loaded() const noexcept { return net_.loaded; }
    bool legacy2_loaded() const noexcept { return net_.legacy2; }
    SearchResult search(sb::Position root,const Limits& limits);
    std::uint64_t perft(sb::Position& p,int depth) const { return sb::perft(p,depth); }
private:
    struct Entry { std::uint64_t key=0; sb::Move move=sb::Move::NO_MOVE; std::int16_t score=0; std::uint8_t depth=0,flag=0; };
    std::vector<Entry> tt_;
    std::vector<std::pair<sb::Move,int>> root_scores_;
    std::uint64_t node_limit_=0;
    int hash_mb_=64;
    SearchTuning tuning_{};
    std::array<std::array<sb::Move,2>,MAX_PLY> killers_{};
    std::array<std::array<std::array<int,64>,64>,2> history_{};
    std::array<std::array<sb::Move,64>,64> countermove_{};
    std::array<std::array<int,64>,64> continuation_{};
    // Move-conditioned evaluation correction history (bounded, learned from quiet cutoffs).
    std::array<std::array<std::array<int,64>,64>,2> correction_history_{};
    std::array<std::uint64_t,MAX_PLY> path_keys_{};
    std::array<bool,MAX_PLY> repetition_path_{};
    std::array<bool,MAX_PLY> path_capture_{};
    // Bound consecutive checking-move extensions on each search path.
    std::array<std::uint8_t,MAX_PLY> consecutive_check_extensions_{};
    int seldepth_=0;
    std::vector<std::uint64_t> repetition_history_{};
    nnue3::Network net_{};
    std::string eval_file_;
    bool hybrid_eval_enabled_=false;
    int hybrid_hce_weight_=25;
    std::atomic<bool> stop_{false};
    std::chrono::steady_clock::time_point deadline_{},soft_deadline_{},search_start_{};
    int normal_soft_budget_ms_=0;
    bool timed_=false,soft_timed_=false;
    std::uint64_t nodes_=0;
    int evaluate(const sb::Position& p,const nnue3::Accumulator& acc) const;
    int search_node(sb::Position& p,nnue3::Accumulator& acc,int depth,int alpha,int beta,int ply,bool pv,const sb::Move& previous,const sb::Move& excluded=sb::Move::NO_MOVE);
    int quiescence(sb::Position& p,nnue3::Accumulator& acc,int alpha,int beta,int ply,int qply=0);
    int move_score(const sb::Position& p,const sb::Move& m,const sb::Move& ttmove,int ply,const sb::Move& previous) const;
    int see(sb::Position p,const sb::Move& m) const;
    bool should_stop();
    static int score_to_tt(int score,int ply);
    static int score_from_tt(int score,int ply);
};
}
