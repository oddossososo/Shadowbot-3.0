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
    sb4::Limits limits;limits.depth=3;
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
    const std::string fen="r3kb1r/ppp1nppp/2p5/4p1B1/8/8/PPP1qPPP/RN4K1 b kq - 1 10";
    sb::Position root;
    if(!root.set_fen(fen)){std::cerr<<"Invalid Qe1# regression FEN\\n";return false;}
    sb4::Limits limits;limits.depth=1;
    if(limited){limits.strength_limit=true;limits.node_limit=1;limits.strength_tolerance_cp=3000;}
    const auto result=engine.search(root,limits);
    const auto move=sb::move_to_uci(result.best);
    std::cout<<(limited?"Limited strength":"Full strength")<<" mate-in-one -> "<<move<<"\\n";
    sb::Position child=root;
    if(move.empty()||!play(child,move.c_str())||!child.in_check(child.side)){
        std::cerr<<"Engine did not choose a checking move in the mate-in-one position\\n";return false;
    }
    sb::MoveList replies;sb::generate_legal(child,replies);
    if(!replies.empty()){std::cerr<<"Engine's selected checking move was not checkmate: "<<move<<"\\n";return false;}
    return true;
}

}


bool randomized_search_legality(sb4::Engine& engine){
    sb::Position p;
    if(!p.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"))return false;
    std::uint32_t rng=0x5A17B07u;
    for(int ply=0;ply<16;++ply){
        sb::MoveList legal;sb::generate_legal(p,legal);
        if(legal.empty())break;
        sb4::Limits limits;limits.depth=3;
        const std::string root_fen=p.fen();
        const auto result=engine.search(p,limits);
        if(p.fen()!=root_fen){
            std::cerr<<"Search mutated the caller's root position at ply "<<ply<<"\n";
            return false;
        }
        bool found=false;
        for(const auto& move:legal)if(move==result.best){found=true;break;}
        if(!found){
            std::cerr<<"Search legality regression at generated position "<<ply
                     <<": returned "<<sb::move_to_uci(result.best)<<"\n";
            return false;
        }
        rng=rng*1664525u+1013904223u;
        const auto& chosen=legal[static_cast<int>(rng%static_cast<std::uint32_t>(legal.size()))];
        sb::StateInfo st;
        if(!p.make_move(chosen.from,chosen.to,chosen.promotion,st,chosen.ep,chosen.castle)){
            std::cerr<<"Generated legal move failed to apply at ply "<<ply<<"\n";
            return false;
        }
    }
    std::cout<<"16-position search-legality and root-state regression passed\n";
    return true;
}

bool check_passed_pawn_conversion(sb4::Engine& engine){
    // Minimal endgame regression based on the drawn game: Black has one
    // clear passed pawn against a lone king and must advance it.
    sb::Position p;
    if(!p.set_fen("6k1/8/8/8/8/5p2/8/1K6 b - - 0 25")){
        std::cerr<<"Invalid passed-pawn conversion regression FEN\\n";return false;
    }
    sb4::Limits limits;limits.depth=5;
    const auto result=engine.search(p,limits);
    const auto move=sb::move_to_uci(result.best);
    std::cout<<"Passed-pawn conversion -> "<<move
             <<" (depth "<<result.depth<<", nodes "<<result.nodes<<")\\n";
    if(result.best.from<0 || result.best.to<0 ||
       sb::type_of(p.board[result.best.from])!=sb::PAWN ||
       sb::rank_of(result.best.to)!=sb::rank_of(result.best.from)-1){
        std::cerr<<"Engine failed to advance its only clear passed pawn; selected "<<move<<"\\n";
        return false;
    }
    return true;
}


bool check_repetition_history(sb4::Engine& engine){
    sb::Position root;
    if(!root.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"))return false;
    sb::MoveList legal;sb::generate_legal(root,legal);
    sb4::Limits limits;limits.depth=3;
    for(const auto& move:legal){
        sb::Position child=root;sb::StateInfo st;
        if(!child.make_move(move.from,move.to,move.promotion,st,move.ep,move.castle))return false;
        // Two earlier occurrences mean every root move is an immediate draw.
        limits.repetition_keys.push_back(child.key);
        limits.repetition_keys.push_back(child.key);
    }
    const auto result=engine.search(root,limits);
    if(result.score!=0){
        std::cerr<<"Search failed to score repeated root continuations as draws: "<<result.score<<"\\n";
        return false;
    }
    std::cout<<"Search-path repetition regression passed\\n";
    return true;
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
    std::cerr<<"mate-safety: before/full"<<std::endl; ok=check_root_safety(engine,before,false)&&ok;
    std::cerr<<"mate-safety: before/limited"<<std::endl; ok=check_root_safety(engine,before,true)&&ok;
    std::cerr<<"mate-safety: after/full"<<std::endl; ok=check_root_safety(engine,after,false)&&ok;
    std::cerr<<"mate-safety: after/limited"<<std::endl; ok=check_root_safety(engine,after,true)&&ok;
    std::cerr<<"mate-safety: mate-first/full"<<std::endl; ok=check_mate_first(engine,false)&&ok;
    std::cerr<<"mate-safety: mate-first/limited"<<std::endl; ok=check_mate_first(engine,true)&&ok;
    std::cerr<<"mate-safety: randomized legality"<<std::endl; ok=randomized_search_legality(engine)&&ok;
    std::cerr<<"mate-safety: passed pawn"<<std::endl; ok=check_passed_pawn_conversion(engine)&&ok;
    std::cerr<<"mate-safety: repetition"<<std::endl; ok=check_repetition_history(engine)&&ok;
    return ok?0:1;
}
