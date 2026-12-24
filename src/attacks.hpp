#pragma once
#include "bitboard.hpp"
namespace sb {
void init_attacks();
namespace attacks { inline void init(){ init_attacks(); } }
Bitboard pawn_attacks(Color c,Square s);
Bitboard knight_attacks(Square s);
Bitboard king_attacks(Square s);
Bitboard bishop_attacks(Square s,Bitboard occupied);
Bitboard rook_attacks(Square s,Bitboard occupied);
namespace attacks {
inline Bitboard pawn(Color c,Square s){return pawn_attacks(c,s);}
inline Bitboard knight(Square s){return knight_attacks(s);}
inline Bitboard bishop(Square s,Bitboard occupied){return bishop_attacks(s,occupied);}
inline Bitboard rook(Square s,Bitboard occupied){return rook_attacks(s,occupied);}
inline Bitboard king(Square s){return king_attacks(s);}
}
inline Bitboard queen_attacks(Square s,Bitboard o){return bishop_attacks(s,o)|rook_attacks(s,o);}
}