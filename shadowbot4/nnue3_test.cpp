#include "nnue3.hpp"
#include "movegen.hpp"
#include "attacks.hpp"
#include <iostream>
#include <vector>
using namespace shadowbot::nnue3;
int main() {
    sb::init_attacks(); sb::init_zobrist();
    Network n; n.loaded=true;
    n.feature_weights.resize(std::size_t(FEATURES)*ACC_SIZE);
    for(std::size_t i=0;i<n.feature_weights.size();++i)
        n.feature_weights[i]=static_cast<std::int16_t>(int(i%5)-2);
    for(int i=0;i<ACC_SIZE;++i) n.feature_bias[i]=static_cast<std::int16_t>(i%7-3);
    for(std::size_t i=0;i<n.output_weights.size();++i)
        n.output_weights[i]=static_cast<std::int8_t>(int(i%7)-3);
    Network cold=n;
    if(!simd_parity_test()){std::cerr<<"scalar/SIMD parity failure\n";return 6;}
    const std::vector<std::pair<std::string,std::string>> cases={
      {"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1","e2e4"},
      {"r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1","e1g1"},
      {"4k3/P7/8/8/8/8/8/4K3 w - - 0 1","a7a8q"},
      {"4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1","e5d6"},
      {"r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1","e1c1"}
    };
    for(const auto& item:cases) {
        sb::Position before;
        if(!before.set_fen(item.first)) { std::cerr<<"FEN setup failed: "<<item.first<<"\\n"; return 1; }
        Accumulator incremental{}; refresh(n,before,incremental);
        sb::Move m;
        if(!sb::parse_uci_move(before,item.second,m)) { std::cerr<<"move parse failed: "<<item.second<<"\\n"; return 2; }
        sb::StateInfo state;
        sb::Position after=before;
        if(!after.make_move(m.from,m.to,m.promotion,state,m.ep,m.castle)) { std::cerr<<"move application failed: "<<item.second<<"\\n"; return 3; }
        update(n,before,after,incremental);
        Accumulator full{}; refresh(cold,after,full);
        if(incremental.white!=full.white||incremental.black!=full.black) {
            std::cerr<<"incremental/full refresh mismatch: "<<item.second<<"\n"; return 4;
        }
        if(evaluate(n,after,&incremental)!=evaluate(cold,after,&full)) { std::cerr<<"evaluation mismatch: "<<item.second<<"\\n"; return 5; }
    }
    std::cout<<"SBNNUE3 scalar correctness checks passed\n";
}
