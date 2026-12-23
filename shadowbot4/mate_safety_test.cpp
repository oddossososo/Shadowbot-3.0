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
    const std::string before="rnb2knr/pppp1ppp/8/4Q3/8/8/PPP1K1PP/RNB3q1 b - - 1 9";
    const std::string after ="rnb2knr/ppQp1ppp/8/8/8/8/PPP1K1PP/RNB3q1 b - - 0 10";
    sb4::Engine engine;
    bool ok=true;
    ok=expect_ne7(engine,before,false)&&ok;
    ok=expect_ne7(engine,before,true)&&ok;
    ok=expect_ne7(engine,after,false)&&ok;
    ok=expect_ne7(engine,after,true)&&ok;
    return ok?0:1;
}
