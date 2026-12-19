#pragma once
#include "bitboard.hpp"
#include <array>
#include <string>
namespace sb {
struct StateInfo;
struct Move;
void init_zobrist();
struct Position {
 std::array<std::array<Bitboard,6>,2> piece_bb{};
 std::array<Piece,64> board{};
 Color side=WHITE; unsigned castling=0; Square ep=-1; int halfmove=0,fullmove=1;
 std::uint64_t key=0,pawn_key=0,nonpawn_key=0;
 Bitboard occupied()const; Bitboard occupied(Color c)const; Square king_square(Color c)const;
 Bitboard us(Color c)const{return occupied(c);} Bitboard pieces(PieceType t)const{return piece_bb[WHITE][t]|piece_bb[BLACK][t];}
 Bitboard pieces(PieceType t,Color c)const{return piece_bb[c][t];} Bitboard pieces(PieceType a,PieceType b)const{return pieces(a)|pieces(b);} Bitboard occ()const{return occupied();}
 bool is_capture(const Move& m)const;
 bool isCapture(const Move& m)const{return is_capture(m);}
 bool set_fen(const std::string& fen); std::string fen()const;
 PieceView at(Square s)const{return {s>=0&&s<64?board[s]:EMPTY};}
 Color sideToMove()const{return side;} int halfMoveClock()const{return halfmove;} std::uint64_t hash()const{return key;}
 bool inCheck()const{return in_check(side);} bool isInsufficientMaterial()const;
 bool setFen(const std::string& f){return set_fen(f);}
 struct EpSquare { Square value; int index()const{return value;} }; EpSquare enpassantSq()const{return {ep};}
 struct CastlingRights { unsigned value; unsigned hashIndex()const{return value;} bool has(Color c,int s)const{return (value&(1u<<(int(c)*2+s)))!=0;} };
 CastlingRights castlingRights()const{return {castling};}
 bool attacked(Square s,Color by)const; bool in_check(Color c)const;
 void put(Square s,Piece p); Piece remove(Square s);
 bool make_move(int from,int to,PieceType promotion,StateInfo& st,bool ep_capture=false,bool castle=false);
 void unmake_move(const StateInfo& st);
 void make_null(StateInfo& st); void unmake_null(const StateInfo& st);
 void make_null_move(); void unmake_null_move();
};
inline bool is_square_attacked(const Position& p,Square s,Color by){ return p.attacked(s,by); }
struct StateInfo {
 Square from_sq=-1;
 Square to_sq=-1;
 Piece moved_piece=EMPTY;
 Piece captured=EMPTY;
 bool ep=false;
 bool castle=false;
 unsigned castling=0;
 Square ep_sq=-1;
 int halfmove=0;
 std::uint64_t key=0;
 std::uint64_t pawn_key=0;
 std::uint64_t nonpawn_key=0;
};
}