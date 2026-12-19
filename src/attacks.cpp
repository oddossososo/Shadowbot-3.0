#include "attacks.hpp"
#include <array>
namespace sb {
namespace {
std::array<Bitboard,64> KN{},KING_ATTACKS{},PAWN_ATTACKS[2]{};
std::array<Bitboard,64> RANK_MASK{},FILE_MASK{},DIAG_MASK{},ANTIDIAG_MASK{};
bool attacks_ready=false;

// Reverse all 64 bits. Bit reversal maps each rank, file, diagonal and
// antidiagonal onto itself in reverse order, as required by HQ.
inline Bitboard reverse_bits(Bitboard x) {
 x=((x>>1)&0x5555555555555555ULL)|((x&0x5555555555555555ULL)<<1);
 x=((x>>2)&0x3333333333333333ULL)|((x&0x3333333333333333ULL)<<2);
 x=((x>>4)&0x0f0f0f0f0f0f0f0fULL)|((x&0x0f0f0f0f0f0f0f0fULL)<<4);
 x=((x>>8)&0x00ff00ff00ff00ffULL)|((x&0x00ff00ff00ff00ffULL)<<8);
 x=((x>>16)&0x0000ffff0000ffffULL)|((x&0x0000ffff0000ffffULL)<<16);
 return (x>>32)|(x<<32);
}

// Hyperbola Quintessence: two unsigned subtractions and one bit reversal
// calculate attacks on a precomputed line mask.
inline Bitboard hyperbola(Square sq,Bitboard occ,Bitboard mask) {
 const Bitboard slider=bit(sq);
 const Bitboard line_occ=occ&mask;
 const Bitboard forward=line_occ-(slider<<1);
 const Bitboard backward=reverse_bits(reverse_bits(line_occ)-(reverse_bits(slider)<<1));
 return (forward^backward)&mask;
}
}
void init_attacks(){if(attacks_ready)return;for(int s=0;s<64;s++){int f=file_of(s),r=rank_of(s);
 for(int q=0;q<64;q++){int qf=file_of(q),qr=rank_of(q);
  if(qr==r)RANK_MASK[s]|=bit(q);
  if(qf==f)FILE_MASK[s]|=bit(q);
  if(qr-qf==r-f)DIAG_MASK[s]|=bit(q);
  if(qr+qf==r+f)ANTIDIAG_MASK[s]|=bit(q);
 }
 for(int df=-2;df<=2;df++)for(int dr=-2;dr<=2;dr++)if((df*df+dr*dr)==5&&f+df>=0&&f+df<8&&r+dr>=0&&r+dr<8)KN[s]|=bit(make_square(f+df,r+dr));
 for(int df=-1;df<=1;df++)for(int dr=-1;dr<=1;dr++)if((df||dr)&&f+df>=0&&f+df<8&&r+dr>=0&&r+dr<8)KING_ATTACKS[s]|=bit(make_square(f+df,r+dr));
 for(int df:{-1,1}){if(f+df>=0&&f+df<8&&r<7)PAWN_ATTACKS[WHITE][s]|=bit(make_square(f+df,r+1));if(f+df>=0&&f+df<8&&r>0)PAWN_ATTACKS[BLACK][s]|=bit(make_square(f+df,r-1));}
 }attacks_ready=true;}
Bitboard pawn_attacks(Color c,Square s){return PAWN_ATTACKS[c][s];}
Bitboard knight_attacks(Square s){return KN[s];}
Bitboard king_attacks(Square s){return KING_ATTACKS[s];}
Bitboard bishop_attacks(Square s,Bitboard o){return hyperbola(s,o,DIAG_MASK[s])|hyperbola(s,o,ANTIDIAG_MASK[s]);}
Bitboard rook_attacks(Square s,Bitboard o){return hyperbola(s,o,RANK_MASK[s])|hyperbola(s,o,FILE_MASK[s]);}
}