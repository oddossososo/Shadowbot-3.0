#pragma once
#include "position.hpp"
#include <string>
#include <vector>
namespace sb {
enum class MoveType { NORMAL, ENPASSANT, PROMOTION, CASTLING };
struct Move {
 int from_sq=-1,to_sq=-1; PieceType promotion=NO_PIECE; bool ep=false,castle=false;
 int from()const{return from_sq;} int to()const{return to_sq;}
 MoveType typeOf()const{return ep?MoveType::ENPASSANT:promotion!=NO_PIECE?MoveType::PROMOTION:castle?MoveType::CASTLING:MoveType::NORMAL;}
 PieceType promotionType()const{return promotion;}
 bool operator==(const Move&)const=default;
 static const Move NO_MOVE;
 static constexpr MoveType NORMAL=MoveType::NORMAL, ENPASSANT=MoveType::ENPASSANT, PROMOTION=MoveType::PROMOTION, CASTLING=MoveType::CASTLING;
};
inline const Move Move::NO_MOVE{-1,-1,NO_PIECE,false,false};
struct MoveList {
    using size_type=int;
    Move moves[256]{};
    int count=0;
    void clear() noexcept { count=0; }
    bool push_back(const Move& m) noexcept { if(count>=256) return false; moves[count++]=m; return true; }
    int size() const noexcept { return count; }
    bool empty() const noexcept { return count==0; }
    Move& operator[](int i) noexcept { return moves[i]; }
    const Move& operator[](int i) const noexcept { return moves[i]; }
    Move* begin() noexcept { return moves; }
    Move* end() noexcept { return moves+count; }
    const Move* begin() const noexcept { return moves; }
    const Move* end() const noexcept { return moves+count; }
};
void generate_legal(Position& p,MoveList& out);
void generate_captures(Position& p,MoveList& out);
void generate_quiets(Position& p,MoveList& out);
void generate_legal(Position& p,std::vector<Move>& out);
void generate_captures(Position& p,std::vector<Move>& out);
void generate_quiets(Position& p,std::vector<Move>& out);
bool parse_uci_move(Position& p,const std::string& text,Move& out);
std::string move_to_uci(const Move& move);
bool insufficient_material(const Position& p);
std::uint64_t perft(Position& p,int depth);
}
