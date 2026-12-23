#include "nnue3.hpp"
#include "movegen.hpp"
#include "attacks.hpp"
#include <iostream>
#include <fstream>
#include <cstdio>
#include <vector>
using namespace shadowbot::nnue3;
int main(int argc, char** argv) {
    sb::init_attacks(); sb::init_zobrist();
#ifdef SHADOWBOT_HAS_EMBEDDED_NNUE3
    Network embedded_network;
    if (!load(embedded_network, "<embedded>") || !embedded_network.loaded ||
        embedded_network.feature_weights.size() != std::size_t(FEATURES) * ACC_SIZE) {
        std::cerr << "embedded SNN3 load failed\\n";
        return 10;
    }
#endif
    if (argc > 1) {
        Network roundtrip;
        sb::Position start;
        start.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
        if (!load(roundtrip, argv[1]) || !roundtrip.loaded || roundtrip.legacy2 ||
            roundtrip.feature_weights.size() != std::size_t(FEATURES) * ACC_SIZE) {
            std::cerr << "SNN3 exporter-to-C++ load round-trip failed\\n";
            return 9;
        }
        const int score = evaluate(roundtrip, start);
        std::cout << "SNN3 round-trip loaded; startpos score cp " << score << "\\n";
    }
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
    const char magic[8]={'S','B','N','N','U','E','2',0};
    const std::uint32_t in=7680,hidden=256,layer=32,outputs=1;
    const std::int32_t output_bias=0,final_bias=0;
    std::array<std::int16_t,256> legacy_fb{};
    std::vector<std::int16_t> legacy_fw(std::size_t(7680)*256);
    std::array<std::int32_t,32> legacy_hb{};
    std::vector<std::int8_t> legacy_hw(std::size_t(512)*32);
    std::array<std::int16_t,32> legacy_out{};
    const char* legacy_path="sbnnue2-compat-test.nnue";
    {
        std::ofstream out(legacy_path,std::ios::binary);
        out.write(magic,8);out.write(reinterpret_cast<const char*>(&in),4);
        out.write(reinterpret_cast<const char*>(&hidden),4);out.write(reinterpret_cast<const char*>(&layer),4);
        out.write(reinterpret_cast<const char*>(&outputs),4);out.write(reinterpret_cast<const char*>(&output_bias),4);
        out.write(reinterpret_cast<const char*>(legacy_fb.data()),legacy_fb.size()*sizeof(legacy_fb[0]));
        out.write(reinterpret_cast<const char*>(legacy_fw.data()),legacy_fw.size()*sizeof(legacy_fw[0]));
        out.write(reinterpret_cast<const char*>(legacy_hb.data()),legacy_hb.size()*sizeof(legacy_hb[0]));
        out.write(reinterpret_cast<const char*>(legacy_hw.data()),legacy_hw.size()*sizeof(legacy_hw[0]));
        out.write(reinterpret_cast<const char*>(&final_bias),4);
        out.write(reinterpret_cast<const char*>(legacy_out.data()),legacy_out.size()*sizeof(legacy_out[0]));
        if(!out){std::cerr<<"failed to write SBNNUE2 compatibility fixture\\n";return 7;}
    }
    Network legacy; sb::Position legacy_board;
    legacy_board.set_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
    const bool legacy_ok=load(legacy,legacy_path)&&legacy.loaded&&legacy.legacy2&&evaluate(legacy,legacy_board)==0;
    std::remove(legacy_path);
    if(!legacy_ok){std::cerr<<"SBNNUE2 compatibility load/evaluation failed\\n";return 8;}
    std::cout<<"SBNNUE3 scalar correctness checks passed\n";
}
