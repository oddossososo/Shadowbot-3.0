#include "nnue.hpp"
#include "movegen.hpp"
#include <algorithm>
#include <cstring>
#include <fstream>
#if defined(__SSE2__)
#include <emmintrin.h>
#endif
#if defined(__ARM_NEON)
#include <arm_neon.h>
#endif
namespace shadowbot::nnue {
namespace {
template<class T> bool read(std::ifstream& f,T* p,std::size_t n){f.read(reinterpret_cast<char*>(p),static_cast<std::streamsize>(n*sizeof(T)));return bool(f);}
void add(std::array<std::int16_t,256>& a,const std::int16_t* w,int sign){
 for(int i=0;i<256;++i)
  a[i]=static_cast<std::int16_t>(std::clamp<int>(int(a[i])+sign*int(w[i]),-30000,30000));
}
std::int64_t dot(const std::int16_t* a,const std::int16_t* b,int n){
 std::int64_t sum=0; for(int i=0;i<n;++i) sum+=static_cast<std::int32_t>(a[i])*b[i]; return sum;
}
int legacy(const Network& n,const sb::Position& p){
 std::array<int32_t,32>a{};for(int i=0;i<32;++i)a[i]=int32_t(n.legacy_hidden_bias[i])*256;
 bool w=p.sideToMove()==sb::WHITE;
 for(int s=0;s<64;++s){auto pc=p.at(s);if(pc==sb::EMPTY)continue;int t=int(pc.type());bool own=(pc.color()==sb::WHITE)==w;int sq=w?s:s^56;auto off=(std::size_t((own?0:6)+t)*64+sq)*32;for(int j=0;j<32;++j)a[j]+=n.legacy_input_weights[off+j];}
 int64_t out=0;for(int j=0;j<32;++j)out+=int64_t(std::clamp(a[j]/256,0,127))*n.legacy_output_weights[j];
 return std::clamp(int(out/256)+n.output_bias,-12000,12000);
}
}
bool load(Network& n,const std::string& path){
 std::ifstream f(path,std::ios::binary);if(!f)return false;char magic[8]{};if(!read(f,magic,8))return false;
 Network x;uint32_t in=0,h=0,l=0,o=0;
 if(std::memcmp(magic,"SBNNUE1",7)==0){if(!read(f,&in,1)||!read(f,&h,1)||!read(f,&x.output_bias,1)||in!=768||h!=32)return false;
 x.legacy_input_weights.resize(768u*32u);if(!read(f,x.legacy_hidden_bias.data(),32)||!read(f,x.legacy_input_weights.data(),x.legacy_input_weights.size())||!read(f,x.legacy_output_weights.data(),32)||f.peek()!=EOF)return false;x.format=Network::Format::Legacy1;
 }else if(std::memcmp(magic,"SBNNUE2",7)==0){if(!read(f,&in,1)||!read(f,&h,1)||!read(f,&l,1)||!read(f,&o,1)||!read(f,&x.output_bias,1)||in!=FEATURES||h!=256||l!=32||o!=1)return false;
 x.feature_weights.resize(std::size_t(FEATURES)*256);x.hidden_weights.resize(512u*32u);
 if(!read(f,x.feature_bias.data(),256)||!read(f,x.feature_weights.data(),x.feature_weights.size())||!read(f,x.hidden_bias.data(),32)||!read(f,x.hidden_weights.data(),x.hidden_weights.size())||!read(f,&x.final_bias,1)||!read(f,x.final_weights.data(),32)||f.peek()!=EOF)return false;x.format=Network::Format::Bucketed2;
 }else return false;x.loaded=true;n=std::move(x);return true;
}
int king_bucket(const sb::Position& p,sb::Color c){int k=p.king_square(c);if(k<0)return 0;int f=std::min(sb::file_of(k),7-sb::file_of(k));int r=sb::rank_of(k);return std::min(4,r*5/8)*2+(f>=2);}
int feature_index(const sb::Position& p,sb::Square s,sb::Color c){auto pc=p.at(s);if(pc==sb::EMPTY)return -1;int k=p.king_square(c),f=sb::file_of(s),r=sb::rank_of(s);if(k>=0&&sb::file_of(k)>=4)f=7-f;return king_bucket(p,c)*768+((pc.color()==c?0:6)+int(pc.type()))*64+r*8+f;}
MoveDelta prepare_move(const sb::Position& p,const sb::Move& m){
 MoveDelta d; d.squares={m.from,m.to,-1,-1}; d.old_features[0].fill(-1); d.old_features[1].fill(-1);
 if(m.ep)d.squares[2]=m.to+(p.sideToMove()==sb::WHITE?-8:8);
 if(m.castle){d.squares[2]=m.from+(m.to>m.from?3:-4);d.squares[3]=m.from+(m.to>m.from?1:-1);}
 for(int i=0;i<4;++i){int sq=d.squares[i];if(sq<0||sq>=64)continue;d.old_pieces[i]=p.board[sq];if(d.old_pieces[i]!=sb::EMPTY){d.old_features[0][i]=feature_index(p,sq,sb::WHITE);d.old_features[1][i]=feature_index(p,sq,sb::BLACK);}}
 d.old_bucket={king_bucket(p,sb::WHITE),king_bucket(p,sb::BLACK)};
 d.old_mirror={p.king_square(sb::WHITE)>=0&&sb::file_of(p.king_square(sb::WHITE))>=4,p.king_square(sb::BLACK)>=0&&sb::file_of(p.king_square(sb::BLACK))>=4};
 return d;
}
void apply_move(const Network& n,const sb::Position& p,const sb::Move&,const MoveDelta& d,Accumulator& a){
 for(int side=0;side<2;++side){sb::Color c=side==0?sb::WHITE:sb::BLACK;int k=p.king_square(c);int mirror=k>=0&&sb::file_of(k)>=4;
  if(d.old_bucket[side]!=king_bucket(p,c)||d.old_mirror[side]!=mirror){refresh_perspective(n,p,c,a);continue;}
  for(int i=0;i<4;++i){int sq=d.squares[i];if(sq<0||sq>=64)continue;
   if(d.old_pieces[i]!=sb::EMPTY)update_piece(n,a,c,d.old_features[side][i],-1);
   if(p.board[sq]!=sb::EMPTY)update_piece(n,a,c,feature_index(p,sq,c),1);
  }
 }
}
void refresh_perspective(const Network& n,const sb::Position& p,sb::Color c,Accumulator& a){
 auto& dst=c==sb::WHITE?a.white:a.black; dst.fill(0);
 if(!n.loaded||n.format!=Network::Format::Bucketed2)return;
 dst=n.feature_bias;
 for(int s=0;s<64;++s)if(p.at(s)!=sb::EMPTY)
  add(dst,n.feature_weights.data()+std::size_t(feature_index(p,s,c))*256,1);
}
void refresh(const Network& n,const sb::Position& p,Accumulator& a){
 refresh_perspective(n,p,sb::WHITE,a); refresh_perspective(n,p,sb::BLACK,a);
}
void update_piece(const Network& n,Accumulator& a,sb::Color c,int f,int sign){if(!n.loaded||n.format!=Network::Format::Bucketed2||f<0||f>=FEATURES)return;add(c==sb::WHITE?a.white:a.black,n.feature_weights.data()+std::size_t(f)*256,sign);}
int evaluate(const Network& n,const sb::Position& p,const Accumulator* given){if(!n.loaded)return 0;if(n.format==Network::Format::Legacy1)return legacy(n,p);Accumulator local;const Accumulator* a=given;if(!a){refresh(n,p,local);a=&local;}
 bool white=p.sideToMove()==sb::WHITE;std::array<int16_t,512> in{};auto& stm=white?a->white:a->black;auto& nstm=white?a->black:a->white;
 for(int i=0;i<256;++i){in[i]=std::clamp<int>(stm[i],0,127);in[256+i]=std::clamp<int>(nstm[i],0,127);}
 std::array<int16_t,32> hidden{};for(int h=0;h<32;++h){int64_t sum=n.hidden_bias[h];auto w=n.hidden_weights.data()+h*512;for(int i=0;i<512;++i)sum+=int32_t(in[i])*w[i];hidden[h]=std::clamp<int64_t>(sum/64,0,127);}
 return std::clamp(int(dot(hidden.data(),n.final_weights.data(),32)/256)+n.final_bias+n.output_bias,-12000,12000);
}
}
