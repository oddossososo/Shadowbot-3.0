#include "../src/movegen.hpp"
#include "../src/attacks.hpp"
#include <iostream>
#include <vector>
struct Case{const char* fen;int depth;unsigned long long nodes;};
int main(){sb::init_attacks();std::vector<Case> cases={
{"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",4,197281ULL},
{"r3k2r/p1ppqpb1/bn2pnp1/2pP4/1p2P3/2N2N2/PPQBBPPP/R3K2R w KQkq - 0 1",3,97862ULL},
{"8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",4,43238ULL},
{"rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",3,62379ULL}};
for(auto c:cases){
 sb::Position p;if(!p.set_fen(c.fen)){std::cerr<<"FEN parse failed\\n";return 2;}
 auto got=sb::perft(p,c.depth);std::cout<<"perft depth "<<c.depth<<" nodes "<<got<<" expected "<<c.nodes<<"\\n";if(got!=c.nodes)return 1;
 }
 // Every generated root move must produce the same incremental keys as a
 // fresh FEN parse, and unmake must restore all three keys exactly.
 sb::Position root;if(!root.set_fen(cases[0].fen))return 2;
 const auto root_key=root.key,root_pawn=root.pawn_key,root_nonpawn=root.nonpawn_key;
 std::vector<sb::Move> moves;sb::generate_legal(root,moves);
 for(const auto& m:moves){
  sb::StateInfo st;if(!root.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))return 3;
  sb::Position rebuilt;if(!rebuilt.set_fen(root.fen()))return 4;
  if(root.key!=rebuilt.key||root.pawn_key!=rebuilt.pawn_key||root.nonpawn_key!=rebuilt.nonpawn_key){
   std::cerr<<"incremental key mismatch after move\\n";return 5;
  }
  root.unmake_move(st);
  if(root.key!=root_key||root.pawn_key!=root_pawn||root.nonpawn_key!=root_nonpawn){
   std::cerr<<"unmake did not restore keys\\n";return 6;
  }
 }
 sb::StateInfo null_state;root.make_null(null_state);
 sb::Position null_rebuilt;if(!null_rebuilt.set_fen(root.fen()))return 7;
 if(root.key!=null_rebuilt.key||root.pawn_key!=null_rebuilt.pawn_key||root.nonpawn_key!=null_rebuilt.nonpawn_key){
  std::cerr<<"incremental null key mismatch\\n";return 8;
 }
 root.unmake_null(null_state);
 if(root.key!=root_key||root.pawn_key!=root_pawn||root.nonpawn_key!=root_nonpawn)return 9;
 std::cout<<"incremental key and make/unmake checks passed\\n";
 return 0;
}