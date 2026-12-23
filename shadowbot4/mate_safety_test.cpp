#include "engine.hpp"
#include "attacks.hpp"
#include <iostream>
#include <string>

namespace {
bool expect_ne7(sb4::Engine& engine,const std::string& fen,bool limited){
    sb::Position p;
    if(!p.set_fen(fen)){std::cerr<<"Invalid regression FEN: "<<fen<<"\n";return false;}
    sb4::Limits limits;
    limits.depth=5;
    if(limited){limits.strength_limit=true;limits.node_limit=20;limits.strength_tolerance_cp=300;}
    const auto result=engine.search(p,limits);
    const auto move=sb::move_to_uci(result.best);
    std::cout<<(limited?"Elo 400":"Full strength")<<" -> "<<move
             <<" (depth "<<result.depth<<", nodes "<<result.nodes<<")\n";
    if(move!="g8e7"){
        std::cerr<<"Expected ...Ne7 (g8e7), got "<<move<<"\n";
        return false;
    }
    return true;
}
}

int main(){
    sb::init_attacks();
    sb::init_zobrist();
    const std::string after="rnb2knr/ppQp1ppp/8/8/8/8/PPP1K1PP/RNB3q1 b - - 0 10";
    sb::Position p;
    if(!p.set_fen(after))return 2;
    sb::Move bait;
    if(!sb::parse_uci_move(p,"g1h1",bait)){std::cerr<<"Qxh1 bait move is not legal\\n";return 3;}
    sb::StateInfo bait_state;
    p.make_move(bait.from,bait.to,bait.promotion,bait_state,bait.ep,bait.castle);
    sb::Move mate;
    if(!sb::parse_uci_move(p,"c7d8",mate)){std::cerr<<"Qd8 is not a legal reply after Qxh1\\n";return 4;}
    sb::StateInfo mate_state;
    p.make_move(mate.from,mate.to,mate.promotion,mate_state,mate.ep,mate.castle);
    sb::MoveList replies;sb::generate_legal(p,replies);
    const bool mate=p.in_check(p.side)&&replies.empty();
    std::cout<<"After ...Qxh1 Qd8: check="<<p.in_check(p.side)<<" legal replies="<<replies.size()<<"\\n";
    for(const auto& m:replies)std::cout<<"reply "<<sb::move_to_uci(m)<<"\\n";
    if(!mate){std::cerr<<"Supplied Qd8# sequence is not checkmate in this position\\n";return 1;}
    return 0;
}
