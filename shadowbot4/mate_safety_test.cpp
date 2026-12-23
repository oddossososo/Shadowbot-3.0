#include "engine.hpp"
#include "attacks.hpp"
#include <iostream>
#include <string>

namespace {
bool has_mate_in_one(sb::Position& p){
    sb::MoveList moves;sb::generate_legal(p,moves);
    for(const auto& m:moves){
        sb::StateInfo st;
        if(!p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))continue;
        bool mate=false;
        if(p.in_check(p.side)){sb::MoveList replies;sb::generate_legal(p,replies);mate=replies.empty();}
        p.unmake_move(st);
        if(mate)return true;
    }
    return false;
}
bool play(sb::Position& p,const char* uci){
    sb::Move m;if(!sb::parse_uci_move(p,uci,m))return false;
    sb::StateInfo st;return p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle);
}
bool check_position(sb4::Engine& engine,const std::string& fen,bool limited){
    sb::Position root;
    if(!root.set_fen(fen)){std::cerr<<"Invalid FEN: "<<fen<<"\\n";return false;}

    // Confirm the knight move is legal and does not allow an immediate mate.
    sb::Position knight_line=root;
    if(!play(knight_line,"g8e7")){std::cerr<<"...Ne7 is not legal in fixture\\n";return false;}
    if(has_mate_in_one(knight_line)){std::cerr<<"...Ne7 still allows mate-in-one\\n";return false;}

    // The poisoned queen capture must be detected as allowing mate-in-one.
    sb::Position bait_line=root;
    if(!play(bait_line,"g1h1")){std::cerr<<"...Qxh1 is not legal in fixture\\n";return false;}
    if(!has_mate_in_one(bait_line)){std::cerr<<"...Qxh1 did not expose a mate-in-one in fixture\\n";return false;}

    sb4::Limits limits;limits.depth=5;
    if(limited){limits.strength_limit=true;limits.node_limit=20;limits.strength_tolerance_cp=300;}
    const auto result=engine.search(root,limits);
    const auto move=sb::move_to_uci(result.best);
    std::cout<<(limited?"Elo 400":"Full strength")<<" -> "<<move
             <<" (depth "<<result.depth<<", nodes "<<result.nodes<<")\\n";
    if(move=="g1h1"){std::cerr<<"Engine selected poisoned ...Qxh1\\n";return false;}
    sb::Position chosen=root;
    if(!play(chosen,move.c_str())||has_mate_in_one(chosen)){
        std::cerr<<"Selected move "<<move<<" permits mate-in-one\\n";return false;
    }
    return true;
}
}

int main(){
    sb::init_attacks();sb::init_zobrist();
    const std::string before="rnb2knr/pppp1ppp/8/4Q3/8/8/PPP1K1PP/RNB3q1 b - - 1 9";
    const std::string after ="rnb2knr/ppQp1ppp/8/8/8/8/PPP1K1PP/RNB3q1 b - - 0 10";
    sb4::Engine engine;
    bool ok=true;
    ok=check_position(engine,before,false)&&ok;
    ok=check_position(engine,before,true)&&ok;
    ok=check_position(engine,after,false)&&ok;
    ok=check_position(engine,after,true)&&ok;
    return ok?0:1;
}
