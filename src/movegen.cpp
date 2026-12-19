#include "movegen.hpp"
#include "attacks.hpp"
namespace sb {
namespace {
enum class Stage { ALL, CAPTURES, QUIETS };
void pseudo(Position& p,MoveList& out,Stage stage,bool side_in_check){
 const Color us=p.side,them=~us; const Bitboard own=p.occupied(us),enemy=p.occupied(them),occ=own|enemy;
 auto add=[&](const Move& m){ if(stage==Stage::ALL || (stage==Stage::CAPTURES&&(m.ep||p.board[m.to]!=EMPTY)) || (stage==Stage::QUIETS&&!m.ep&&p.board[m.to]==EMPTY)) out.push_back(m); };
 for(int s=0;s<64;s++){
  Piece pc=p.board[s]; if(!pc||color_of(pc)!=us)continue; PieceType t=type_of(pc);
  if(t==PAWN){
   const int d=us==WHITE?8:-8,r=rank_of(s),to=s+d;
   if(to>=0&&to<64&&!p.board[to]){
    if(rank_of(to)==(us==WHITE?7:0)){for(PieceType q:{QUEEN,ROOK,BISHOP,KNIGHT})add({s,to,q});}
    else {add({s,to});int t2=s+2*d;if(r==(us==WHITE?1:6)&&!p.board[t2])add({s,t2});}
   }
   Bitboard caps=pawn_attacks(us,s)&enemy;
   while(caps){int q=pop_lsb(caps);if(rank_of(q)==(us==WHITE?7:0)){for(PieceType z:{QUEEN,ROOK,BISHOP,KNIGHT})add({s,q,z});}else add({s,q});}
   if(p.ep>=0&&(pawn_attacks(us,s)&bit(p.ep)))add({s,p.ep,NO_PIECE,true,false});
   continue;
  }
  Bitboard dest=t==KNIGHT?knight_attacks(s):t==BISHOP?bishop_attacks(s,occ):t==ROOK?rook_attacks(s,occ):t==QUEEN?queen_attacks(s,occ):king_attacks(s);
  dest&=~own;
  while(dest){int q=pop_lsb(dest);add({s,q});}
 }
 const int k=p.king_square(us);
 if(stage!=Stage::CAPTURES&&k>=0&&!side_in_check){
  if(us==WHITE&&k==4){
   if((p.castling&1)&&!p.board[5]&&!p.board[6]&&!p.attacked(5,them)&&!p.attacked(6,them)&&p.board[7]==WR)add({4,6,NO_PIECE,false,true});
   if((p.castling&2)&&!p.board[1]&&!p.board[2]&&!p.board[3]&&!p.attacked(3,them)&&!p.attacked(2,them)&&p.board[0]==WR)add({4,2,NO_PIECE,false,true});
  } else if(us==BLACK&&k==60){
   if((p.castling&4)&&!p.board[61]&&!p.board[62]&&!p.attacked(61,them)&&!p.attacked(62,them)&&p.board[63]==BR)add({60,62,NO_PIECE,false,true});
   if((p.castling&8)&&!p.board[57]&&!p.board[58]&&!p.board[59]&&!p.attacked(59,them)&&!p.attacked(58,them)&&p.board[56]==BR)add({60,58,NO_PIECE,false,true});
  }
 }
}
Bitboard pinned_pieces(const Position& p,Color us,Square king_sq){
 if(king_sq<0)return 0;
 const Color them=~us;
 Bitboard pinned=0;
 // Scan each ray from the king. A pin exists only when exactly one
 // friendly piece separates the king from a compatible enemy slider.
 constexpr int directions[8][2]={{1,0},{-1,0},{0,1},{0,-1},{1,1},{1,-1},{-1,1},{-1,-1}};
 for(const auto& direction:directions){
  const int df=direction[0],dr=direction[1];
  int f=file_of(king_sq)+df,r=rank_of(king_sq)+dr;
  Square candidate=-1;
  while(f>=0&&f<8&&r>=0&&r<8){
   const Square sq=make_square(f,r);
   const Piece pc=p.board[sq];
   if(pc){
    if(candidate<0){
     if(color_of(pc)!=us)break;
     candidate=sq;
    }else{
     if(color_of(pc)==them){
      const PieceType type=type_of(pc);
      const bool diagonal=df!=0&&dr!=0;
      if(type==QUEEN||(diagonal&&type==BISHOP)||(!diagonal&&type==ROOK))
       pinned|=bit(candidate);
     }
     break;
    }
   }
   f+=df;r+=dr;
  }
 }
 return pinned;
}
void generate_stage(Position& p,MoveList& out,Stage stage){
 out.clear();
 const Color us=p.side;
 const Square king_sq=p.king_square(us);
 const bool side_in_check=p.in_check(us);
 const Bitboard pinned=pinned_pieces(p,us,king_sq);
 MoveList candidates;
 pseudo(p,candidates,stage,side_in_check);
 for(const Move& m:candidates){
  const bool needs_full_check=side_in_check||m.from==king_sq||m.ep||(pinned&bit(m.from));
  if(!needs_full_check){out.push_back(m);continue;}
  StateInfo st;
  if(!p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))continue;
  const bool legal=!p.in_check(~p.side);
  p.unmake_move(st);
  if(legal)out.push_back(m);
 }
}
}
void generate_legal(Position& p,MoveList& out){generate_stage(p,out,Stage::ALL);}
void generate_captures(Position& p,MoveList& out){generate_stage(p,out,Stage::CAPTURES);}
void generate_quiets(Position& p,MoveList& out){generate_stage(p,out,Stage::QUIETS);}
void generate_legal(Position& p,std::vector<Move>& out){MoveList list;generate_legal(p,list);out.assign(list.begin(),list.end());}
void generate_captures(Position& p,std::vector<Move>& out){MoveList list;generate_captures(p,list);out.assign(list.begin(),list.end());}
void generate_quiets(Position& p,std::vector<Move>& out){MoveList list;generate_quiets(p,list);out.assign(list.begin(),list.end());}
std::string move_to_uci(const Move& m){std::string s=square_name(m.from)+square_name(m.to);if(m.promotion!=NO_PIECE){char c='q';switch(m.promotion){case KNIGHT:c='n';break;case BISHOP:c='b';break;case ROOK:c='r';break;case QUEEN:c='q';break;default:return {};}s+=c;}return s;}
bool parse_uci_move(Position& p,const std::string& text,Move& out){if(text.size()!=4&&text.size()!=5)return false;MoveList legal;generate_legal(p,legal);for(const Move& m:legal)if(move_to_uci(m)==text){out=m;return true;}return false;}
bool insufficient_material(const Position& p){int minors=0,bishop_color=-1;bool bishops_same_color=true,only_bishops=true;for(int s=0;s<64;s++){Piece pc=p.board[s];if(!pc)continue;PieceType t=type_of(pc);if(t==PAWN||t==ROOK||t==QUEEN)return false;if(t==BISHOP){++minors;int c=(file_of(s)+rank_of(s))&1;if(bishop_color<0)bishop_color=c;else if(bishop_color!=c)bishops_same_color=false;}else if(t==KNIGHT){++minors;only_bishops=false;}}if(minors<=1)return true;return only_bishops&&bishops_same_color;}
std::uint64_t perft(Position& p,int d){if(d==0)return 1;MoveList moves;generate_legal(p,moves);if(d==1)return moves.size();std::uint64_t n=0;for(const auto& m:moves){StateInfo st;p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle);n+=perft(p,d-1);p.unmake_move(st);}return n;}
}
