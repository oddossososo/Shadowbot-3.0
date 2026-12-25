#pragma once
#include <cstdint>
#include <bit>
#include <array>
#include <string>
namespace sb {
using Bitboard=std::uint64_t;
using Square=int;
constexpr Bitboard FILE_A=0x0101010101010101ULL, FILE_H=FILE_A<<7;
constexpr Bitboard RANK_1=0xffULL, RANK_8=RANK_1<<56;
constexpr Bitboard bit(Square s){return s>=0&&s<64?Bitboard(1)<<s:0;}
constexpr int file_of(Square s){return s&7;}
constexpr int rank_of(Square s){return s>>3;}
constexpr Square make_square(int f,int r){return r*8+f;}
inline Square pop_lsb(Bitboard& b){if(!b)return -1;Square s=static_cast<Square>(std::countr_zero(b));b&=b-1;return s;}
enum Color:int { WHITE=0, BLACK=1 };
enum PieceType:int { PAWN=0, KNIGHT, BISHOP, ROOK, QUEEN, KING, NO_PIECE };
enum Piece:int { EMPTY=0, WP=1,WN,WB,WR,WQ,WK,BP,BN,BB,BR,BQ,BK };
constexpr Color operator~(Color c){return Color(c^1);}
Piece make_piece(Color c,PieceType p);
Color color_of(Piece p);
PieceType type_of(Piece p);
struct PieceView { Piece value=EMPTY; operator Piece() const { return value; } Color color() const { return value==EMPTY?WHITE:color_of(value); } PieceType type() const { return value==EMPTY?NO_PIECE:type_of(value); } };
std::string square_name(Square s);
Square parse_square(const std::string& s);
}