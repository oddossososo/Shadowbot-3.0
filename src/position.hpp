#pragma once
#include "bitboard.hpp"
#include <array>
#include <string>
namespace sb {
struct StateInfo;
struct Position {
 std::array<std::array<Bitboard,6>,2> pieces{};
 std::array<Piece,64> board{};
 Color side=WHITE; unsigned castling=0; Square ep=-1; int halfmove=0,fullmove=1;
 std::uint64_t key=0,pawn_key=0,nonpawn_key=0;
 Bitboard occupied()const; Bitboard occupied(Color c)const; Square king_square(Color c)const;
 bool set_fen(const std::string& fen); std::string fen()const;
 bool attacked(Square s,Color by)const; bool in_check(Color c)const;
 void put(Square s,Piece p); Piece remove(Square s);
 bool make_move(int from,int to,PieceType promotion,StateInfo& st,bool ep_capture=false,bool castle=false);
 void unmake_move(const StateInfo& st);
 void make_null(StateInfo& st); void unmake_null(const StateInfo& st);
};
inline bool is_square_attacked(const Position& p,Square s,Color by){ return p.attacked(s,by); }
struct StateInfo { Position previous; };
}