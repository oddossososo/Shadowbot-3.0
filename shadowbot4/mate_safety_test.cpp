#include "engine.hpp"
#include "attacks.hpp"
#include <iostream>
#include <string>

namespace {
bool play(sb::Position& p,const char* uci){
    sb::Move m;if(!sb::parse_uci_move(p,uci,m))return false;
    sb::StateInfo st;return p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle);
}
bool check_root_safety(sb4::Engine& engine,const std::string& fen,bool limited){
    sb::Position root;
    if(!root.set_fen(fen)){std::cerr<<"Invalid regression FEN: "<<fen<<"\\n";return false;}
    sb4::Limits limits;limits.depth=5;
    if(limited){limits.strength_limit=true;limits.node_limit=20;limits.strength_tolerance_cp=300;}
    const auto result=engine.search(root,limits);
    const auto move=sb::move_to_uci(result.best);
    std::cout<<(limited?"Elo 400":"Full strength")<<" -> "<<move
             <<" (depth "<<result.depth<<", nodes "<<result.nodes<<")\\n";
    if(move.empty()||move=="g1h1"){std::cerr<<"Engine selected the poisoned ...Qxh1 move\\n";return false;}
    sb::Position child=root;
    if(!play(child,move.c_str())){std::cerr<<"Engine returned an illegal regression move\\n";return false;}
    if(sb4::opponent_has_mate_in_1(child)){
        std::cerr<<"Selected move "<<move<<" permits an immediate checkmate\\n";return false;
    }
    return true;
}
bool check_mate_first(sb4::Engine& engine,bool limited){
    const std::string fen="r3kb1r/ppp2ppp/2n1n3/4p1B1/8/8/ppp1qppp/RN4K1 b kq - 1 10";
    sb::Position root;
    if(!root.set_fen(fen)){std::cerr<<"Invalid Qe1# regression FEN\\n";return false;}
    sb4::Limits limits;limits.depth=1;
    if(limited){limits.strength_limit=true;limits.node_limit=1;limits.strength_tolerance_cp=3000;}
    const auto result=engine.search(root,limits);
    const auto move=sb::move_to_uci(result.best);
    std::cout<<(limited?"Limited strength":"Full strength")<<" mate-in-one -> "<<move<<"\\n";
    if(move!="e2e1"){std::cerr<<"Missed forced mate-in-one: expected e2e1 (Qe1#), got "<<move<<"\\n";return false;}
    sb::Position child=root;
    if(!play(child,"e2e1")||!child.in_check(child.side)){
        std::cerr<<"Qe1 did not give check in the regression position\\n";return false;
    }
    sb::MoveList replies;sb::generate_legal(child,replies);
    if(!replies.empty()){std::cerr<<"Qe1 was check, but not checkmate\\n";return false;}
    return true;
}

}

int main(){
    sb::init_attacks();sb::init_zobrist();
    const std::string before="rnb2knr/pppp1ppp/8/4Q3/8/8/PPP1K1PP/RNB3q1 b - - 1 9";
    const std::string after ="rnb2knr/ppQp1ppp/8/8/8/8/PPP1K1PP/RNB3q1 b - - 0 10";

    // In the supplied after-Qxc7 position, ...Qxh1 allows 11.Qd8#.
    // Importantly, ...Ne7 also leaves the same mate-in-one available, so it
    // is not a valid "safe move" expectation for this exact FEN.
    sb::Position bait; bait.set_fen(after);
    if(!play(bait,"g1h1")||!sb4::opponent_has_mate_in_1(bait)){
        std::cerr<<"Regression fixture no longer proves the ...Qxh1 mate bait\\n";return 1;
    }
    sb::Position knight;knight.set_fen(after);
    if(!play(knight,"g8e7")||!sb4::opponent_has_mate_in_1(knight)){
        std::cerr<<"Expected fixture fact changed: ...Ne7 should still allow the immediate mate\\n";return 1;
    }

    sb4::Engine engine;
    bool ok=true;
    ok=check_root_safety(engine,before,false)&&ok;
    ok=check_root_safety(engine,before,true)&&ok;
    ok=check_root_safety(engine,after,false)&&ok;
    ok=check_root_safety(engine,after,true)&&ok;
    ok=check_mate_first(engine,false)&&ok;
    ok=check_mate_first(engine,true)&&ok;
    return ok?0:1;
}
