#include "attacks.hpp"
#include <array>
namespace sb {
namespace {
std::array<Bitboard,64> KN{},KING_ATTACKS{},PAWN_ATTACKS[2]{};
bool attacks_ready=false;
Bitboard ray(Square s,Bitboard occ,const int dirs[][2],int n){
 Bitboard out=0;for(int i=0;i<n;i++){int f=file_of(s)+dirs[i][0],r=rank_of(s)+dirs[i][1];
 while(f>=0&&f<8&&r>=0&&r<8){Square q=make_square(f,r);out|=bit(q);if(occ&bit(q))break;f+=dirs[i][0];r+=dirs[i][1];}}
 return out;
}
constexpr int BD[4][2]={{1,1},{1,-1},{-1,1},{-1,-1}};
constexpr int RD[4][2]={{1,0},{-1,0},{0,1},{0,-1}};
}
void init_attacks(){if(attacks_ready)return;for(int s=0;s<64;s++){int f=file_of(s),r=rank_of(s);
 for(int df=-2;df<=2;df++)for(int dr=-2;dr<=2;dr++)if((df*df+dr*dr)==5&&f+df>=0&&f+df<8&&r+dr>=0&&r+dr<8)KN[s]|=bit(make_square(f+df,r+dr));
 for(int df=-1;df<=1;df++)for(int dr=-1;dr<=1;dr++)if((df||dr)&&f+df>=0&&f+df<8&&r+dr>=0&&r+dr<8)KING_ATTACKS[s]|=bit(make_square(f+df,r+dr));
 for(int df:{-1,1}){if(f+df>=0&&f+df<8&&r<7)PAWN_ATTACKS[WHITE][s]|=bit(make_square(f+df,r+1));if(f+df>=0&&f+df<8&&r>0)PAWN_ATTACKS[BLACK][s]|=bit(make_square(f+df,r-1));}
 }attacks_ready=true;}
Bitboard pawn_attacks(Color c,Square s){return PAWN_ATTACKS[c][s];}
Bitboard knight_attacks(Square s){return KN[s];}
Bitboard king_attacks(Square s){return KING_ATTACKS[s];}
Bitboard bishop_attacks(Square s,Bitboard o){return ray(s,o,BD,4);}
Bitboard rook_attacks(Square s,Bitboard o){return ray(s,o,RD,4);}
}