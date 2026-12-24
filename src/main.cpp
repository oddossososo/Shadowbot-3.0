#include <algorithm>
#include <array>
#include <atomic>
#include <mutex>
#include <thread>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <random>
#include <sstream>
#include <string>
#include <utility>
#include <vector>
#include "position.hpp"
#include "tt.hpp"
#include "nnue.hpp"
#include "movegen.hpp"
#include "attacks.hpp"
#include "polyglot_random.h"
#include "tbprobe.h"

namespace shadowbot {
constexpr int MATE = 30000;
constexpr int INF = 32000;
constexpr int MAX_PLY = 64;
constexpr int VALUES[] = {100, 320, 335, 500, 900, 0};
sb::Position board = []{ sb::Position p; p.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"); return p; }();
thread_local std::uint64_t nodes = 0;
thread_local sb::Move completed_root_move{sb::Move::NO_MOVE};
std::atomic<std::uint64_t> total_nodes{0};
std::atomic<bool> stopped{false};
int thread_count = 1;
std::chrono::steady_clock::time_point hard_deadline, soft_deadline;
bool use_deadline = false;
int move_overhead_ms = 250;
int contempt_cp = 35;
sb::Color root_side = sb::Color::WHITE;
thread_local std::array<int, MAX_PLY> static_eval_history{};
thread_local std::array<bool, MAX_PLY> static_eval_valid{};
inline int draw_score(const sb::Position& b) {
    return b.side == root_side ? -contempt_cp : contempt_cp;
}
bool own_book = true;
int book_depth = 2;
std::string syzygy_path;
int syzygy_probe_limit = 7;
int syzygy_probe_depth = 1;
bool syzygy_50_move_rule = true;
bool syzygy_initialized = false;
thread_local std::uint64_t syzygy_wdl_probe_count = 0;
#ifndef SHADOWBOT_DEFAULT_BOOK_PATH
#define SHADOWBOT_DEFAULT_BOOK_PATH "book.bin"
#endif
std::string book_file = SHADOWBOT_DEFAULT_BOOK_PATH;
struct PolyglotEntry { std::uint64_t key; std::uint16_t move, weight; };
std::vector<PolyglotEntry> opening_book;
std::mt19937_64 book_rng{std::random_device{}()};

struct EvalWeights { int pawn_structure = 1000; int king_safety = 1000; int mobility = 0; int knight_outpost = 1000; int nnue = 1000; };
EvalWeights eval_weights;

nnue::Network nnue_network;
alignas(64) thread_local std::array<nnue::Accumulator, MAX_PLY + 8> nnue_acc_stack{};
// Fathom uses the same A1=0 square indexing as the chess library.
struct TbPosition { std::uint64_t white, black, kings, queens, rooks, bishops, knights, pawns; unsigned rule50, castling, ep; bool turn; };
TbPosition to_tb_position(const sb::Position& b, bool apply_rule50) {
 int ep=b.ep; if(ep<0||ep>=64) ep=0;
 return {b.us(sb::Color::WHITE),b.us(sb::Color::BLACK),
  b.pieces(sb::PieceType::KING),b.pieces(sb::PieceType::QUEEN),
  b.pieces(sb::PieceType::ROOK),b.pieces(sb::PieceType::BISHOP),
  b.pieces(sb::PieceType::KNIGHT),b.pieces(sb::PieceType::PAWN),
  apply_rule50?std::min<unsigned>(100,b.halfmove):0U,
  static_cast<unsigned>(b.castling),static_cast<unsigned>(ep),b.sideToMove()==sb::Color::WHITE};
}
bool syzygy_can_probe(const sb::Position& b) {
 if(!syzygy_initialized||syzygy_probe_limit<=0||TB_LARGEST==0) return false;
 if(b.castling!=0) return false;
 const unsigned count=__builtin_popcountll(b.occ()); return count<=static_cast<unsigned>(syzygy_probe_limit)&&count<=TB_LARGEST;
}
bool probe_syzygy_wdl(const sb::Position& b,int depth,int ply,int& score) {
 if(!syzygy_can_probe(b)||depth<syzygy_probe_depth) return false;
 if(b.halfmove!=0||b.castling!=0) return false;
 const auto p=to_tb_position(b,false);
 const unsigned r=tb_probe_wdl(p.white,p.black,p.kings,p.queens,p.rooks,p.bishops,p.knights,p.pawns,0,p.castling,p.ep,p.turn);
 if(r==TB_RESULT_FAILED) return false;
 ++syzygy_wdl_probe_count;
 switch(r) { case TB_WIN: score=MATE-ply-1; return true; case TB_LOSS: score=-MATE+ply+1; return true;
 case TB_CURSED_WIN: score=syzygy_50_move_rule?0:MATE-ply-1; return true;
 case TB_BLESSED_LOSS: score=syzygy_50_move_rule?0:-MATE+ply+1; return true; case TB_DRAW: score=draw_score(b); return true; default:return false; }
}
bool probe_syzygy_root(const sb::Position& b,const sb::MoveList& legal,sb::Move& best) {
 if(!syzygy_can_probe(b)) return false;
 const auto p=to_tb_position(b,syzygy_50_move_rule);
 const unsigned r=tb_probe_root(p.white,p.black,p.kings,p.queens,p.rooks,p.bishops,p.knights,p.pawns,p.rule50,p.castling,p.ep,p.turn,nullptr);
 if(r==TB_RESULT_FAILED||r==TB_RESULT_CHECKMATE||r==TB_RESULT_STALEMATE) return false;
 ++syzygy_wdl_probe_count;
 const int from=TB_GET_FROM(r),to=TB_GET_TO(r),promotion=TB_GET_PROMOTES(r); const bool ep=TB_GET_EP(r)!=0;
 for(const auto& m:legal) {
  if(m.from!=from||m.to!=to||(m.typeOf()==sb::Move::ENPASSANT)!=ep) continue;
  int pcode=0; if(m.typeOf()==sb::Move::PROMOTION) {
   if(m.promotionType()==sb::PieceType::QUEEN) pcode=TB_PROMOTES_QUEEN; else if(m.promotionType()==sb::PieceType::ROOK) pcode=TB_PROMOTES_ROOK; else if(m.promotionType()==sb::PieceType::BISHOP) pcode=TB_PROMOTES_BISHOP; else if(m.promotionType()==sb::PieceType::KNIGHT) pcode=TB_PROMOTES_KNIGHT;
  }
  if(pcode==promotion) {best=m;return true;}
 } return false;
}
void set_syzygy_path(const std::string& path) {
 if(syzygy_initialized) tb_free();
 syzygy_initialized=false; syzygy_path=(path=="<empty>"?"":path);
 if(syzygy_path.empty()) {std::cout<<"info string Syzygy disabled\n";return;}
 syzygy_initialized=tb_init(syzygy_path.c_str());
 if(syzygy_initialized) std::cout<<"info string Syzygy initialized: pieces="<<TB_LARGEST<<" path="<<syzygy_path<<"\n";
 else std::cout<<"info string Syzygy initialization failed: "<<syzygy_path<<"\n";
}

enum : std::uint8_t { TT_EXACT = 0, TT_ALPHA = 1, TT_BETA = 2 };
struct PackedMove {
    std::uint32_t value = 0;
    PackedMove() = default;
    explicit PackedMove(std::uint32_t raw) : value(raw ? (raw | 0x80000000u) : 0u) {}
    PackedMove(const sb::Move& m) { *this = m; }
    PackedMove& operator=(const sb::Move& m) {
        if (m.from < 0 || m.to < 0) { value = 0; return *this; }
        value = 0x80000000u | (static_cast<std::uint32_t>(m.from) & 63u) |
                ((static_cast<std::uint32_t>(m.to) & 63u) << 6) |
                ((static_cast<std::uint32_t>(m.promotion) & 7u) << 12) |
                (static_cast<std::uint32_t>(m.ep) << 15) |
                (static_cast<std::uint32_t>(m.castle) << 16);
        return *this;
    }
    operator sb::Move() const {
        if (!(value & 0x80000000u)) return sb::Move::NO_MOVE;
        return {static_cast<int>(value & 63u), static_cast<int>((value >> 6) & 63u),
                static_cast<sb::PieceType>((value >> 12) & 7u),
                ((value >> 15) & 1u) != 0, ((value >> 16) & 1u) != 0};
    }
};
using TTEntry = shadowbot::tt::Record;
shadowbot::tt::Table transposition_table;

// Move-ordering heuristics. Scores are kept separate from sb::Move so the
// library's compact move representation is never overloaded.
thread_local std::array<std::array<sb::Move, 2>, MAX_PLY> killer_moves{};
thread_local std::array<std::array<sb::Move, 64>, 64> counter_moves{};
thread_local std::array<std::array<std::array<int, 64>, 64>, 2> history_scores{};
// Compact hashed continuation tables avoid the multi-megabyte 4-D arrays used
// by direct indexing. The 2-ply table adds context from the move before last.
constexpr std::size_t CONTINUATION_HISTORY_SIZE = 1u << 16;
thread_local std::array<std::array<std::int16_t, CONTINUATION_HISTORY_SIZE>, 2> continuation_history_1{};
thread_local std::array<std::array<std::int16_t, CONTINUATION_HISTORY_SIZE>, 2> continuation_history_2{};
thread_local std::array<std::array<std::array<std::array<std::int16_t, 64>, 6>, 6>, 2> capture_history{};
thread_local std::array<sb::Move, MAX_PLY> previous_moves{};
// Pawn-structure cache: direct-mapped, thread-local and collision-checked.
constexpr std::size_t PAWN_CACHE_SIZE = 1u << 14;
struct PawnCacheEntry { std::uint64_t key = 0; std::int16_t score = 0; bool valid = false; };
thread_local std::array<PawnCacheEntry, PAWN_CACHE_SIZE> pawn_structure_cache{};
thread_local std::array<std::uint64_t, PAWN_CACHE_SIZE> correction_keys{};
thread_local std::array<std::int16_t, PAWN_CACHE_SIZE> correction_values{};
thread_local std::array<bool, PAWN_CACHE_SIZE> correction_valid{};

inline std::uint64_t pawn_hash(const sb::Position& b) {
    std::uint64_t x = b.pieces(sb::PieceType::PAWN, sb::Color::WHITE) ^
        (b.pieces(sb::PieceType::PAWN, sb::Color::BLACK) * 0x9e3779b97f4a7c15ULL);
    x ^= x >> 30; x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27; x *= 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}

inline int correction_for(const sb::Position& b) {
    const auto key = pawn_hash(b) ^ (b.sideToMove() == sb::Color::WHITE
        ? 0x243f6a8885a308d3ULL : 0x13198a2e03707344ULL);
    const auto index = static_cast<std::size_t>(key) & (PAWN_CACHE_SIZE - 1);
    return correction_valid[index] && correction_keys[index] == key
        ? correction_values[index] : 0;
}

inline void update_correction(const sb::Position& b, int residual, int depth) {
    const auto key = pawn_hash(b) ^ (b.sideToMove() == sb::Color::WHITE
        ? 0x243f6a8885a308d3ULL : 0x13198a2e03707344ULL);
    const auto index = static_cast<std::size_t>(key) & (PAWN_CACHE_SIZE - 1);
    if (!correction_valid[index] || correction_keys[index] != key) {
        correction_keys[index] = key;
        correction_values[index] = 0;
        correction_valid[index] = true;
    }
    const int bonus = std::clamp(residual * std::min(depth, 8) / 16, -64, 64);
    const int current = correction_values[index];
    correction_values[index] = static_cast<std::int16_t>(
        std::clamp(current + bonus - current * std::abs(bonus) / 1024, -1024, 1024));
}



// Precompute late-move reductions once. This avoids repeated floating-point
// logarithms inside the hottest part of the search tree.
const auto LMR_REDUCTIONS = [] {
    std::array<std::array<std::uint8_t, 256>, MAX_PLY + 1> table{};
    for (int depth = 1; depth <= MAX_PLY; ++depth) {
        for (int move_number = 1; move_number < 256; ++move_number) {
            const double raw =
                std::log2(static_cast<double>(depth)) *
                std::log2(static_cast<double>(move_number)) / 2.0;
            table[depth][move_number] =
                static_cast<std::uint8_t>(std::clamp(static_cast<int>(raw), 1, 3));
        }
    }
    return table;
}();

inline int precomputed_lmr_reduction(int depth, int move_count) {
    const int d = std::clamp(depth, 1, MAX_PLY);
    const int m = std::clamp(move_count + 1, 1, 255);
    return LMR_REDUCTIONS[d][m];
}

// Runtime switches for the engine's existing search optimisations.
bool use_transposition_table = true;
bool use_move_ordering = true;
bool use_history_heuristics = true;
bool use_late_move_reductions = true;
bool use_null_move_pruning = true;
bool use_iterative_deepening = true;
bool use_quiescence_see = true;
bool use_quiescence_delta_pruning = true;
bool use_search_see_pruning = true;
bool use_late_move_pruning = true;
bool use_futility_pruning = true;
bool use_reverse_futility_pruning = true;
// UPDATED: ProbCut searches promising captures at reduced depth before the full tree.
bool use_probcut = true;
// UPDATED: Five independently switchable selective-search experiments.
bool use_razoring = true;
bool use_capture_futility_pruning = true;
bool use_history_pruning = true;
bool use_extended_futility_pruning = true;
bool use_multicut_pruning = false;
// UPDATED: Counters show whether each selective rule actually fires.
thread_local std::uint64_t razoring_attempts = 0, razoring_cutoffs = 0;
thread_local std::uint64_t capture_futility_prunes = 0, history_prunes = 0;
thread_local std::uint64_t extended_futility_prunes = 0, multicut_probes = 0, multicut_cutoffs = 0;
bool use_aspiration_windows = true;

inline bool is_promotion(const sb::Move& move) {
    return move.typeOf() == sb::Move::PROMOTION;
}

// Threshold Static Exchange Evaluation. This models captures on one square
// using occupancy bitboards only; it never makes or unmakes a board move.
constexpr int SEE_VALUE[7] = {100, 320, 330, 500, 900, 20000, 0};

inline bool see_ge(const sb::Position& b, const sb::Move& move, int threshold) {
    // Promotions and en-passant alter material/occupancy in special ways.
    // Keep them out of SEE pruning; they are rare and should be searched.
    if (move.typeOf() != sb::Move::NORMAL) return threshold <= 0;

    const sb::Square from = move.from;
    const sb::Square to = move.to;
    const sb::PieceView moving = b.at(from);
    const sb::PieceView captured = b.at(to);
    if (moving == sb::EMPTY) return false;

    const int captured_value = captured == sb::EMPTY
        ? 0 : SEE_VALUE[static_cast<int>(captured.type())];
    int swap = captured_value - threshold;
    if (swap < 0) return false;

    const int moving_value = SEE_VALUE[static_cast<int>(moving.type())];
    swap = moving_value - swap;
    if (swap <= 0) return true;

    sb::Bitboard occupied = b.occ()
        ^ sb::bit(from)
        ^ sb::bit(to);
    const sb::Color us = b.sideToMove();
    sb::Color side = ~us;

    const sb::Bitboard knights = b.pieces(sb::PieceType::KNIGHT);
    const sb::Bitboard bishops = b.pieces(sb::PieceType::BISHOP,
                                               sb::PieceType::QUEEN);
    const sb::Bitboard rooks = b.pieces(sb::PieceType::ROOK,
                                             sb::PieceType::QUEEN);
    sb::Bitboard attackers =
        (sb::attacks::pawn(sb::Color::BLACK, to) &
             b.pieces(sb::PieceType::PAWN, sb::Color::WHITE)) |
        (sb::attacks::pawn(sb::Color::WHITE, to) &
             b.pieces(sb::PieceType::PAWN, sb::Color::BLACK)) |
        (sb::attacks::knight(to) & knights) |
        (sb::attacks::bishop(to, occupied) & bishops) |
        (sb::attacks::rook(to, occupied) & rooks) |
        (sb::attacks::king(to) & b.pieces(sb::PieceType::KING));
    attackers &= occupied;

    while (true) {
        const sb::Bitboard side_attackers = attackers & b.us(side);
        if (side_attackers==0) break;

        sb::PieceType attacker_type = sb::NO_PIECE;
        sb::Square attacker_square = -1;
        for (int p = 0; p <= 5; ++p) {
            const auto candidate = sb::PieceType(static_cast<int>(p));
            const sb::Bitboard candidates = side_attackers & b.pieces(candidate);
            if (!candidates==0) {
                attacker_type = candidate;
                attacker_square = static_cast<sb::Square>(__builtin_ctzll(candidates));
                break;
            }
        }
        if (attacker_type == sb::NO_PIECE) break;

        occupied ^= sb::bit(attacker_square);

        // Any removed blocker can uncover either diagonal or orthogonal rays.
        attackers |= sb::attacks::bishop(to, occupied) & bishops;
        attackers |= sb::attacks::rook(to, occupied) & rooks;
        attackers &= occupied;

        side = ~side;
        swap = SEE_VALUE[static_cast<int>(attacker_type)] - swap;
        if (swap < (side == us ? 1 : 0)) break;
    }

    return side != us;
}

/*
 * After a candidate move, inspect the opponent's legal captures. If one can
 * take one of our pieces without losing the exchange, treat that piece as
 * hanging. This is used as a root-move safety check, not at every search node.
 */
int free_piece_hanging_penalty(sb::Position b) {
    sb::MoveList replies;
    sb::generate_legal(b, replies);

    int largest_hanging_piece = 0;
    for (const auto& reply : replies) {
        if (!b.is_capture(reply) || reply.typeOf() == sb::Move::ENPASSANT)
            continue;

        const sb::PieceView victim = b.at(reply.to);
        if (victim == sb::EMPTY || victim.color() == b.sideToMove())
            continue;

        bool can_capture_safely = see_ge(b, reply, 0);

        // SEE's bitboard swap-off is intentionally approximate. In
        // particular, king captures need a legal-move check: a king can
        // sometimes take a checking queen outright, and that must never be
        // treated as a harmless exchange.
        const sb::PieceView attacker = b.at(reply.from);
        if (attacker != sb::EMPTY &&
            attacker.type() == sb::PieceType::KING) {
            sb::Position after_capture = b;
            sb::StateInfo capture_state; after_capture.make_move(reply.from,reply.to,reply.promotion,capture_state,reply.ep,reply.castle);
            sb::MoveList recaptures;
            sb::generate_legal(after_capture, recaptures);
            can_capture_safely = false;
            for (const auto& recapture : recaptures) {
                if (recapture.to == reply.to && after_capture.is_capture(recapture)) {
                    can_capture_safely = true;
                    break;
                }
            }
        }

        if (can_capture_safely) {
            const int value = VALUES[static_cast<int>(victim.type())];
            largest_hanging_piece = std::max(largest_hanging_piece, value);
        }
    }

    // The normal search already sees tactical replies. A partial extra
    // penalty makes the root prefer safer moves without double-counting fully.
    return largest_hanging_piece * 3 / 4;
}

std::uint64_t polyglot_hash(const sb::Position& b) {
    std::uint64_t key=0;
    for(int sq=0;sq<64;++sq) {
        const sb::PieceView p=b.at(sb::Square(sq));
        if(p==sb::EMPTY) continue;
        const int type=static_cast<int>(p.type());
        const int color=p.color()==sb::Color::WHITE?0:1;
        key^=POLYGLOT_RANDOM[64*(type*2+color)+sq];
    }
    const auto rights=b.castlingRights();
    using Side=int;
    if(rights.has(sb::Color::WHITE,0)) key^=POLYGLOT_RANDOM[768];
    if(rights.has(sb::Color::WHITE,1)) key^=POLYGLOT_RANDOM[769];
    if(rights.has(sb::Color::BLACK,0)) key^=POLYGLOT_RANDOM[770];
    if(rights.has(sb::Color::BLACK,1)) key^=POLYGLOT_RANDOM[771];
    const int ep=b.enpassantSq().index();
    if(ep>=0&&ep<64) {
        const int rank=ep/8+(b.sideToMove()==sb::Color::WHITE?-1:1);
        bool can_capture=false;
        for(int df:{-1,1}) {
            const int file=ep%8+df;
            if(file<0||file>7||rank<0||rank>7) continue;
            const auto p=b.at(sb::Square(file+rank*8));
            if(p!=sb::EMPTY&&p.type()==sb::PieceType::PAWN&&p.color()==b.sideToMove()) {
                can_capture=true; break;
            }
        }
        if(can_capture) key^=POLYGLOT_RANDOM[772+ep%8];
    }
    if(b.sideToMove()==sb::Color::WHITE) key^=POLYGLOT_RANDOM[780];
    return key;
}
std::uint16_t read_be16(const unsigned char* p) {
    return static_cast<std::uint16_t>((static_cast<unsigned>(p[0])<<8)|p[1]);
}
std::uint64_t read_be64(const unsigned char* p) {
    std::uint64_t v=0; for(int i=0;i<8;++i) v=(v<<8)|p[i]; return v;
}
bool load_book(const std::string& path) {
    // A missing, malformed, or unreasonably large book must never prevent
    // the engine from starting. Keep the old book only on a successful load.
    std::ifstream f(path, std::ios::binary);
    if (!f) return false;

    f.seekg(0, std::ios::end);
    const std::streamoff n = f.tellg();
    constexpr std::streamoff ENTRY_BYTES = 16;
    constexpr std::streamoff MAX_BOOK_BYTES = 1024LL * 1024 * 1024;
    if (n < ENTRY_BYTES || n % ENTRY_BYTES != 0 || n > MAX_BOOK_BYTES)
        return false;

    f.seekg(0, std::ios::beg);
    std::vector<unsigned char> data(static_cast<std::size_t>(n));
    if (!f.read(reinterpret_cast<char*>(data.data()), static_cast<std::streamsize>(n)))
        return false;

    std::vector<PolyglotEntry> entries;
    entries.reserve(data.size() / ENTRY_BYTES);
    bool has_weighted_entry = false;
    for (std::size_t i = 0; i < data.size(); i += ENTRY_BYTES) {
        const auto weight = read_be16(data.data() + i + 10);
        has_weighted_entry |= weight != 0;
        entries.push_back({
            read_be64(data.data() + i),
            read_be16(data.data() + i + 8),
            weight
        });
    }
    if (!has_weighted_entry) return false;

    std::stable_sort(entries.begin(), entries.end(),
        [](const auto& a, const auto& b) { return a.key < b.key; });
    opening_book.swap(entries);
    return true;
}
bool decode_book_move(std::uint16_t raw,const sb::MoveList& legal,sb::Move& out) {
    const int to=raw&63, from=(raw>>6)&63, promo=(raw>>12)&7;
    for(const auto& m:legal) {
        if(m.from!=from) continue;
        const int actual=m.to;
        if(m.typeOf()==sb::Move::CASTLING) {
            const int rook_sq=(from/8)*8+(to%8==7?7:0);
            if(to!=actual&&to!=rook_sq) continue;
        } else if(actual!=to) continue;
        const int expected = m.typeOf() == sb::Move::PROMOTION
            ? static_cast<int>(m.promotionType()) : 0;
        if(expected!=promo) continue;
        out=m; return true;
    }
    return false;
}
bool choose_book_move(const sb::Position& b,const sb::MoveList& legal,sb::Move& out) {
    if(opening_book.empty()) return false;
    const auto key=polyglot_hash(b);
    const auto it0=std::lower_bound(opening_book.begin(),opening_book.end(),key,
        [](const PolyglotEntry&e,std::uint64_t k){return e.key<k;});
    std::vector<std::pair<sb::Move,std::uint64_t>> options;
    std::uint64_t total=0;
    for(auto it=it0;it!=opening_book.end()&&it->key==key;++it) {
        sb::Move m{sb::Move::NO_MOVE};
        if(!decode_book_move(it->move,legal,m)) continue;
        if(it->weight==0) continue; // Polyglot weight zero marks a disabled entry.
        const std::uint64_t w=it->weight;
        options.emplace_back(m,w); total+=w;
    }
    if(options.empty()||!total) return false;
    std::uniform_int_distribution<std::uint64_t> pick(1,total);
    auto n=pick(book_rng);
    for(const auto& o:options) { if(n<=o.second){out=o.first;return true;} n-=o.second; }
    out=options.back().first; return true;
}

inline std::size_t continuation_index(const sb::Move& previous,
                                      const sb::Move& previous2,
                                      const sb::Move& current) {
    std::uint64_t x = static_cast<std::uint64_t>(previous.from + 1) |
        (static_cast<std::uint64_t>(previous.to + 1) << 7) |
        (static_cast<std::uint64_t>(current.from + 1) << 14) |
        (static_cast<std::uint64_t>(current.to + 1) << 21);
    x ^= static_cast<std::uint64_t>(previous2.from + 1) << 28;
    x ^= static_cast<std::uint64_t>(previous2.to + 1) << 35;
    x ^= x >> 30; x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27; x *= 0x94d049bb133111ebULL; x ^= x >> 31;
    return static_cast<std::size_t>(x) & (CONTINUATION_HISTORY_SIZE - 1);
}
inline int move_order_score(const sb::Position& b, const sb::Move& move,
                            int ply, const sb::Move& tt_move, bool has_tt_move) {
    // The TT move is always first. Promotions are next, including capture
    // promotions, so valuable promotions cannot be buried in capture ordering.
    if (has_tt_move && move == tt_move) return 300000;

    const int from = move.from;
    const int to = move.to;
    const int side = b.sideToMove() == sb::Color::WHITE ? 0 : 1;
    if (is_promotion(move)) {
        const int promoted = VALUES[static_cast<int>(move.promotionType())];
        int capture_bonus = 0;
        if (b.is_capture(move) && move.typeOf() != sb::Move::ENPASSANT) {
            const sb::PieceView victim = b.at(move.to);
            const sb::PieceView attacker = b.at(move.from);
            const int victim_value = victim == sb::EMPTY ? 100 : VALUES[static_cast<int>(victim.type())];
            const int attacker_value = attacker == sb::EMPTY ? 100 : VALUES[static_cast<int>(attacker.type())];
            capture_bonus = victim_value * 16 - attacker_value;
        }
        return 200000 + promoted * 16 + capture_bonus;
    }
    if (b.is_capture(move)) {
        int victim = 100;
        const sb::PieceView captured = move.typeOf() == sb::Move::ENPASSANT
            ? sb::PieceView(sb::EMPTY) : b.at(move.to);
        if (captured != sb::EMPTY)
            victim = VALUES[static_cast<int>(captured.type())];
        const sb::PieceView attacker = b.at(move.from);
        const int attacker_value = attacker == sb::EMPTY
            ? 100 : VALUES[static_cast<int>(attacker.type())];
        const int mvv_lva = victim * 16 - attacker_value;
        int capture_bonus = 0;
        if (attacker != sb::EMPTY && ply >= 0 && ply < MAX_PLY) {
            sb::PieceType victim_type = sb::PieceType::PAWN;
            if (move.typeOf() != sb::Move::ENPASSANT && captured != sb::EMPTY)
                victim_type = captured.type();
            capture_bonus = capture_history[side][static_cast<int>(attacker.type())]
                [static_cast<int>(victim_type)][to];
        }
        return (see_ge(b, move, 0) ? 100000 : -100000) + mvv_lva + capture_bonus;
    }
    if (is_promotion(move))
        return 19000 + VALUES[static_cast<int>(move.promotionType())];

    if (!use_history_heuristics) return 0;
    if (ply >= 0 && ply < MAX_PLY) {
        if (move == killer_moves[ply][0]) return 18000 + history_scores[side][from][to] / 8;
        if (move == killer_moves[ply][1]) return 17000 + history_scores[side][from][to] / 8;
    }
    if (ply > 0 && ply <= MAX_PLY) {
        const sb::Move& previous = previous_moves[ply - 1];
        // NO_MOVE has no valid from()/to() squares. Check it before indexing
        // the countermove table (especially important at the first root ply).
        if (previous != sb::Move::NO_MOVE) {
            const sb::Move& counter = counter_moves[previous.from]
                                                       [previous.to];
            if (move == counter) return 16000 + history_scores[side][from][to] / 8;
        }
    }
    int score = history_scores[side][from][to];
    if (ply > 0 && ply < MAX_PLY) {
        const sb::Move& previous = previous_moves[ply - 1];
        if (previous != sb::Move::NO_MOVE) {
            const sb::Move no_previous = sb::Move::NO_MOVE;
            score += continuation_history_1[side][continuation_index(previous, no_previous, move)];
            if (ply > 1) {
                const sb::Move& previous2 = previous_moves[ply - 2];
                if (previous2 != sb::Move::NO_MOVE)
                    score += continuation_history_2[side][continuation_index(previous, previous2, move)];
            }
        }
    }
    return score;
}
// Select only the next best move instead of sorting the entire list.
// Alpha-beta often cuts off early, so this avoids ordering moves that are never searched.
inline void order_next_move(sb::MoveList& moves, sb::MoveList::size_type first,
                            const sb::Position& b, int ply,
                            const sb::Move& tt_move, bool has_tt_move,
                            std::array<int, 256>& cached_scores,
                            std::array<bool, 256>& score_ready) {
    if (!use_move_ordering || first >= moves.size()) return;
    // Score each move at most once per node. In particular, SEE can be costly;
    // recomputing it for every selection pass made ordering quadratic in work.
    auto score_at = [&](sb::MoveList::size_type i) {
        if (!score_ready[i]) {
            cached_scores[i] = move_order_score(b, moves[i], ply, tt_move, has_tt_move);
            score_ready[i] = true;
        }
        return cached_scores[i];
    };
    sb::MoveList::size_type best = first;
    int best_score = score_at(first);
    for (sb::MoveList::size_type i = first + 1; i < moves.size(); ++i) {
        const int score = score_at(i);
        if (score > best_score) {
            best = i;
            best_score = score;
        }
    }
    if (best != first) {
        std::iter_swap(moves.begin() + first, moves.begin() + best);
        std::swap(cached_scores[first], cached_scores[best]);
        std::swap(score_ready[first], score_ready[best]);
    }
}

inline void update_history_value(std::int16_t& value, int bonus) {
    bonus = std::clamp(bonus, -2048, 2048);
    const int current = value;
    value = static_cast<std::int16_t>(std::clamp(current + bonus - current * std::abs(bonus) / 16384,
                                                -16384, 16384));
}
inline void update_continuation_history(const sb::Position& b, const sb::Move& move,
                                        int ply, int bonus) {
    if (ply <= 0 || ply >= MAX_PLY) return;
    const int side = b.sideToMove() == sb::Color::WHITE ? 0 : 1;
    const sb::Move& previous = previous_moves[ply - 1];
    if (previous == sb::Move::NO_MOVE) return;
    const sb::Move no_previous = sb::Move::NO_MOVE;
    update_history_value(continuation_history_1[side][continuation_index(previous, no_previous, move)], bonus);
    if (ply > 1) {
        const sb::Move& previous2 = previous_moves[ply - 2];
        if (previous2 != sb::Move::NO_MOVE)
            update_history_value(continuation_history_2[side][continuation_index(previous, previous2, move)], bonus);
    }
}
inline void update_capture_history(const sb::Position& b, const sb::Move& move, int bonus) {
    if (!b.is_capture(move) || move.from < 0 || move.to < 0) return;
    const sb::PieceView attacker = b.at(move.from);
    if (attacker == sb::EMPTY) return;
    sb::PieceType victim = sb::PieceType::PAWN;
    if (move.typeOf() != sb::Move::ENPASSANT) {
        const sb::PieceView captured = b.at(move.to);
        if (captured == sb::EMPTY) return;
        victim = captured.type();
    }
    const int side = b.sideToMove() == sb::Color::WHITE ? 0 : 1;
    update_history_value(capture_history[side][static_cast<int>(attacker.type())]
                         [static_cast<int>(victim)][move.to], bonus);
}
inline void update_quiet_history(const sb::Position& b, const sb::Move& move,
                                int bonus) {
    if (!use_history_heuristics || b.is_capture(move) || is_promotion(move)) return;
    const int side = b.sideToMove() == sb::Color::WHITE ? 0 : 1;
    const int from = move.from, to = move.to;
    int& score = history_scores[side][from][to];
    // Gravity update keeps history bounded without abrupt saturation.
    score += bonus - score * std::abs(bonus) / 16384;
    score = std::clamp(score, -16384, 16384);
}
inline void record_quiet_cutoff(const sb::Position& b, const sb::Move& move, int ply, int depth) {
    if (!use_history_heuristics || ply < 0 || ply >= MAX_PLY || b.is_capture(move) || is_promotion(move)) return;
    if (killer_moves[ply][0] != move) {
        killer_moves[ply][1] = killer_moves[ply][0];
        killer_moves[ply][0] = move;
    }
    if (ply > 0) {
        const sb::Move& previous = previous_moves[ply - 1];
        if (previous != sb::Move::NO_MOVE)
            counter_moves[previous.from][previous.to] = move;
    }
    // Exact depth-squared bonus, with a gravity update to keep scores bounded.
    update_quiet_history(b, move, depth * depth);
    update_continuation_history(b, move, ply, depth * depth);
}
inline void age_history() {
    if (!use_history_heuristics) return;
    // Retain useful information but gradually forget stale move preferences
    // once per root search, not once per iterative-deepening iteration.
    for (auto& side : history_scores)
        for (auto& from : side)
            for (int& score : from)
                score = score * 7 / 8;
    for (auto& side : continuation_history_1)
        for (auto& score : side) score = static_cast<std::int16_t>(score * 7 / 8);
    for (auto& side : continuation_history_2)
        for (auto& score : side) score = static_cast<std::int16_t>(score * 7 / 8);
    for (auto& side : capture_history)
        for (auto& attacker : side)
            for (auto& victim : attacker)
                for (auto& score : victim)
                    score = static_cast<std::int16_t>(score * 7 / 8);
}
std::size_t hash_mb = 64;
void resize_hash(std::size_t mb) {
    hash_mb = std::clamp<std::size_t>(mb, 1, 1024);
    const std::size_t requested = (hash_mb * 1024ULL * 1024ULL) / sizeof(shadowbot::tt::Slot);
    std::size_t count = 1;
    while ((count << 1) <= requested) count <<= 1;
    transposition_table.resize(count);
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
inline bool tt_probe(std::uint64_t key, TTEntry& out) {
    return use_transposition_table && transposition_table.probe(key, out);
}
void tt_store(std::uint64_t key, int depth, int score, int ply, std::uint8_t flag, sb::Move move) {
    if (!use_transposition_table) return;
    const auto packed = static_cast<std::uint32_t>(PackedMove(move).value & 0x00ffffffu);
    transposition_table.store(key,
        static_cast<std::int16_t>(std::clamp(score_to_tt(score, ply), -32767, 32767)),
        static_cast<std::uint8_t>(std::clamp(depth, 0, 255)), flag, packed);
}
std::vector<std::uint64_t> hash_history;
inline thread_local std::array<sb::StateInfo, MAX_PLY + 8> native_move_states{};
inline thread_local int native_move_top = 0;
inline void make_move(sb::Position& b, sb::Move move) {
    if (native_move_top >= static_cast<int>(native_move_states.size()) - 1) return;
    const int parent = native_move_top;
    auto& state = native_move_states[parent];
    const bool use_nnue = nnue_network.loaded && nnue_network.format == nnue::Network::Format::Bucketed2;
    if (use_nnue) {
        nnue_acc_stack[parent + 1] = nnue_acc_stack[parent];
        const auto delta = nnue::prepare_move(b, move);
        if (!b.make_move(move.from, move.to, move.promotion, state, move.ep, move.castle)) return;
        ++native_move_top;
        nnue::apply_move(nnue_network, b, move, delta, nnue_acc_stack[native_move_top]);
    } else {
        if (!b.make_move(move.from, move.to, move.promotion, state, move.ep, move.castle)) return;
        ++native_move_top;
    }
    hash_history.push_back(b.key);
}
inline void unmake_move(sb::Position& b, sb::Move) {
    if (native_move_top <= 0) return;
    if (!hash_history.empty()) hash_history.pop_back();
    b.unmake_move(native_move_states[--native_move_top]);
}
bool is_repetition(const sb::Position& b) {
    if (hash_history.size() < 3) return false;
    const std::uint64_t key = b.key;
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

int evaluate(const sb::Position& b) {
    // All terms are accumulated from White's point of view, then converted
    // to side-to-move perspective for the negamax search.
    int score = 0;
    int pawn_structure_score = 0;
    int king_safety_score = 0;
    int knight_outpost_score = 0;
    int pawn_files[2][8]{};
    int bishops[2]{};
    int non_pawn_material = 0;
    int king_square[2] = {-1, -1};

    for (int i = 0; i < 64; ++i) {
        const sb::PieceView p = b.at(sb::Square(i));
        if (p == sb::EMPTY) continue;
        const int type = static_cast<int>(p.type());
        if (type < 0 || type > 5) continue;
        const int side = p.color() == sb::Color::WHITE ? 0 : 1;
        const int sign = side == 0 ? 1 : -1;
        const sb::Square square(i);
        const int file = i % 8;
        const int rank = i / 8;
        const int rr = side == 0 ? rank : 7 - rank;
        const int center = 6 - std::abs(3 - file) - std::abs(3 - rank);
        int value = VALUES[type];

        if (type == 0) {
            ++pawn_files[side][file];
            value += rr * 7;
            // Pawns are more useful when they support the centre.
            if (file >= 2 && file <= 5) value += 5;
        } else if (type == 1) {
            value += center * 5;
            non_pawn_material += VALUES[type];
        } else if (type == 2) {
            value += center * 3;
            ++bishops[side];
            non_pawn_material += VALUES[type];
        } else if (type == 3) {
            non_pawn_material += VALUES[type];
            if (rr == 6) value += 18; // Rook on the seventh rank.
        } else if (type == 4) {
            non_pawn_material += VALUES[type];
            value += center;
        } else {
            king_square[side] = i;
        }

        score += sign * value;

        // Reward durable knight outposts: advanced squares protected by a
        // friendly pawn and not challengeable by an enemy pawn.
        if (type == 1 && rr >= 3 && rr <= 5) {
            const sb::Color own = p.color();
            const sb::Color enemy = ~own;
            const bool pawn_supported =
                !((sb::attacks::pawn(~own, square) &
                  b.pieces(sb::PieceType::PAWN, own)))!=0;
            const bool pawn_challenge =
                !((sb::attacks::pawn(~enemy, square) &
                  b.pieces(sb::PieceType::PAWN, enemy)))!=0;
            if (pawn_supported && !pawn_challenge)
                knight_outpost_score += sign * 18;
        }
    }

    // Cache the expensive pawn-only term by the two pawn bitboards.
    const std::uint64_t pkey = pawn_hash(b);
    const std::size_t pindex = static_cast<std::size_t>(pkey) & (PAWN_CACHE_SIZE - 1);
    const PawnCacheEntry& cached_pawns = pawn_structure_cache[pindex];
    if (cached_pawns.valid && cached_pawns.key == pkey) {
        pawn_structure_score = cached_pawns.score;
    } else {
        for (int side = 0; side < 2; ++side) {
            const int sign = side == 0 ? 1 : -1;
            for (int file = 0; file < 8; ++file) {
                if (pawn_files[side][file] > 1)
                    pawn_structure_score -= sign * 12 * (pawn_files[side][file] - 1);
            }
            for (int i = 0; i < 64; ++i) {
                const sb::PieceView p = b.at(sb::Square(i));
                if (p == sb::EMPTY || static_cast<int>(p.type()) != 0)
                    continue;
                if ((p.color() == sb::Color::WHITE ? 0 : 1) != side) continue;
                const int file = i % 8, rank = i / 8;
                const int rr = side == 0 ? rank : 7 - rank;
                const bool left_neighbor = file > 0 && pawn_files[side][file - 1] > 0;
                const bool right_neighbor = file < 7 && pawn_files[side][file + 1] > 0;
                if (!left_neighbor && !right_neighbor) pawn_structure_score -= sign * 10;
    
                bool passed = true;
                for (int enemy_file = std::max(0, file - 1);
                     enemy_file <= std::min(7, file + 1) && passed; ++enemy_file) {
                    for (int enemy_rank = 0; enemy_rank < 8; ++enemy_rank) {
                        const sb::PieceView enemy = b.at(sb::Square(enemy_file + enemy_rank * 8));
                        if (enemy != sb::EMPTY &&
                            static_cast<int>(enemy.type()) == 0 &&
                            (enemy.color() == sb::Color::WHITE ? 0 : 1) != side) {
                            const int enemy_rr = side == 0 ? enemy_rank : 7 - enemy_rank;
                            if (enemy_rr > rr) { passed = false; break; }
                        }
                    }
                }
                if (passed) {
                    // UPDATED: Passed pawns gain extra value when supported or
                    // connected, while a physically blocked passer is discounted.
                    int passer_bonus = 12 + rr * rr * 3;
                    const sb::Color own = side == 0 ? sb::Color::WHITE : sb::Color::BLACK;
                    const sb::Color enemy = ~own;
                    const sb::Square pawn_square(i);
                    const bool protected_pawn =
                        !((sb::attacks::pawn(~own, pawn_square) &
                          b.pieces(sb::PieceType::PAWN, own)))!=0;
                    if (protected_pawn) passer_bonus += 10;
                    bool connected = false;
                    for (int df = -1; df <= 1; df += 2) {
                        const int adjacent_file = file + df;
                        if (adjacent_file < 0 || adjacent_file > 7) continue;
                        for (int dr = -1; dr <= 1; ++dr) {
                            const int adjacent_rank = rank + dr;
                            if (adjacent_rank < 0 || adjacent_rank > 7) continue;
                            const sb::PieceView neighbor =
                                b.at(sb::Square(adjacent_file + adjacent_rank * 8));
                            if (neighbor != sb::EMPTY &&
                                neighbor.type() == sb::PieceType::PAWN &&
                                neighbor.color() == own) connected = true;
                        }
                    }
                    if (connected) passer_bonus += 12;
                    const int next_rank = rank + (side == 0 ? 1 : -1);
                    if (next_rank >= 0 && next_rank < 8) {
                        const sb::PieceView blocker = b.at(sb::Square(file + next_rank * 8));
                        if (blocker != sb::EMPTY && blocker.color() == enemy)
                            passer_bonus = std::max(0, passer_bonus - 15);
                    }
                    pawn_structure_score += sign * passer_bonus;
                }
            }
        }
    
    
        pawn_structure_cache[pindex] = {pkey,
            static_cast<std::int16_t>(std::clamp(pawn_structure_score, -32768, 32767)), true};
    }

    // Bishop pair and rooks on open or semi-open files.
    for (int side = 0; side < 2; ++side) {
        const int sign = side == 0 ? 1 : -1;
        if (bishops[side] >= 2) score += sign * 28;
        for (int i = 0; i < 64; ++i) {
            const sb::PieceView p = b.at(sb::Square(i));
            if (p == sb::EMPTY || static_cast<int>(p.type()) != 3) continue;
            if ((p.color() == sb::Color::WHITE ? 0 : 1) != side) continue;
            const int file = i % 8;
            bool friendly_pawn = false, enemy_pawn = false;
            for (int rank = 0; rank < 8; ++rank) {
                const sb::PieceView q = b.at(sb::Square(file + rank * 8));
                if (q == sb::EMPTY || static_cast<int>(q.type()) != 0) continue;
                if ((q.color() == sb::Color::WHITE ? 0 : 1) == side)
                    friendly_pawn = true;
                else enemy_pawn = true;
            }
            if (!friendly_pawn && !enemy_pawn) score += sign * 18;
            else if (!friendly_pawn) score += sign * 10;
        }
    }

    // Keep the king sheltered while major material remains; centralize it
    // when the position has entered a simplified endgame.
    // UPDATED: Taper king shelter into king centralization continuously.
    // non_pawn_material is summed for both sides; the initial position is
    // approximately 6400 centipawns of non-pawn material.
    int king_middlegame_score = 0;
    int king_endgame_score = 0;
    for (int side = 0; side < 2; ++side) {
        if (king_square[side] < 0) continue;
        const int sign = side == 0 ? 1 : -1;
        const int file = king_square[side] % 8;
        const int rank = king_square[side] / 8;
        const int center = 6 - std::abs(3 - file) - std::abs(3 - rank);
        king_endgame_score += sign * center * 8;
        const int home_rank = side == 0 ? 0 : 7;
        const int distance = std::abs(rank - home_rank);
        king_middlegame_score -= sign * distance * 9;
        const int shield_rank = side == 0 ? rank + 1 : rank - 1;
        if (shield_rank >= 0 && shield_rank < 8) {
            for (int df = -1; df <= 1; ++df) {
                const int sf = file + df;
                if (sf < 0 || sf > 7) continue;
                const sb::PieceView shield = b.at(sb::Square(sf + shield_rank * 8));
                if (shield != sb::EMPTY &&
                    static_cast<int>(shield.type()) == 0 &&
                    (shield.color() == sb::Color::WHITE ? 0 : 1) == side)
                    king_middlegame_score += sign * 8;
            }
        }
    }
    constexpr int MAX_PHASE = 6400;
    const int phase = std::clamp(non_pawn_material, 0, MAX_PHASE);
    king_safety_score =
        (king_middlegame_score * phase +
         king_endgame_score * (MAX_PHASE - phase)) / MAX_PHASE;

    // Mobility counts safe pseudo-legal destinations for non-pawn pieces.
    // It is a separate tunable term for offline teacher fitting.
    int mobility[2]{};
    for (int i = 0; i < 64; ++i) {
        const sb::Square square(i);
        const sb::PieceView piece = b.at(square);
        if (piece == sb::EMPTY) continue;
        const int type = static_cast<int>(piece.type());
        if (type < 1 || type > 4) continue;
        std::uint64_t mask = 0;
        if (type == 1) mask = sb::attacks::knight(square);
        else if (type == 2) mask = sb::attacks::bishop(square, b.occ());
        else if (type == 3) mask = sb::attacks::rook(square, b.occ());
        else mask = sb::attacks::bishop(square, b.occ()) |
                    sb::attacks::rook(square, b.occ());
        mask &= ~b.us(piece.color());
        const int side = piece.color() == sb::Color::WHITE ? 0 : 1;
        mobility[side] += __builtin_popcountll(mask);
    }
    const int mobility_score = mobility[0] - mobility[1];
    score += pawn_structure_score * eval_weights.pawn_structure / 1000;
    score += king_safety_score * eval_weights.king_safety / 1000;
    score += mobility_score * eval_weights.mobility;
    score += knight_outpost_score * eval_weights.knight_outpost / 1000;
    if (nnue_network.loaded) return nnue::evaluate(nnue_network, b, &nnue_acc_stack[std::clamp(native_move_top, 0, MAX_PLY + 7)]) * eval_weights.nnue / 1000;
    return b.sideToMove() == sb::Color::WHITE ? score : -score;
}

void set_eval_weights_file(const std::string& path) {
    if (path.empty() || path == "<empty>") {
        eval_weights = EvalWeights{};
        std::cout << "info string evaluation weights reset to defaults\n";
        return;
    }
    std::ifstream file(path);
    if (!file) {
        std::cout << "info string evaluation weights file could not be opened: " << path << "\n";
        return;
    }
    const std::string json((std::istreambuf_iterator<char>(file)),
                           std::istreambuf_iterator<char>());
    auto read_weight = [&](const char* key, int current) {
        const std::string token = std::string("\"") + key + "\"";
        const auto key_pos = json.find(token);
        if (key_pos == std::string::npos) return current;
        const auto colon = json.find(':', key_pos + token.size());
        if (colon == std::string::npos) return current;
        try { return std::stoi(json.substr(colon + 1)); }
        catch (...) { return current; }
    };
    EvalWeights loaded;
    loaded.pawn_structure = std::clamp(read_weight("pawn_structure", loaded.pawn_structure), 500, 1500);
    loaded.king_safety = std::clamp(read_weight("king_safety", loaded.king_safety), 500, 1500);
    loaded.mobility = std::clamp(read_weight("mobility", loaded.mobility), -5, 5);
    loaded.knight_outpost = std::clamp(read_weight("knight_outpost", loaded.knight_outpost), 500, 1500);
    loaded.nnue = std::clamp(read_weight("nnue", loaded.nnue), 500, 1500);
    eval_weights = loaded;
    std::cout << "info string evaluation weights loaded: pawn="
              << loaded.pawn_structure << " king=" << loaded.king_safety
              << " mobility=" << loaded.mobility
              << " outpost=" << loaded.knight_outpost << " nnue=" << loaded.nnue << "\n";
}

inline bool time_up(bool force_check=false) {
    if(!use_deadline||stopped) return stopped;
    if((force_check||(nodes&1023ULL)==0)&&std::chrono::steady_clock::now()>=hard_deadline)
        stopped=true;
    return stopped;
}

int quiescence(sb::Position& b, int alpha, int beta, int ply) {
    ++nodes;
    total_nodes.fetch_add(1, std::memory_order_relaxed);
    if (b.halfMoveClock() >= 100 || sb::insufficient_material(b) || is_repetition(b)) return draw_score(b);
    if (time_up()) return evaluate(b);
    int tb_score=0;
    if (probe_syzygy_wdl(b,0,ply,tb_score)) return tb_score;
    const bool in_check = b.in_check(b.side);
    // UPDATED: A checked side has no stand-pat option. Avoid running the
    // relatively expensive static evaluator at every quiescence check node.
    const int stand_pat = in_check ? -INF : evaluate(b);
    if (ply >= MAX_PLY) return in_check ? evaluate(b) : stand_pat;
    if (!in_check) {
        if (stand_pat >= beta) return stand_pat;
        if (stand_pat > alpha) alpha = stand_pat;
    }

    sb::MoveList moves;
    if (in_check) sb::generate_legal(b, moves);
    else sb::generate_captures(b, moves);
    if (in_check && moves.empty()) return -MATE + ply;
    // UPDATED: Keep quiescence lean. Full quiet-history/SEE ordering at every
    // q-node costs more than it saves; the main search already orders captures
    // with MVV-LVA + SEE. Preserve generator order here and avoid duplicate SEE.
    for (const auto& move : moves) {
        if (use_quiescence_see && !in_check && b.is_capture(move) && !see_ge(b, move, 0))
            continue;

        // Delta pruning: a capture that cannot possibly raise alpha even
        // after taking its victim is not worth a quiescence continuation.
        // Promotions, en-passant and check evasions are always retained.
        if (use_quiescence_delta_pruning && !in_check && !is_promotion(move) &&
            move.typeOf() != sb::Move::ENPASSANT) {
            const sb::PieceView victim = b.at(move.to);
            const int gain = victim == sb::EMPTY
                ? 0 : VALUES[static_cast<int>(victim.type())];
            if (stand_pat + gain + 180 < alpha)
                continue;
        }

        make_move(b, move);
        const int score = -quiescence(b, -beta, -alpha, ply + 1);
        unmake_move(b, move);
        if (stopped) return alpha;
        if (score >= beta) return score;
        if (score > alpha) alpha = score;
    }
    return alpha;
}

int search(sb::Position& b, int depth, int alpha, int beta, int ply, bool pv_node,
           sb::Move excluded_move = sb::Move::NO_MOVE) {
    ++nodes;
    if (time_up()) return evaluate(b);
    if (b.halfMoveClock() >= 100 || sb::insufficient_material(b) || is_repetition(b)) return draw_score(b);
    int tb_score=0;
    if (probe_syzygy_wdl(b,depth,ply,tb_score)) return tb_score;
    if (ply >= MAX_PLY) return evaluate(b);

    // Mate-distance pruning: a side cannot possibly be mated sooner than
    // the current ply, nor deliver mate beyond the remaining search distance.
    // Tightening the window here avoids searching impossible mate scores.
    alpha = std::max(alpha, -MATE + ply);
    beta = std::min(beta, MATE - ply - 1);
    if (alpha >= beta) return alpha;

    const int alpha_original = alpha;
    const std::uint64_t key = b.hash();
    TTEntry entry{};
    const bool tt_hit = tt_probe(key, entry);
    sb::Move tt_move{};
    if (tt_hit) {
        tt_move = static_cast<sb::Move>(PackedMove{entry.move});
        if (excluded_move == sb::Move::NO_MOVE && !pv_node && entry.depth >= depth) {
            const int tt_score = score_from_tt(entry.score, ply);
            if (entry.flag == TT_EXACT ||
                (entry.flag == TT_ALPHA && tt_score <= alpha) ||
                (entry.flag == TT_BETA && tt_score >= beta))
                return tt_score;
        }
    }
    const bool in_check = b.in_check(b.side);
    if (in_check && depth > 0) ++depth;
    if (depth <= 0) return quiescence(b, alpha, beta, ply);

    // Static evaluation is reused by pruning and move ordering.
    const int raw_static_eval = evaluate(b);
    const int static_eval = raw_static_eval + correction_for(b);
    const bool improving = ply >= 2 && static_eval_valid[ply - 2] &&
                           static_eval > static_eval_history[ply - 2];
    if (ply < MAX_PLY) {
        static_eval_history[ply] = static_eval;
        static_eval_valid[ply] = true;
    }
    const bool cut_node = !pv_node && (beta - alpha == 1);
    // UPDATED: Shallow razoring, verified by quiescence before returning.
    if (use_razoring && !pv_node && !in_check && depth <= 2 && static_eval + 180 * depth <= alpha) {
        ++razoring_attempts;
        const int razor_score = quiescence(b, alpha - 1, alpha, ply);
        if (stopped) return 0;
        if (razor_score <= alpha) { ++razoring_cutoffs; return razor_score; }
    }

    // Null-move pruning: give the opponent a free tempo. A fail-high is a
    // lower bound, so it is safe only at non-PV nodes with material to move.
    // Disable in check, near the horizon, and in pawn-only/minor-poor endings
    // where zugzwang is common. Verify deep cutoffs to reduce zugzwang risk.
    // Only scan the board for non-pawn material when null-move pruning
    // could actually fire. This avoids a full 64-square pass at most nodes.
    if (use_null_move_pruning && !pv_node && !in_check && depth >= 3 && static_eval >= beta) {
        int non_pawn_material = 0;
        for (int sq = 0; sq < 64; ++sq) {
            const sb::PieceView piece = b.at(sb::Square(sq));
            if (piece == sb::EMPTY || piece.type() == sb::PieceType::PAWN ||
                piece.type() == sb::PieceType::KING) continue;
            non_pawn_material += VALUES[static_cast<int>(piece.type())];
        }
        // Require meaningful non-pawn material: a lone minor piece can still
        // produce zugzwang, especially when pawns are locked. Keep NMP out of
        // those endings instead of treating every non-pawn piece as sufficient.
        if (non_pawn_material >= 2 * VALUES[2]) {
            const int reduction = std::min(5, 2 + depth / 4);
            b.make_null_move();
            const int null_score = -search(b, depth - 1 - reduction,
                                           -beta, -beta + 1, ply + 1, false);
            b.unmake_null_move();
            if (stopped) return 0;
            if (null_score >= beta) {
                // A null fail-high is only a lower bound. Return beta rather than
                // a speculative mate score, and verify deeper cutoffs.
                if (depth < 4) return beta;
                const int verify = search(b, depth - 1 - reduction,
                                          beta - 1, beta, ply, false);
                if (stopped) return 0;
                if (verify >= beta) return beta;
            }
        }
    }

    // UPDATED: ProbCut (Stockfish-style tactical forward pruning).
    // At sufficiently deep non-PV nodes, test only captures that pass a SEE
    // threshold. A fail-high at reduced depth is a strong lower-bound signal;
    // quiet moves, checks, promotions with uncertain SEE, and mate windows are
    // excluded to limit tactical risk.
    if (use_probcut && !pv_node && !in_check && depth >= 5 &&
        beta < MATE - MAX_PLY && beta > -MATE + MAX_PLY) {
        constexpr int PROBCUT_MARGIN = 120;
        const int probcut_beta = std::min(INF, beta + PROBCUT_MARGIN);
        sb::MoveList tactical_moves;
        sb::generate_captures(b, tactical_moves);
        std::array<int, 256> probcut_scores{};
        std::array<bool, 256> probcut_ready{};
        for (sb::MoveList::size_type i = 0; i < tactical_moves.size(); ++i) {
            order_next_move(tactical_moves, i, b, ply, tt_move, tt_hit,
                            probcut_scores, probcut_ready);
            const sb::Move move = tactical_moves[i];
            if (!is_promotion(move) && !see_ge(b, move, PROBCUT_MARGIN))
                continue;
            make_move(b, move);
            const int score = -search(b, depth - 4, -probcut_beta,
                                      -probcut_beta + 1, ply + 1, false);
            unmake_move(b, move);
            if (stopped) return 0;
            if (score >= probcut_beta) return score;
        }
    }

    // UPDATED: Conservative, verified Multi-cut.
    // Only try it at deep non-PV cut nodes with a TT move to guide ordering.
    // Three reduced-depth fail-highs are NOT trusted on their own: verify the
    // original position one ply shallower before pruning the normal move loop.
    if (use_multicut_pruning && !pv_node && !in_check && tt_hit &&
        tt_move != sb::Move::NO_MOVE && depth >= 8 &&
        beta < MATE - MAX_PLY && beta > -MATE + MAX_PLY &&
        static_eval >= beta - 120) {
        sb::MoveList candidates;
        sb::generate_legal(b, candidates);
        std::array<int, 256> scores{};
        std::array<bool, 256> ready{};
        int cut_count = 0;
        const int limit = std::min<int>(6, static_cast<int>(candidates.size()));
        for (int i = 0; i < limit; ++i) {
            order_next_move(candidates, static_cast<sb::MoveList::size_type>(i),
                            b, ply, tt_move, tt_hit, scores, ready);
            const sb::Move candidate = candidates[static_cast<sb::MoveList::size_type>(i)];
            make_move(b, candidate);
            ++multicut_probes;
            const int probe = -search(b, depth - 3, -beta, -beta + 1, ply + 1, false);
            unmake_move(b, candidate);
            if (stopped) return 0;
            if (probe >= beta) ++cut_count;
            if (cut_count >= 3) {
                const int verify = search(b, depth - 1, beta - 1, beta, ply, false);
                if (stopped) return 0;
                if (verify >= beta) {
                    ++multicut_cutoffs;
                    return verify;
                }
                break;
            }
        }
    }

    // Reverse futility pruning at shallow non-PV nodes.
    if (use_reverse_futility_pruning && !pv_node && !in_check && depth <= 3) {
        const int margin = (45 + 4 * depth) * depth;
        if (static_eval - margin >= beta)
            return static_eval - margin;
    }

    sb::MoveList moves;
    sb::generate_legal(b, moves);
    if (moves.empty()) return in_check ? -MATE + ply : draw_score(b);

    // Singular extension: verify that a sufficiently deep TT move is clearly
    // better than every alternative by searching the same node with that move
    // excluded. Exclusion searches neither consume nor overwrite this node's TT
    // bound, preventing the candidate from proving itself via its own hash hit.
    int singular_extension = 0;
    if (excluded_move == sb::Move::NO_MOVE && tt_hit &&
        tt_move != sb::Move::NO_MOVE && depth >= 8 &&
        entry.depth >= depth - 3 &&
        (entry.flag == TT_BETA || entry.flag == TT_EXACT) &&
        !in_check && std::abs(score_from_tt(entry.score, ply)) < MATE - MAX_PLY) {
        const int tt_score = score_from_tt(entry.score, ply);
        const int singular_beta = tt_score - 2 * depth;
        const int verification = search(b, depth / 2, singular_beta - 1,
                                        singular_beta, ply, false, tt_move);
        if (stopped) return 0;
        if (verification < singular_beta) {
            singular_extension = 1;
            if (verification < singular_beta - 2 * depth)
                singular_extension = 2;
        }
    }

    // Order lazily inside the loop: if alpha-beta cuts off early, the
    // unsearched tail is never sorted.
    int best_score = -INF;
    sb::Move best_move{sb::Move::NO_MOVE};
    int move_count = 0;
    std::array<sb::Move, 64> searched_quiets{};
    int searched_quiet_count = 0;
    // Pruned quiet moves are not forgotten: retain a small deferred queue and
    // reconsider its best candidates if the searched moves all fail low.
    std::array<sb::Move, 64> low_priority_moves{};
    std::size_t low_priority_count = 0;
    bool beta_cutoff = false;
    std::array<int, 256> cached_move_scores{};
    std::array<bool, 256> move_score_ready{};
    for (sb::MoveList::size_type move_index = 0; move_index < moves.size(); ++move_index) {
        order_next_move(moves, move_index, b, ply, tt_move, tt_hit,
                        cached_move_scores, move_score_ready);
        const sb::Move move = moves[move_index];
        if (move == excluded_move) continue;
        const bool quiet = !b.is_capture(move) && !is_promotion(move);

        // Late-move pruning: after good moves have been searched, skip a few
        // low-priority quiet moves at shallow non-PV nodes.
        if (use_late_move_pruning && !in_check && !pv_node && depth <= 3 && quiet &&
            move_count >= (depth == 1 ? 8 : depth == 2 ? 12 : 16)) {
            if (low_priority_count < low_priority_moves.size()) low_priority_moves[low_priority_count++] = move;
            continue;
        }

        // Static futility pruning for late quiet moves. The first move is
        // always searched so this cannot leave a non-terminal node unsearched.
        if (use_futility_pruning && !in_check && !pv_node && depth <= 2 && move_count > 0 && quiet &&
            static_eval + 110 * depth <= alpha) {
            if (low_priority_count < low_priority_moves.size()) low_priority_moves[low_priority_count++] = move;
            continue;
        }

        // UPDATED: Conservative capture futility; special captures/promotions stay searchable.
        if (use_capture_futility_pruning && !in_check && !pv_node && depth <= 2 && move_count > 0 && b.is_capture(move) && move.typeOf() == sb::Move::NORMAL) {
            const sb::PieceView victim = b.at(move.to);
            const int gain = victim == sb::EMPTY ? 0 : VALUES[static_cast<int>(victim.type())];
            if (static_eval + gain + 120 * depth <= alpha && !see_ge(b, move, -40 * depth)) {
                ++capture_futility_prunes;
                if (low_priority_count < low_priority_moves.size()) low_priority_moves[low_priority_count++] = move;
                continue;
            }
        }
        // UPDATED: Extended depth-3 quiet futility with deferred recovery.
        if (use_extended_futility_pruning && !in_check && !pv_node && depth == 3 && move_count > 2 && quiet && static_eval + 360 <= alpha) {
            ++extended_futility_prunes;
            if (low_priority_count < low_priority_moves.size()) low_priority_moves[low_priority_count++] = move;
            continue;
        }
        // UPDATED: Defer strongly negative-history quiet moves in shallow nodes.
        const int history_side = b.sideToMove() == sb::Color::WHITE ? 0 : 1;
        const int move_history = history_scores[history_side][move.from][move.to];
        if (use_history_pruning && !in_check && !pv_node && depth <= 4 && move_count > 3 && quiet && move_history < -700) {
            ++history_prunes;
            if (low_priority_count < low_priority_moves.size()) low_priority_moves[low_priority_count++] = move;
            continue;
        }

        // SEE pruning avoids spending search time on clearly losing captures.
        if (use_search_see_pruning && !in_check && depth <= 3 && move_count > 0 &&
            b.is_capture(move) && !is_promotion(move) && !see_ge(b, move, -80 * depth))
            continue;

        const bool recapture = ply > 0 && b.is_capture(move) &&
            previous_moves[ply - 1] != sb::Move::NO_MOVE &&
            move.to == previous_moves[ply - 1].to;

        // Detect the passer before making the move: the source square is
        // empty afterwards, so inspecting it after make_move misses every pawn.
        bool passed_pawn_push = false;
        const sb::PieceView moving_piece = b.at(move.from);
        if (moving_piece != sb::EMPTY &&
            moving_piece.type() == sb::PieceType::PAWN && depth >= 5 &&
            move_count < 3 && !b.is_capture(move)) {
            const int target_rank = move.to / 8;
            const bool reaches_seventh =
                (moving_piece.color() == sb::Color::WHITE && target_rank == 6) ||
                (moving_piece.color() == sb::Color::BLACK && target_rank == 1);
            if (reaches_seventh) {
                const int file = move.to % 8;
                bool enemy_pawn_ahead = false;
                for (int df = -1; df <= 1; ++df) {
                    const int f = file + df;
                    if (f < 0 || f > 7) continue;
                    for (int rank = 0; rank < 8; ++rank) {
                        const sb::PieceView q = b.at(sb::Square(f + rank * 8));
                        if (q == sb::EMPTY ||
                            q.type() != sb::PieceType::PAWN ||
                            q.color() == moving_piece.color()) continue;
                        const bool ahead =
                            moving_piece.color() == sb::Color::WHITE
                                ? rank > target_rank : rank < target_rank;
                        if (ahead) { enemy_pawn_ahead = true; break; }
                    }
                }
                passed_pawn_push = !enemy_pawn_ahead;
            }
        }
        previous_moves[ply] = move;
        make_move(b, move);
        const bool gives_check = b.in_check(b.side);
        int score;
        // UPDATED: Do not blanket-extend checking moves. Extending the first
        // two checks at nearly every node caused a large tree expansion and
        // reduced completed-depth efficiency. Retain selective recapture and
        // passed-pawn extensions, which are already bounded by move ordering.
        const int extension = singular_extension +
            (((recapture && depth >= 3 && move_count < 4) ||
              passed_pawn_push) ? 1 : 0);
        const int child_depth = depth - 1 + extension;
        if (move_count == 0) {
            score = -search(b, child_depth, -beta, -alpha, ply + 1, pv_node);
        } else {
            // History-aware late-move reductions: trusted quiet moves receive
            // smaller reductions; repeatedly unhelpful moves receive larger ones.
            const bool is_killer = ply >= 0 && ply < MAX_PLY &&
                (move == killer_moves[ply][0] || move == killer_moves[ply][1]);
            const int side = b.sideToMove() == sb::Color::WHITE ? 1 : 0;
            const int history = history_scores[side][move.from][move.to];
            const bool reduce = use_late_move_reductions && depth >= 3 && move_count >= 3 && quiet &&
                                !in_check && !gives_check && !is_killer && !recapture;
            int reduction = 0;
            if (reduce) {
                // Logarithmic LMR grows with both depth and move number,
                // then history adjusts how aggressively the move is reduced.
                reduction = precomputed_lmr_reduction(depth, move_count);
                // Improving nodes are less aggressively reduced; cut nodes
                // search late quiet moves more selectively. Tactical moves
                // remain unreduced and alpha raises still trigger full-depth re-search.
                if (improving) reduction = std::max(0, reduction - 1);
                if (cut_node) reduction = std::min(3, reduction + 1);
                if (history > 400) reduction = 0;
                else if (history < -300) reduction = std::min(3, reduction + 1);
                reduction = std::min(reduction, std::max(0, child_depth - 1));
            }
            score = -search(b, child_depth - reduction,
                            -alpha - 1, -alpha, ply + 1, false);
            // Any reduced move that challenges alpha is immediately searched
            // again at full depth with the full window, protecting tactics.
            if (!stopped && reduce && score > alpha)
                score = -search(b, child_depth, -beta, -alpha, ply + 1, pv_node);
        }
        unmake_move(b, move);
        if (stopped) return best_score == -INF ? evaluate(b) : best_score;
        ++move_count;
        if (quiet && searched_quiet_count < static_cast<int>(searched_quiets.size()))
            searched_quiets[searched_quiet_count++] = move;
        if (score > best_score) { best_score = score; best_move = move; }
        alpha = std::max(alpha, score);
        if (alpha >= beta) {
            if (quiet) record_quiet_cutoff(b, move, ply, depth);
            else update_capture_history(b, move, depth * depth);
            // Penalize earlier quiet moves that failed to improve alpha.
            const int penalty = std::max(1, depth * depth / 2);
            for (int i = 0; i < searched_quiet_count; ++i)
                if (searched_quiets[i] != move)
                    update_quiet_history(b, searched_quiets[i], -penalty);
            beta_cutoff = true;
            break;
        }
    }

    // Recovery pass: at depths 1-2, if every normally searched move failed
    // low, selectively re-search up to two deferred candidates. At depth 3,
    // pruning is final: deferred low-interest moves are not searched again.
    if (!stopped && !beta_cutoff && best_score <= alpha_original &&
        depth >= 2 && depth < 3 && low_priority_count > 0) {
        const std::size_t revisit = std::min<std::size_t>(2, low_priority_count);
        for (std::size_t i = 0; i < revisit && !stopped; ++i) {
            const sb::Move move = low_priority_moves[i];
            previous_moves[ply] = move;
            make_move(b, move);
            const int score = -search(b, depth - 1, -beta, -alpha, ply + 1, pv_node);
            unmake_move(b, move);
            if (stopped) break;
            ++move_count;
            if (score > best_score) { best_score = score; best_move = move; }
            alpha = std::max(alpha, score);
            if (alpha >= beta) {
                beta_cutoff = true;
                break;
            }
        }
    }

    // Correction history learns persistent evaluation bias from completed
    // non-PV searches; keep updates small and bounded to avoid oscillation.
    if (!stopped && !pv_node && !in_check && depth >= 3 &&
        best_score > -MATE + MAX_PLY && best_score < MATE - MAX_PLY) {
        update_correction(b, best_score - static_eval, depth);
    }

    if (excluded_move == sb::Move::NO_MOVE) {
        const std::uint8_t bound = best_score <= alpha_original ? TT_ALPHA :
                                   best_score >= beta ? TT_BETA : TT_EXACT;
        tt_store(key, depth, best_score, ply, bound, best_move);
        if (ply == 0) completed_root_move = best_move;
    }
    return best_score;
}

void run_perft(const std::string& command) {
    std::istringstream input(command);
    std::string token;
    int depth = 0;
    input >> token >> depth;
    if (depth < 1 || depth > 6) {
        std::cout << "info string perft depth must be 1..6\n";
        return;
    }
    sb::Position copy = board;
    const auto start = std::chrono::steady_clock::now();
    const std::uint64_t count = sb::perft(copy, depth);
    const auto elapsed = std::max<std::int64_t>(1,
        std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - start).count());
    std::cout << "info string perft depth " << depth << " nodes " << count
              << " time " << elapsed << " nps " << (count * 1000 / elapsed) << "\n";
}

void set_position(const std::string& command) {
    native_move_top = 0;
    const auto moves_pos = command.find(" moves ");
    const std::string base = moves_pos == std::string::npos ? command : command.substr(0, moves_pos);
    if (base.find("startpos") != std::string::npos) {
        board = [](){ sb::Position p; p.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"); return p; }();
    } else {
        const auto fen_pos = base.find("fen ");
        if (fen_pos == std::string::npos || !board.set_fen(base.substr(fen_pos + 4))) {
            std::cout << "info string invalid FEN\n";
            return;
        }
    }
    hash_history.clear();
    hash_history.push_back(board.key);
    if (nnue_network.loaded && nnue_network.format == nnue::Network::Format::Bucketed2) nnue::refresh(nnue_network, board, nnue_acc_stack[0]);
    if (moves_pos == std::string::npos) return;
    std::istringstream input(command.substr(moves_pos + 7));
    std::string uci_move;
    while (input >> uci_move) {
        sb::MoveList legal;
        sb::generate_legal(board, legal);
        bool found = false;
        for (const auto& move : legal) {
            if (sb::move_to_uci(move) == uci_move) {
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
    // Stockfish-style time-managed iterative deepening: keep searching deeper
    // until the soft/hard clock deadline, rather than imposing a fixed depth 10.
    // Faster hardware naturally reaches greater depth in the same time budget.
    // Explicit UCI depth commands still stop at the requested depth.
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
    int soft_budget=-1, hard_budget=-1;
    if(move_time>=0) {
        const int usable=std::max(1,move_time-move_overhead_ms);
        soft_budget=usable; hard_budget=usable; // use the full requested movetime unless the hard deadline intervenes
    } else if(!depth_limited&&!infinite) {
        const int remaining=board.side==sb::Color::WHITE?wtime:btime;
        const int increment=board.sideToMove()==sb::Color::WHITE?winc:binc;
        if(remaining>=0) {
            const int usable=std::max(1,remaining-move_overhead_ms);
            // Keep normal moves responsive even in very long games.
            // Never spend a full minute just because the player has a large clock.
            const int soft=std::max(1,remaining/30+increment*7/10);
            const int hard=std::max(soft,std::min(remaining/4,soft*5/2));
            soft_budget=std::min(usable,std::min(2500,soft));
            hard_budget=std::min(usable,std::min(5000,std::max(soft_budget,hard)));
        }
    }

    // On normal clock-managed moves, complete at least depth 12 before
    // allowing the soft deadline to stop iterative deepening. The hard
    // deadline remains active so the engine cannot search indefinitely.
    const int minimum_move_depth =
        (!depth_limited && !infinite && move_time < 0 && soft_budget >= 0) ? 12 : 1;

    if (nnue_network.loaded && nnue_network.format == nnue::Network::Format::Bucketed2) {
        native_move_top = 0;
        nnue::refresh(nnue_network, board, nnue_acc_stack[0]);
    }
    sb::MoveList legal;
    sb::generate_legal(board, legal);
    if (legal.empty()) {
        std::cout << "bestmove 0000\n";
        return;
    }

    nodes=0; total_nodes.store(0, std::memory_order_relaxed); stopped.store(false, std::memory_order_relaxed); syzygy_wdl_probe_count=0;
    transposition_table.new_generation();
    root_side = board.sideToMove();
    static_eval_valid.fill(false);
    if(legal.size()==1) {
        std::cout << "info string only one legal move; skipping search\n";
    std::cout << "bestmove " << sb::move_to_uci(legal[0]) << "\n";
        return;
    }
    sb::Move tb_move{sb::Move::NO_MOVE};
    if (probe_syzygy_root(board, legal, tb_move)) {
        std::cout << "info string Syzygy root DTZ move\n";
        std::cout << "bestmove " << sb::move_to_uci(tb_move) << "\n";
        return;
    }

    if(own_book&&minimum_move_depth<=1&&!depth_limited&&!infinite&&hash_history.size()<=static_cast<std::size_t>(book_depth*2+1)) {
        sb::Move book_move{sb::Move::NO_MOVE};
        if(choose_book_move(board,legal,book_move)) {
            make_move(board, book_move);
            const int hanging_penalty = free_piece_hanging_penalty(board);
            unmake_move(board, book_move);
            if (hanging_penalty == 0) {
                std::cout<<"info string Polyglot book move (safe)\n";
                std::cout<<"bestmove "<<sb::move_to_uci(book_move)<<"\n";
                return;
            }
            std::cout<<"info string skipped book move: leaves a free piece\n";
        }
    }
    sb::Move best_move=legal[0];
    int previous_score=0;
    age_history();
    use_deadline=hard_budget>=0&&!infinite;
    // UPDATED: Reset counters for each root search.
    razoring_attempts = razoring_cutoffs = 0;
    capture_futility_prunes = history_prunes = extended_futility_prunes = 0;
    multicut_probes = multicut_cutoffs = 0;
    const auto search_start=std::chrono::steady_clock::now();
    if(use_deadline) {
        hard_deadline=search_start+std::chrono::milliseconds(hard_budget);
        soft_deadline=search_start+std::chrono::milliseconds(soft_budget);
    }
    const int first_depth = use_iterative_deepening ? 1 : max_depth;
    sb::Position root_snapshot = board;
    const std::uint64_t root_key_for_helpers = board.hash();
    std::mutex helper_result_mutex;
    int helper_best_depth = 0, helper_best_score = -INF;
    sb::Move helper_best_move = best_move;
    std::vector<std::thread> helpers;
#ifndef __EMSCRIPTEN__
    // Browser builds stay single-threaded because GitHub Pages cannot set COOP/COEP.
    for (int id = 1; id < std::clamp(thread_count, 1, 64); ++id) {
        helpers.emplace_back([&, id, root_snapshot]() mutable {
            nodes = 0; syzygy_wdl_probe_count = 0; static_eval_valid.fill(false);
            previous_moves.fill(sb::Move::NO_MOVE); native_move_top = 0;
            if (nnue_network.loaded && nnue_network.format == nnue::Network::Format::Bucketed2)
                nnue::refresh(nnue_network, root_snapshot, nnue_acc_stack[0]);
            int last_score = 0;
            const int start_depth = std::min(max_depth, first_depth + (id % 2));
            for (int d = start_depth; d <= max_depth && !stopped.load(std::memory_order_relaxed); ++d) {
                if (use_deadline && d > minimum_move_depth && std::chrono::steady_clock::now() >= soft_deadline) break;
                int window = (use_aspiration_windows && d >= 4) ? 32 + (id % 4) * 8 : INF;
                const int center = last_score + ((id % 3) - 1) * 8;
                int alpha = window < INF ? std::max(-INF, center - window) : -INF;
                int beta = window < INF ? std::min(INF, center + window) : INF;
                int score = -INF;
                for (;;) {
                    completed_root_move = sb::Move::NO_MOVE;
                    score = search(root_snapshot, d, alpha, beta, 0, true);
                    if (stopped.load(std::memory_order_relaxed)) break;
                    if (score <= alpha && alpha > -INF) { window = std::min(INF, window * 2); alpha = std::max(-INF, last_score - window); continue; }
                    if (score >= beta && beta < INF) { window = std::min(INF, window * 2); beta = std::min(INF, last_score + window); continue; }
                    break;
                }
                if (stopped.load(std::memory_order_relaxed)) break;
                const sb::Move candidate = completed_root_move;
                if (candidate == sb::Move::NO_MOVE) continue;
                bool legal_candidate = false;
                for (const auto& m : legal) if (m == candidate) { legal_candidate = true; break; }
                if (!legal_candidate) continue;
                { std::lock_guard<std::mutex> lock(helper_result_mutex);
                  if (d > helper_best_depth || (d == helper_best_depth && score > helper_best_score)) {
                    helper_best_depth = d; helper_best_score = score; helper_best_move = candidate;
                  }
                }
                last_score = score;
            }
        });
    }
#endif
    int completed_main_depth = 0;
    for(int depth=first_depth;depth<=max_depth&&!stopped;++depth) {
        if(use_deadline&&depth>first_depth&&depth>=minimum_move_depth&&std::chrono::steady_clock::now()>=soft_deadline) break;
        int window = use_aspiration_windows && use_iterative_deepening && depth >= 4 ? 25 : INF;
        int alpha = window < INF ? std::max(-INF, previous_score - window) : -INF;
        int beta = window < INF ? std::min(INF, previous_score + window) : INF;
        int iteration_score = -INF;
        sb::Move iteration_best = best_move;

        for (;;) {
            int a = alpha;
            int best = -INF;
            const std::uint64_t root_key = board.hash();
            TTEntry root_entry{};
            const bool has_root_tt = tt_probe(root_key, root_entry);
            const sb::Move root_tt_move = has_root_tt ? static_cast<sb::Move>(PackedMove{root_entry.move}) : sb::Move::NO_MOVE;
            std::array<int, 256> root_cached_scores{};
            std::array<bool, 256> root_score_ready{};
            for (sb::MoveList::size_type move_index = 0; move_index < legal.size(); ++move_index) {
                order_next_move(legal, move_index, board, 0, root_tt_move, has_root_tt,
                                root_cached_scores, root_score_ready);
                const sb::Move move = legal[move_index];
                if (time_up(true)) break;
                previous_moves[0] = move;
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
            completed_main_depth = depth;
            { std::lock_guard<std::mutex> lock(helper_result_mutex);
              if (depth > helper_best_depth || (depth == helper_best_depth && iteration_score > helper_best_score)) {
                helper_best_depth = depth; helper_best_score = iteration_score; helper_best_move = best_move;
              }
            }
            std::cout << "info depth " << depth << " score cp " << iteration_score
                      << " nodes " << total_nodes.load(std::memory_order_relaxed) << " tbhits " << syzygy_wdl_probe_count << "\n";
        }
    }
    stopped.store(true, std::memory_order_relaxed);
#ifndef __EMSCRIPTEN__
    for (auto& worker : helpers) if (worker.joinable()) worker.join();
    { std::lock_guard<std::mutex> lock(helper_result_mutex);
      if (helper_best_depth > completed_main_depth ||
          (helper_best_depth == completed_main_depth && helper_best_score > previous_score))
        best_move = helper_best_move;
    }
#endif
    const auto aggregate_nodes = total_nodes.load(std::memory_order_relaxed);
    const auto elapsed=std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now()-search_start).count();
    std::cout << "info nodes " << aggregate_nodes << " time " << elapsed
              << " nps " << (elapsed > 0 ? aggregate_nodes * 1000 / static_cast<std::uint64_t>(elapsed) : aggregate_nodes * 1000)
              << " tbhits " << syzygy_wdl_probe_count << "\n";
    std::cout << "info string Syzygy WDL probes " << syzygy_wdl_probe_count << "\n";
    // UPDATED: Print actual activity so the A/B test can spot inactive rules.
    std::cout << "info string selective razoring=" << razoring_attempts << "/" << razoring_cutoffs
              << " capture_futility=" << capture_futility_prunes
              << " history=" << history_prunes
              << " extended_futility=" << extended_futility_prunes
              << " multicut_probes=" << multicut_probes
              << " multicut_cutoffs=" << multicut_cutoffs << "\n";
    std::cout << "bestmove " << sb::move_to_uci(best_move) << "\n";
    use_deadline = false;
}
}

int main() {
    sb::attacks::init();
    sb::init_zobrist();
    shadowbot::resize_hash(64);
    shadowbot::hash_history.reserve(512);
    shadowbot::load_book(shadowbot::book_file);
    shadowbot::hash_history.push_back(shadowbot::board.hash());
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line == "uci") {
            std::cout << "id name Shadowbot 3.0\nid author Shadowbot Project\n"
                      << "option name Hash type spin default 64 min 1 max 1024\n"
                      << "option name Threads type spin default 1 min 1 max 64\n"
                      << "option name OwnBook type check default true\n"
                      << "option name BookFile type string default " << shadowbot::book_file << "\n"
                      << "option name BookDepth type spin default 2 min 0 max 40\n"
                      << "option name Move Overhead type spin default 250 min 0 max 1000\n"
                      << "option name Contempt type spin default 35 min 0 max 200\n"
                      << "option name SyzygyPath type string default <empty>\n"
                      << "option name SyzygyProbeLimit type spin default 7 min 0 max 7\n"
                      << "option name SyzygyProbeDepth type spin default 1 min 1 max 100\n"
                      << "option name Syzygy50MoveRule type check default true\n"
                      << "option name EvalWeightsFile type string default <empty>\n"
                      << "option name NNUEFile type string default <empty>\n"
                      << "option name UseTranspositionTable type check default true\n"
                      << "option name UseMoveOrdering type check default true\n"
                      << "option name UseHistoryHeuristics type check default true\n"
                      << "option name UseLateMoveReductions type check default true\n"
                      << "option name UseNullMovePruning type check default true\n"
                      << "option name UseIterativeDeepening type check default true\n"
                      << "option name UseQuiescenceSEE type check default true\n"
                      << "option name UseQuiescenceDeltaPruning type check default true\n"
                      << "option name UseSearchSEEPruning type check default true\n"
                      << "option name UseLateMovePruning type check default true\n"
                      << "option name UseFutilityPruning type check default true\n"
                      << "option name UseReverseFutilityPruning type check default true\n"
                      << "option name UseProbCut type check default true\n"
                      << "option name UseRazoring type check default true\n"
                      << "option name UseCaptureFutilityPruning type check default true\n"
                      << "option name UseHistoryPruning type check default true\n"
                      << "option name UseExtendedFutilityPruning type check default true\n"
                      << "option name UseMultiCutPruning type check default false\n"
                      << "option name UseAspirationWindows type check default true\n"
                      << "uciok\n";
        } else if (line == "isready") {
            std::cout << "readyok\n";
        } else if(line.rfind("setoption name UseTranspositionTable value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseTranspositionTable value ").size());
            shadowbot::use_transposition_table=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseMoveOrdering value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseMoveOrdering value ").size());
            shadowbot::use_move_ordering=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseHistoryHeuristics value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseHistoryHeuristics value ").size());
            shadowbot::use_history_heuristics=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseLateMoveReductions value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseLateMoveReductions value ").size());
            shadowbot::use_late_move_reductions=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseNullMovePruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseNullMovePruning value ").size());
            shadowbot::use_null_move_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseIterativeDeepening value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseIterativeDeepening value ").size());
            shadowbot::use_iterative_deepening=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseQuiescenceSEE value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseQuiescenceSEE value ").size()); shadowbot::use_quiescence_see=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseQuiescenceDeltaPruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseQuiescenceDeltaPruning value ").size()); shadowbot::use_quiescence_delta_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseSearchSEEPruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseSearchSEEPruning value ").size()); shadowbot::use_search_see_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseLateMovePruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseLateMovePruning value ").size()); shadowbot::use_late_move_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseFutilityPruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseFutilityPruning value ").size()); shadowbot::use_futility_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseReverseFutilityPruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseReverseFutilityPruning value ").size()); shadowbot::use_reverse_futility_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseProbCut value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseProbCut value ").size()); shadowbot::use_probcut=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseRazoring value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseRazoring value ").size()); shadowbot::use_razoring=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseCaptureFutilityPruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseCaptureFutilityPruning value ").size()); shadowbot::use_capture_futility_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseHistoryPruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseHistoryPruning value ").size()); shadowbot::use_history_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseExtendedFutilityPruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseExtendedFutilityPruning value ").size()); shadowbot::use_extended_futility_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseMultiCutPruning value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseMultiCutPruning value ").size()); shadowbot::use_multicut_pruning=(v=="true"||v=="1");
        } else if(line.rfind("setoption name UseAspirationWindows value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name UseAspirationWindows value ").size()); shadowbot::use_aspiration_windows=(v=="true"||v=="1");
        } else if(line.rfind("setoption name OwnBook value ",0)==0) {
            const std::string v=line.substr(std::string("setoption name OwnBook value ").size());
            shadowbot::own_book=(v=="true"||v=="1");
        } else if(line.rfind("setoption name BookDepth value ",0)==0) {
            try { shadowbot::book_depth=std::clamp(std::stoi(line.substr(std::string("setoption name BookDepth value ").size())),0,40); }
            catch(...) { std::cout << "info string invalid BookDepth value\\n"; }
        } else if(line.rfind("setoption name BookFile value ",0)==0) {
            shadowbot::book_file=line.substr(std::string("setoption name BookFile value ").size());
            const bool ok=shadowbot::load_book(shadowbot::book_file);
            std::cout<<"info string Polyglot book "<<(ok?"loaded":"not loaded")<<"\n";
        } else if(line.rfind("setoption name EvalWeightsFile value ",0)==0) {
            shadowbot::set_eval_weights_file(line.substr(std::string("setoption name EvalWeightsFile value ").size()));
        } else if(line.rfind("setoption name NNUEFile value ",0)==0) {
            const std::string path=line.substr(std::string("setoption name NNUEFile value ").size());
            const bool ok=shadowbot::nnue::load(shadowbot::nnue_network, path);
            std::cout << "info string Shadowbot NNUE " << (ok ? "loaded" : "not loaded") << ": " << path << "\n";
        } else if(line.rfind("setoption name SyzygyPath value ",0)==0) {
            shadowbot::set_syzygy_path(line.substr(std::string("setoption name SyzygyPath value ").size()));
        } else if(line.rfind("setoption name SyzygyProbeLimit value ",0)==0) {
            try { shadowbot::syzygy_probe_limit=std::clamp(std::stoi(line.substr(std::string("setoption name SyzygyProbeLimit value ").size())),0,7); }
            catch(...) { std::cout << "info string invalid SyzygyProbeLimit value\n"; }
        } else if(line.rfind("setoption name SyzygyProbeDepth value ",0)==0) {
            try { shadowbot::syzygy_probe_depth=std::clamp(std::stoi(line.substr(std::string("setoption name SyzygyProbeDepth value ").size())),1,100); }
            catch(...) { std::cout << "info string invalid SyzygyProbeDepth value\n"; }
        } else if(line.rfind("setoption name Syzygy50MoveRule value ",0)==0) {
            const std::string value=line.substr(std::string("setoption name Syzygy50MoveRule value ").size());
            shadowbot::syzygy_50_move_rule=(value=="true"||value=="1");
        } else if(line.rfind("setoption name Contempt value ",0)==0) {
            try { shadowbot::contempt_cp=std::clamp(std::stoi(line.substr(std::string("setoption name Contempt value ").size())),0,200); }
            catch(...) { std::cout << "info string invalid Contempt value\\n"; }
        } else if(line.rfind("setoption name Move Overhead value ",0)==0) {
            try { shadowbot::move_overhead_ms=std::clamp(std::stoi(line.substr(std::string("setoption name Move Overhead value ").size())),0,1000); }
            catch(...) { std::cout<<"info string invalid Move Overhead value\n"; }
        } else if (line.rfind("setoption name Threads value ", 0) == 0) {
            try { shadowbot::thread_count = std::clamp(std::stoi(line.substr(std::string("setoption name Threads value ").size())), 1, 64); }
            catch (...) { std::cout << "info string invalid Threads value\\n"; }
        } else if (line.rfind("setoption name Hash value ", 0) == 0) {
            try {
                std::istringstream option(line.substr(std::string("setoption name Hash value ").size()));
                std::size_t value = 64;
                option >> value;
                shadowbot::resize_hash(value);
            } catch (...) {
                std::cout << "info string invalid Hash value\n";
            }
        } else if (line.rfind("position ", 0) == 0) {
            shadowbot::set_position(line);
        } else if (line.rfind("perft ", 0) == 0) {
            shadowbot::run_perft(line);
        } else if (line.rfind("go", 0) == 0) {
            shadowbot::go(line);
        } else if (line == "ucinewgame") {
            shadowbot::board = [](){ sb::Position p; p.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"); return p; }();
            shadowbot::hash_history.clear();
            shadowbot::hash_history.push_back(shadowbot::board.hash());
            shadowbot::transposition_table.clear();
            shadowbot::killer_moves = {};
            shadowbot::counter_moves = {};
            shadowbot::history_scores = {};
            shadowbot::previous_moves = {};
            shadowbot::static_eval_valid.fill(false);
        } else if (line == "quit") {
            break;
        }
    }
    if (shadowbot::syzygy_initialized) tb_free();
    return 0;
}
