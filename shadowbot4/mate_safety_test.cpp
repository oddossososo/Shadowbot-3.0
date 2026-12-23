#include "movegen.hpp"
#include "attacks.hpp"
#include <iostream>
int main(){
 sb::init_attacks();sb::init_zobrist();
 sb::Position p;
 p.set_fen("rnb2knr/ppQp1ppp/8/8/8/8/PPP1K1PP/RNB3q1 b - - 0 10");
 sb::Move m;
 if(!sb::parse_uci_move(p,"g1h1",m)){std::cout<<"Qxh1 unavailable\\n";return 1;}
 sb::StateInfo a;p.make_move(m.from,m.to,m.promotion,a,m.ep,m.castle);
 if(!sb::parse_uci_move(p,"c7d8",m)){std::cout<<"Qd8 unavailable after Qxh1\\n";return 1;}
 sb::StateInfo b;p.make_move(m.from,m.to,m.promotion,b,m.ep,m.castle);
 sb::MoveList replies;sb::generate_legal(p,replies);
 std::cout<<"FEN after Qd8: "<<p.fen()<<"\\n";
 std::cout<<"Black in check: "<<p.in_check(p.side)<<", king square: "<<sb::square_name(p.king_square(sb::BLACK))<<", replies: "<<replies.size()<<"\\n";
 for(const auto& x:replies)std::cout<<sb::move_to_uci(x)<<"\\n";
 return 1;
}
