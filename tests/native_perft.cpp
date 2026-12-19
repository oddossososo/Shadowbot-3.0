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
for(auto c:cases){sb::Position p;if(!p.set_fen(c.fen)){std::cerr<<"FEN parse failed\n";return 2;}auto got=sb::perft(p,c.depth);std::cout<<"perft depth "<<c.depth<<" nodes "<<got<<" expected "<<c.nodes<<"\n";if(got!=c.nodes)return 1;}return 0;}