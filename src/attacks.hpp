#pragma once
#include "bitboard.hpp"
namespace sb {
void init_attacks();
Bitboard pawn_attacks(Color c,Square s);
Bitboard knight_attacks(Square s);
Bitboard king_attacks(Square s);
Bitboard bishop_attacks(Square s,Bitboard occupied);
Bitboard rook_attacks(Square s,Bitboard occupied);
inline Bitboard queen_attacks(Square s,Bitboard o){return bishop_attacks(s,o)|rook_attacks(s,o);}
}