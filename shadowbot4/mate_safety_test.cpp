#include "engine.hpp"
#include "attacks.hpp"
#include <iostream>
int main(){
 sb::init_attacks();sb::init_zobrist();
 sb::Position root;root.set_fen("rnb2knr/ppQp1ppp/8/8/8/8/PPP1K1PP/RNB3q1 b - - 0 10");
 sb::Position bait=root;sb::Move m;sb::parse_uci_move(bait,"g1h1",m);sb::StateInfo a;bait.make_move(m.from,m.to,m.promotion,a,m.ep,m.castle);
 sb::Position knight=root;sb::parse_uci_move(knight,"g8e7",m);sb::StateInfo b;knight.make_move(m.from,m.to,m.promotion,b,m.ep,m.castle);
 std::cout<<"opponent_has_mate_in_1 after ...Qxh1 = "<<sb4::opponent_has_mate_in_1(bait)<<"\\n";
 std::cout<<"opponent_has_mate_in_1 after ...Ne7 = "<<sb4::opponent_has_mate_in_1(knight)<<"\\n";
 return 1;
}
