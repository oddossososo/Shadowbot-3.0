#include "position.hpp"
#include "attacks.hpp"
#include "movegen.hpp"
#include <array>
#include <sstream>
#include <random>
namespace sb {
namespace {std::array<std::array<std::uint64_t,64>,13>Z{};std::array<std::uint64_t,16>C{};std::array<std::uint64_t,8>E{};std::uint64_t TURN=0;bool ready=false;
void init_z(){if(ready)return;std::mt19937_64 g(0x534841444f57424fULL);for(auto& a:Z)for(auto& x:a)x=g();for(auto&x:C)x=g();for(auto&x:E)x=g();TURN=g();ready=true;}
}
void init_zobrist(){init_z();}
Bitboard Position::occupied()const{return occupied(WHITE)|occupied(BLACK);}
Bitboard Position::occupied(Color c)const{Bitboard b=0;for(auto x:piece_bb[c])b|=x;return b;}
Square Position::king_square(Color c)const{Bitboard b=piece_bb[c][KING];return b?__builtin_ctzll(b):-1;}
void Position::put(Square s,Piece p){
 if(s<0||s>=64||p==EMPTY)return;
 init_z();
 board[s]=p;piece_bb[color_of(p)][type_of(p)]|=bit(s);
 const auto z=Z[p][s];key^=z;
 if(type_of(p)==PAWN)pawn_key^=z;else nonpawn_key^=z;
}
Piece Position::remove(Square s){
 if(s<0||s>=64)return EMPTY;
 Piece p=board[s];
 if(p){
  init_z();const auto z=Z[p][s];key^=z;
  if(type_of(p)==PAWN)pawn_key^=z;else nonpawn_key^=z;
  piece_bb[color_of(p)][type_of(p)]&=~bit(s);board[s]=EMPTY;
 }
 return p;
}
bool Position::attacked(Square s,Color by)const{Bitboard o=occupied();if(pawn_attacks(~by,s)&piece_bb[by][PAWN])return true;if(knight_attacks(s)&piece_bb[by][KNIGHT])return true;if(king_attacks(s)&piece_bb[by][KING])return true;return (bishop_attacks(s,o)&(piece_bb[by][BISHOP]|piece_bb[by][QUEEN]))||(rook_attacks(s,o)&(piece_bb[by][ROOK]|piece_bb[by][QUEEN]));}
bool Position::in_check(Color c)const{Square k=king_square(c);return k>=0&&attacked(k,~c);}
bool Position::set_fen(const std::string& fenstr){init_z();*this=Position{};std::istringstream in(fenstr);std::string placement,turn,castle,eps;if(!(in>>placement>>turn>>castle>>eps))return false;int r=7,f=0;for(char ch:placement){if(ch=='/'){r--;f=0;continue;}if(ch>='1'&&ch<='8'){f+=ch-'0';continue;}Color c=ch>='a'&&ch<='z'?BLACK:WHITE;char u=char(ch>='a'&&ch<='z'?ch-'a'+'A':ch);PieceType t=u=='P'?PAWN:u=='N'?KNIGHT:u=='B'?BISHOP:u=='R'?ROOK:u=='Q'?QUEEN:u=='K'?KING:NO_PIECE;if(t==NO_PIECE||f>=8||r<0)return false;put(make_square(f++,r),make_piece(c,t));}side=turn=="b"?BLACK:WHITE;castling=0;if(castle!="-"){if(castle.find('K')!=std::string::npos)castling|=1;if(castle.find('Q')!=std::string::npos)castling|=2;if(castle.find('k')!=std::string::npos)castling|=4;if(castle.find('q')!=std::string::npos)castling|=8;}ep=eps=="-"?-1:parse_square(eps);in>>halfmove>>fullmove;
 key=0;pawn_key=0;nonpawn_key=0;for(int s=0;s<64;s++)if(board[s]){auto p=board[s];key^=Z[p][s];if(type_of(p)==PAWN)pawn_key^=Z[p][s];else nonpawn_key^=Z[p][s];}key^=C[castling];if(ep>=0)key^=E[file_of(ep)];if(side==BLACK)key^=TURN;return true;}
std::string Position::fen()const{std::string x;for(int r=7;r>=0;r--){int empty=0;for(int f=0;f<8;f++){Piece p=board[make_square(f,r)];if(!p){empty++;continue;}if(empty){x+=char('0'+empty);empty=0;}char c=" PNBRQK"[1+type_of(p)];if(color_of(p)==BLACK)c=char(c-'A'+'a');x+=c;}if(empty)x+=char('0'+empty);if(r)x+='/';}x+=side==WHITE?" w ":" b ";x+=castling?std::string{}:"-";if(castling){if(castling&1)x+='K';if(castling&2)x+='Q';if(castling&4)x+='k';if(castling&8)x+='q';}x+=' ';x+=ep<0?"-":square_name(ep);x+=' ';x+=std::to_string(halfmove)+" "+std::to_string(fullmove);return x;}
bool Position::make_move(int from,int to,PieceType promo,StateInfo& st,bool epcap,bool castle){
 if(from<0||from>=64||to<0||to>=64)return false;
 init_z();st.previous=*this;Piece moving=board[from];if(!moving)return false;
 const Color us=side;
 // Remove the old state components before changing rule metadata. Piece
 // components are toggled by put()/remove(), so no board scan is needed.
 key^=C[castling];if(ep>=0)key^=E[file_of(ep)];if(side==BLACK)key^=TURN;
 Piece captured=epcap?remove(to+(us==WHITE?-8:8)):remove(to);
 remove(from);
 if(captured&&type_of(captured)==KING){*this=st.previous;return false;}
 Piece placed=(promo!=NO_PIECE&&type_of(moving)==PAWN)?make_piece(us,promo):moving;
 put(to,placed);
 if(castle){if(to>from){Piece rook=remove(from+3);put(from+1,rook);}else{Piece rook=remove(from-4);put(from-1,rook);}}
 if(type_of(moving)==KING) castling &= us==WHITE ? 12u : 3u;
 // A rook right is lost only when its original rook moves or is captured.
 if(moving==WR&&from==0)castling&=~2u;
 if(moving==WR&&from==7)castling&=~1u;
 if(moving==BR&&from==56)castling&=~8u;
 if(moving==BR&&from==63)castling&=~4u;
 if(captured==WR&&((epcap?to+(us==WHITE?-8:8):to)==0))castling&=~2u;
 if(captured==WR&&((epcap?to+(us==WHITE?-8:8):to)==7))castling&=~1u;
 if(captured==BR&&((epcap?to+(us==WHITE?-8:8):to)==56))castling&=~8u;
 if(captured==BR&&((epcap?to+(us==WHITE?-8:8):to)==63))castling&=~4u;
 ep=-1;if(type_of(moving)==PAWN&&abs(to-from)==16)ep=(to+from)/2;
 halfmove=(type_of(moving)==PAWN||captured)?0:halfmove+1;if(us==BLACK)fullmove++;
 side=~side;
 key^=C[castling];if(ep>=0)key^=E[file_of(ep)];if(side==BLACK)key^=TURN;
 return true;
}
void Position::unmake_move(const StateInfo& st){*this=st.previous;}
void Position::make_null(StateInfo& st){
 init_z();st.previous=*this;
 if(ep>=0)key^=E[file_of(ep)];
 ep=-1;side=~side;key^=TURN;
}
void Position::unmake_null(const StateInfo& st){*this=st.previous;}
bool Position::isInsufficientMaterial()const{return insufficient_material(*this);}
bool Position::is_capture(const Move& m)const{return m.ep || (m.to>=0&&m.to<64&&board[m.to]!=EMPTY);}
namespace { thread_local std::array<StateInfo,128> null_stack{}; thread_local int null_top=0; }
void Position::make_null_move(){if(null_top<128)make_null(null_stack[null_top++]);}
void Position::unmake_null_move(){if(null_top>0)unmake_null(null_stack[--null_top]);}
}
