#include "movegen.hpp"
#include "attacks.hpp"
namespace sb {
static void pseudo(Position& p,std::vector<Move>& m){Color us=p.side,them=~us;Bitboard own=p.occupied(us),enemy=p.occupied(them),occ=own|enemy;
 for(int s=0;s<64;s++){Piece pc=p.board[s];if(!pc||color_of(pc)!=us)continue;PieceType t=type_of(pc);Bitboard dest=0;
 if(t==PAWN){int d=us==WHITE?8:-8,r=rank_of(s),to=s+d;if(to>=0&&to<64&&!p.board[to]){if(rank_of(to)==(us==WHITE?7:0)){for(PieceType q:{QUEEN,ROOK,BISHOP,KNIGHT})m.push_back({s,to,q});}else{m.push_back({s,to});int t2=s+2*d;if(r==(us==WHITE?1:6)&&!p.board[t2])m.push_back({s,t2});}}
 Bitboard caps=pawn_attacks(us,s)&enemy;while(caps){int q=pop_lsb(caps);if(rank_of(q)==(us==WHITE?7:0)){for(PieceType z:{QUEEN,ROOK,BISHOP,KNIGHT})m.push_back({s,q,z});}else m.push_back({s,q});}
 if(p.ep>=0&&(pawn_attacks(us,s)&bit(p.ep)))m.push_back({s,p.ep,NO_PIECE,true,false});continue;}
 if(t==KNIGHT)dest=knight_attacks(s);else if(t==BISHOP)dest=bishop_attacks(s,occ);else if(t==ROOK)dest=rook_attacks(s,occ);else if(t==QUEEN)dest=queen_attacks(s,occ);else dest=king_attacks(s);dest&=~own;while(dest){int q=pop_lsb(dest);m.push_back({s,q});}}
 int k=p.king_square(us);if(k>=0&&!p.in_check(us)){if(us==WHITE&&k==4){if((p.castling&1)&&!p.board[5]&&!p.board[6]&&!p.attacked(5,them)&&!p.attacked(6,them)&&p.board[7]==WR)m.push_back({4,6,NO_PIECE,false,true});if((p.castling&2)&&!p.board[1]&&!p.board[2]&&!p.board[3]&&!p.attacked(3,them)&&!p.attacked(2,them)&&p.board[0]==WR)m.push_back({4,2,NO_PIECE,false,true});}if(us==BLACK&&k==60){if((p.castling&4)&&!p.board[61]&&!p.board[62]&&!p.attacked(61,them)&&!p.attacked(62,them)&&p.board[63]==BR)m.push_back({60,62,NO_PIECE,false,true});if((p.castling&8)&&!p.board[57]&&!p.board[58]&&!p.board[59]&&!p.attacked(59,them)&&!p.attacked(58,them)&&p.board[56]==BR)m.push_back({60,58,NO_PIECE,false,true});}}}
void generate_legal(Position& p,std::vector<Move>& out){out.clear();std::vector<Move> cand;cand.reserve(128);pseudo(p,cand);for(auto m:cand){StateInfo st;if(!p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))continue;bool ok=!p.in_check(~p.side);p.unmake_move(st);if(ok)out.push_back(m);}}
void generate_captures(Position& p,std::vector<Move>& out){
 std::vector<Move> all;generate_legal(p,all);out.clear();out.reserve(all.size());
 for(const Move& m:all)if(m.ep||p.board[m.to]!=EMPTY)out.push_back(m);
}
void generate_quiets(Position& p,std::vector<Move>& out){
 std::vector<Move> all;generate_legal(p,all);out.clear();out.reserve(all.size());
 for(const Move& m:all)if(!m.ep&&p.board[m.to]==EMPTY)out.push_back(m);
}
std::string move_to_uci(const Move& m){
 std::string s=square_name(m.from)+square_name(m.to);
 if(m.promotion!=NO_PIECE){char c='q';switch(m.promotion){case KNIGHT:c='n';break;case BISHOP:c='b';break;case ROOK:c='r';break;case QUEEN:c='q';break;default:return {}; }s+=c;}
 return s;
}
bool parse_uci_move(Position& p,const std::string& text,Move& out){
 if(text.size()!=4&&text.size()!=5)return false;
 std::vector<Move> legal;generate_legal(p,legal);
 for(const Move& m:legal)if(move_to_uci(m)==text){out=m;return true;}
 return false;
}
bool insufficient_material(const Position& p){
 int minors=0;int bishop_color=-1;bool bishops_same_color=true;
 for(int s=0;s<64;++s){Piece pc=p.board[s];if(!pc)continue;PieceType t=type_of(pc);
  if(t==PAWN||t==ROOK||t==QUEEN)return false;
  if(t==BISHOP){++minors;int c=(file_of(s)+rank_of(s))&1;if(bishop_color<0)bishop_color=c;else if(bishop_color!=c)bishops_same_color=false;}
  else if(t==KNIGHT)++minors;
 }
 if(minors<=1)return true;
 // Bishops-only positions are dead when every bishop is confined to one square colour.
 bool only_bishops=true;for(Piece pc:p.board)if(pc&&type_of(pc)==KNIGHT)only_bishops=false;
 return only_bishops&&bishops_same_color;
}
std::uint64_t perft(Position& p,int d){if(d==0)return 1;std::vector<Move> moves;generate_legal(p,moves);if(d==1)return moves.size();std::uint64_t n=0;for(auto m:moves){StateInfo st;p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle);n+=perft(p,d-1);p.unmake_move(st);}return n;}
}