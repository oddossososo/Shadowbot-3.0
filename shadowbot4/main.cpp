#include "engine.hpp"
#include "attacks.hpp"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <iostream>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace {
sb::Position board;
sb4::Engine engine;
std::thread worker;
std::atomic<bool> searching{false};
void join_worker(){if(worker.joinable())worker.join();searching.store(false);}
void start_position(const std::vector<std::string>& t){
 std::size_t i=1;bool ok=false;
 if(i<t.size()&&t[i]=="startpos"){ok=board.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");++i;}
 else if(i<t.size()&&t[i]=="fen"){++i;std::string fen;while(i<t.size()&&t[i]!="moves"){if(!fen.empty())fen+=' ';fen+=t[i++];}ok=board.set_fen(fen);}
 if(!ok){std::cout<<"info string invalid position command\n";return;}
 if(i<t.size()&&t[i]=="moves"){++i;for(;i<t.size();++i){sb::Move m;if(!sb::parse_uci_move(board,t[i],m)){std::cout<<"info string illegal move "<<t[i]<<"\n";break;}sb::StateInfo st;board.make_move(m.from,m.to,m.promotion,st,m.ep,m.castle);}}
}
std::vector<std::string> split(const std::string& line){std::istringstream in(line);std::vector<std::string> v;std::string s;while(in>>s)v.push_back(s);return v;}
void go(const std::vector<std::string>& t){
 sb4::Limits l;
 for(std::size_t i=1;i<t.size();++i){
  auto number=[&](int& out){if(i+1<t.size()){try{out=std::stoi(t[++i]);}catch(...){out=0;}}};
  if(t[i]=="depth")number(l.depth);else if(t[i]=="movetime")number(l.movetime_ms);
  else if(t[i]=="wtime")number(l.wtime_ms);else if(t[i]=="btime")number(l.btime_ms);
  else if(t[i]=="winc")number(l.winc_ms);else if(t[i]=="binc")number(l.binc_ms);
  else if(t[i]=="infinite")l.depth=120;
 }
 const sb::Position root=board;searching.store(true);
 worker=std::thread([root,l](){auto r=engine.search(root,l);std::cout<<"info depth "<<r.depth<<" score cp "<<r.score<<" nodes "<<r.nodes<<"\n";std::cout<<"bestmove "<<(r.best.from<0?std::string("0000"):sb::move_to_uci(r.best))<<std::endl;searching.store(false);});
}
void bench(int depth){
 sb4::Limits limits;limits.depth=std::clamp(depth,1,20);
 const auto start=std::chrono::steady_clock::now();
 const auto result=engine.search(board,limits);
 const auto ms=std::max<std::int64_t>(1,std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-start).count());
 const auto nps=result.nodes*1000u/static_cast<std::uint64_t>(ms);
 std::cout<<"info string bench depth "<<result.depth<<" nodes "<<result.nodes<<" time "<<ms<<" nps "<<nps<<"\n";
 std::cout<<"bestmove "<<(result.best.from<0?std::string("0000"):sb::move_to_uci(result.best))<<std::endl;
}
}
int main(){
 sb::init_attacks();sb::init_zobrist();board.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
 std::string line;
 while(std::getline(std::cin,line)){
  const auto t=split(line);if(t.empty())continue;
  if(t[0]=="uci"){
   std::cout<<"id name Shadowbot 4.0\nid author oddossososo\noption name EvalFile type string default\nuciok"<<std::endl;
  }
  else if(t[0]=="setoption"){
   const auto pos=line.find("name EvalFile");
   const auto value=line.find("value",pos==std::string::npos?0:pos);
   if(pos!=std::string::npos){
    std::string path=value==std::string::npos?std::string{}:line.substr(value+5);
    while(!path.empty()&&path.front()==' ')path.erase(path.begin());
    engine.stop();join_worker();
    if(engine.set_eval_file(path))std::cout<<"info string "<<(path.empty()?"NNUE disabled; handcrafted fallback active":"loaded SBNNUE3 "+path)<<std::endl;
    else std::cout<<"info string failed to load SBNNUE3; previous evaluator retained"<<std::endl;
   }
  }
  else if(t[0]=="isready")std::cout<<"readyok"<<std::endl;
  else if(t[0]=="ucinewgame"){engine.stop();join_worker();engine.new_game();board.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");}
  else if(t[0]=="position"){engine.stop();join_worker();start_position(t);}
  else if(t[0]=="go"){
   engine.stop();join_worker();
   if(t.size()>=3&&t[1]=="perft"){int d=std::clamp(std::stoi(t[2]),0,8);auto copy=board;auto n=sb::perft(copy,d);std::cout<<"info string perft "<<d<<" nodes "<<n<<"\nbestmove 0000"<<std::endl;}
   else go(t);
  }
  else if(t[0]=="bench"){engine.stop();join_worker();int d=t.size()>1?std::stoi(t[1]):10;bench(d);}
  else if(t[0]=="perft"&&t.size()>1){engine.stop();join_worker();int d=std::clamp(std::stoi(t[1]),0,8);auto copy=board;std::cout<<"perft "<<d<<" "<<sb::perft(copy,d)<<std::endl;}
  else if(t[0]=="stop"){engine.stop();join_worker();}
  else if(t[0]=="quit"){engine.stop();join_worker();break;}
  else if(t[0]=="d")std::cout<<board.fen()<<std::endl;
 }
 engine.stop();join_worker();return 0;
}
