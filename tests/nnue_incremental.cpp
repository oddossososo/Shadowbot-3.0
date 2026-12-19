#include "nnue.hpp"
#include "movegen.hpp"
#include "attacks.hpp"
#include <algorithm>
#include <cstdint>
#include <iostream>
#include <string>
#include <vector>
using namespace shadowbot::nnue;
static bool check_case(Network& net,const std::string& fen,const std::string& uci){
 sb::Position p;if(!p.set_fen(fen))return false;
 sb::init_attacks();
 Accumulator incremental{};refresh(net,p,incremental);
 sb::Move m;if(!sb::parse_uci_move(p,uci,m)){std::cerr<<"illegal test move "<<uci<<"\n";return false;}
 const Accumulator prior=incremental;const MoveDelta delta=prepare_move(p,m);sb::StateInfo st;
 if(!p.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle))return false;
 apply_move(net,p,m,delta,incremental);
 Accumulator full{};refresh(net,p,full);
 if(incremental.white!=full.white||incremental.black!=full.black){std::cerr<<"accumulator mismatch after "<<uci<<"\n";return false;}
 const int fast=evaluate(net,p,&incremental),slow=evaluate(net,p,&full);
 if(fast!=slow){std::cerr<<"evaluation diff "<<fast-slow<<" after "<<uci<<"\n";return false;}
 p.unmake_move(st);incremental=prior;
 Accumulator restored{};refresh(net,p,restored);
 if(incremental.white!=restored.white||incremental.black!=restored.black)return false;
 return true;
}
int main(){
 sb::init_attacks();sb::init_zobrist();
 Network n;n.loaded=true;n.format=Network::Format::Bucketed2;
 n.feature_weights.resize(static_cast<std::size_t>(FEATURES)*ACC_SIZE);
 for(std::size_t i=0;i<n.feature_weights.size();++i)n.feature_weights[i]=static_cast<std::int16_t>(int((i*17+i/31)%7)-3);
 for(int i=0;i<ACC_SIZE;++i)n.feature_bias[i]=static_cast<std::int16_t>((i%5)-2);
 for(int i=0;i<32;++i){n.hidden_bias[i]=i-16;n.final_weights[i]=static_cast<std::int16_t>((i%9)-4);}
 n.hidden_weights.resize(512*32);for(std::size_t i=0;i<n.hidden_weights.size();++i)n.hidden_weights[i]=static_cast<std::int8_t>(int(i%5)-2);
 const std::vector<std::pair<std::string,std::string>> cases={
  {"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1","e2e4"},
  {"r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1","e1g1"},
  {"4k3/P7/8/8/8/8/8/4K3 w - - 0 1","a7a8q"},
  {"4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1","e5d6"},
  {"r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1","e1c1"},
  {"4k3/8/8/8/8/8/K7/8 w - - 0 1","a2a3"},
  {"4k3/8/8/8/8/8/8/3K4 w - - 0 1","d1e1"}
 };
 for(const auto& c:cases)if(!check_case(n,c.first,c.second))return 1;
 std::cout<<"NNUE incremental/full-refresh equivalence: diff == 0 across "<<cases.size()<<" cases\n";
}
