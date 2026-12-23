#include "movegen.hpp"
#include "attacks.hpp"
#include <iostream>
int main(){
 sb::init_attacks();sb::init_zobrist();
 sb::Position p;
 if(!p.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"))return 2;
 const auto got=sb::perft(p,5);
 std::cout<<"startpos perft 5 = "<<got<<" (expected 4865609)\n";
 if(got!=4865609ULL)return 1;
 sb::Position k;
 if(!k.set_fen("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"))return 3;
 const auto kgot=sb::perft(k,4);
 std::cout<<"Kiwipete perft 4 = "<<kgot<<" (expected 4085603)\n";
 return kgot==4085603ULL?0:4;
}
