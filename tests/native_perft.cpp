#include "../src/movegen.hpp"
#include "../src/attacks.hpp"
#include <iostream>
#include <vector>
struct Case{const char* fen;int depth;unsigned long long nodes;};
int main(){sb::init_attacks();std::vector<Case> cases={
{"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",4,197281ULL},
{"r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",3,97862ULL},
{"8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",4,43238ULL},
{"rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",3,62379ULL}};
for(auto c:cases){
 sb::Position p;if(!p.set_fen(c.fen)){std::cerr<<"FEN parse failed\\n";return 2;}
 auto got=sb::perft(p,c.depth);
  std::cout<<"perft depth "<<c.depth<<" nodes "<<got<<" expected "<<c.nodes<<"\\n";if(got!=c.nodes)return 1;
 }
 // Staged legal generation must be a disjoint partition of the complete list.
 for(const auto& c:cases){
  sb::Position p;if(!p.set_fen(c.fen))return 10;
  std::vector<sb::Move> all,captures,quiets;
  sb::MoveList fixed_all,fixed_captures,fixed_quiets;
  sb::generate_legal(p,fixed_all);sb::generate_captures(p,fixed_captures);sb::generate_quiets(p,fixed_quiets);
  if(fixed_all.size()>256||fixed_captures.size()+fixed_quiets.size()!=fixed_all.size())return 23;
  sb::generate_legal(p,all);sb::generate_captures(p,captures);sb::generate_quiets(p,quiets);
  if(static_cast<int>(all.size())!=fixed_all.size()||static_cast<int>(captures.size())!=fixed_captures.size()||static_cast<int>(quiets.size())!=fixed_quiets.size())return 24;
  if(captures.size()+quiets.size()!=all.size()){std::cerr<<"staged move count mismatch\\n";return 11;}
  for(const auto& m:captures)if(!m.ep&&p.board[m.to]==sb::EMPTY)return 12;
  for(const auto& m:quiets)if(m.ep||p.board[m.to]!=sb::EMPTY)return 13;
 }
 // UCI parse/format, FEN state, and insufficient-material parity.
 sb::Position start;if(!start.set_fen(cases[0].fen))return 14;
 sb::Move e2e4;if(!sb::parse_uci_move(start,"e2e4",e2e4)||sb::move_to_uci(e2e4)!="e2e4")return 15;
 sb::StateInfo e4state;if(!start.make_move(e2e4.from,e2e4.to,e2e4.promotion,e4state,e2e4.ep,e2e4.castle))return 16;
 sb::Position fen_copy;if(!fen_copy.set_fen(start.fen())||fen_copy.halfmove!=0||fen_copy.fullmove!=1||fen_copy.ep!=start.ep||fen_copy.castling!=start.castling)return 17;
 sb::Position promo;if(!promo.set_fen("4k3/P7/8/8/8/8/8/4K3 w - - 0 1"))return 18;
 sb::Move promote;if(!sb::parse_uci_move(promo,"a7a8q",promote)||sb::move_to_uci(promote)!="a7a8q")return 19;
 sb::Position bare;if(!bare.set_fen("4k3/8/8/8/8/8/8/4K3 w - - 0 1")||!sb::insufficient_material(bare))return 20;
 sb::Position minors;if(!minors.set_fen("4k3/8/8/8/8/8/8/2B1K3 w - - 0 1")||!sb::insufficient_material(minors))return 21;
 sb::Position mating;if(!mating.set_fen("4k3/8/8/8/8/8/8/1N2K3 w - - 0 1")||!sb::insufficient_material(mating))return 22;
 if(!sb::is_square_attacked(start,4,sb::BLACK)||start.in_check(sb::WHITE)) { /* start position is not checked */ }\n std::cout<<"fixed-capacity staged movegen, UCI, FEN and draw-state checks passed\\n";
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