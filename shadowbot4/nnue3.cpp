#include "nnue3.hpp"
#include <algorithm>
#include <array>
#include <cstring>
#include <fstream>
#include <sstream>

#ifdef SHADOWBOT_HAS_EMBEDDED_NNUE3
extern "C" {
extern const unsigned char shadowbot4_nnue3_start[];
extern const unsigned char shadowbot4_nnue3_end[];
}
#endif
#include <limits>
#include <bit>
#if defined(__x86_64__) || defined(__i386__) || defined(_M_X64) || defined(_M_IX86)
#define SB4_X86 1
#include <immintrin.h>
#else
#define SB4_X86 0
#endif
#if (defined(__GNUC__) || defined(__clang__)) && (defined(__x86_64__) || defined(__i386__))
#define SB4_HAS_AVX2_TARGET 1
#define SB4_TARGET_AVX2 __attribute__((target("avx2")))
#else
#define SB4_HAS_AVX2_TARGET 0
#define SB4_TARGET_AVX2
#endif
#if (defined(__GNUC__) || defined(__clang__)) && SB4_X86
#include <cpuid.h>
#endif
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
#include <arm_neon.h>
#endif

namespace shadowbot::nnue3 {
namespace {
template<class T> bool read_exact(std::istream& f, T* p, std::size_t count) {
    f.read(reinterpret_cast<char*>(p), static_cast<std::streamsize>(sizeof(T) * count));
    return static_cast<bool>(f);
}
int clamp_acc(std::int32_t v) {
    return std::clamp(v, int(std::numeric_limits<std::int16_t>::min()),
                         int(std::numeric_limits<std::int16_t>::max()));
}
int piece_count(const sb::Position& p) {
    int n = 0;
    for (int c = 0; c < 2; ++c)
        for (int t = 0; t < 6; ++t)
            n += std::popcount(static_cast<std::uint64_t>(p.piece_bb[c][t]));
    return n;
}
bool has_avx2() {
#if SB4_HAS_AVX2_TARGET
    unsigned a=0,b=0,c=0,d=0;
    if (!__get_cpuid(1, &a, &b, &c, &d) || !(c & bit_OSXSAVE) || !(c & bit_AVX)) return false;
    unsigned xcr0_lo=0, xcr0_hi=0;
    __asm__ volatile("xgetbv" : "=a"(xcr0_lo), "=d"(xcr0_hi) : "c"(0));
    if ((xcr0_lo & 0x6) != 0x6) return false;
    if (!__get_cpuid_count(7, 0, &a, &b, &c, &d)) return false;
    return (b & bit_AVX2) != 0;
#else
    return false;
#endif
}
void pairwise_scalar(const std::int16_t* acc, std::int16_t* out) {
    for (int i=0;i<PERSPECTIVE_OUTPUTS;++i) {
        const int a=std::clamp<int>(acc[i],0,QA);
        const int b=std::clamp<int>(acc[i+PERSPECTIVE_OUTPUTS],0,QA);
        out[i]=static_cast<std::int16_t>((a*b)>>8);
    }
}
#if SB4_HAS_AVX2_TARGET
SB4_TARGET_AVX2
void pairwise_avx2(const std::int16_t* acc, std::int16_t* out) {
    const __m256i zero=_mm256_setzero_si256();
    const __m256i cap=_mm256_set1_epi32(QA);
    for(int i=0;i<PERSPECTIVE_OUTPUTS;i+=8) {
        const __m128i al=_mm_loadu_si128(reinterpret_cast<const __m128i*>(acc+i));
        const __m128i bl=_mm_loadu_si128(reinterpret_cast<const __m128i*>(acc+i+PERSPECTIVE_OUTPUTS));
        __m256i a=_mm256_cvtepi16_epi32(al), b=_mm256_cvtepi16_epi32(bl);
        a=_mm256_min_epi32(_mm256_max_epi32(a,zero),cap);
        b=_mm256_min_epi32(_mm256_max_epi32(b,zero),cap);
        const __m256i p=_mm256_srli_epi32(_mm256_mullo_epi32(a,b),8);
        const __m128i packed=_mm_packus_epi32(_mm256_castsi256_si128(p),_mm256_extracti128_si256(p,1));
        _mm_storeu_si128(reinterpret_cast<__m128i*>(out+i),packed);
    }
}
SB4_TARGET_AVX2
std::int64_t dot_avx2(const std::int16_t* x,const std::int8_t* w,int n) {
    std::int64_t total=0;
    for(int i=0;i<n;i+=16) {
        __m128i wb=_mm_loadu_si128(reinterpret_cast<const __m128i*>(w+i));
        __m256i ww=_mm256_cvtepi8_epi16(wb);
        __m256i xx=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(x+i));
        __m256i prod=_mm256_madd_epi16(xx,ww);
        alignas(32) std::int32_t lanes[8];
        _mm256_store_si256(reinterpret_cast<__m256i*>(lanes),prod);
        for(int j=0;j<8;++j) total+=lanes[j];
    }
    return total;
}
#endif
#if SB4_X86
bool has_sse2() {
#if defined(__x86_64__) || defined(_M_X64)
    return true;
#elif defined(__GNUC__) || defined(__clang__)
    unsigned a=0,b=0,cc=0,d=0;
    return __get_cpuid(1,&a,&b,&cc,&d) && (d&bit_SSE2)!=0;
#else
    return false;
#endif
}
void pairwise_sse2(const std::int16_t* acc,std::int16_t* out) {
    const __m128i zero=_mm_setzero_si128(),cap=_mm_set1_epi16(QA);
    for(int i=0;i<PERSPECTIVE_OUTPUTS;i+=4) {
        __m128i a=_mm_loadl_epi64(reinterpret_cast<const __m128i*>(acc+i));
        __m128i b=_mm_loadl_epi64(reinterpret_cast<const __m128i*>(acc+i+PERSPECTIVE_OUTPUTS));
        a=_mm_min_epi16(_mm_max_epi16(a,zero),cap);
        b=_mm_min_epi16(_mm_max_epi16(b,zero),cap);
        alignas(16) std::int32_t av[4],bv[4],pv[4];
        const __m128i signa=_mm_cmpgt_epi16(zero,a),signb=_mm_cmpgt_epi16(zero,b);
        _mm_store_si128(reinterpret_cast<__m128i*>(av),_mm_unpacklo_epi16(a,signa));
        _mm_store_si128(reinterpret_cast<__m128i*>(bv),_mm_unpacklo_epi16(b,signb));
        for(int j=0;j<4;++j)pv[j]=(av[j]*bv[j])>>8;
        _mm_storel_epi64(reinterpret_cast<__m128i*>(out+i),_mm_packs_epi32(_mm_load_si128(reinterpret_cast<const __m128i*>(pv)),zero));
    }
}
std::int64_t dot_sse2(const std::int16_t* x,const std::int8_t* w,int n) {
    std::int64_t total=0;const __m128i zero=_mm_setzero_si128();
    for(int i=0;i<n;i+=8) {
        const __m128i xb=_mm_loadu_si128(reinterpret_cast<const __m128i*>(x+i));
        const __m128i wb=_mm_loadl_epi64(reinterpret_cast<const __m128i*>(w+i));
        const __m128i sign=_mm_cmpgt_epi8(zero,wb);
        const __m128i w16=_mm_unpacklo_epi8(wb,sign);
        const __m128i pairs=_mm_madd_epi16(xb,w16);
        alignas(16) std::int32_t lanes[4];_mm_store_si128(reinterpret_cast<__m128i*>(lanes),pairs);
        for(int j=0;j<4;++j)total+=lanes[j];
    }
    return total;
}
#endif
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
void pairwise_neon(const std::int16_t* acc,std::int16_t* out) {
    const int16x8_t zero=vdupq_n_s16(0),cap=vdupq_n_s16(QA);
    for(int i=0;i<PERSPECTIVE_OUTPUTS;i+=8) {
        int16x8_t a=vminq_s16(vmaxq_s16(vld1q_s16(acc+i),zero),cap);
        int16x8_t b=vminq_s16(vmaxq_s16(vld1q_s16(acc+i+PERSPECTIVE_OUTPUTS),zero),cap);
        int32x4_t lo=vshrq_n_s32(vmull_s16(vget_low_s16(a),vget_low_s16(b)),8);
        int32x4_t hi=vshrq_n_s32(vmull_s16(vget_high_s16(a),vget_high_s16(b)),8);
        vst1q_s16(out+i,vcombine_s16(vqmovn_s32(lo),vqmovn_s32(hi)));
    }
}
std::int64_t dot_neon(const std::int16_t* x,const std::int8_t* w,int n) {
    std::int64_t total=0;
    for(int i=0;i<n;i+=8) {
        const int16x8_t xx=vld1q_s16(x+i);
        const int16x8_t ww=vmovl_s8(vld1_s8(w+i));
        const int32x4_t lo=vmull_s16(vget_low_s16(xx),vget_low_s16(ww));
        const int32x4_t hi=vmull_s16(vget_high_s16(xx),vget_high_s16(ww));
        alignas(16) std::int32_t lanes[8];
        vst1q_s32(lanes,lo);vst1q_s32(lanes+4,hi);
        for(int j=0;j<8;++j)total+=lanes[j];
    }
    return total;
}
#endif
void pairwise(const std::int16_t* a,std::int16_t* out) {
#if SB4_X86
#if SB4_HAS_AVX2_TARGET
    if(has_avx2()) { pairwise_avx2(a,out); return; }
#endif
    if(has_sse2()) { pairwise_sse2(a,out); return; }
#endif
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
    pairwise_neon(a,out); return;
#endif
    pairwise_scalar(a,out);
}
std::int64_t dot_output(const std::int16_t* x,const std::int8_t* w) {
#if SB4_X86
#if SB4_HAS_AVX2_TARGET
    if(has_avx2()) return dot_avx2(x,w,OUTPUTS);
#endif
    if(has_sse2()) return dot_sse2(x,w,OUTPUTS);
#endif
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
    return dot_neon(x,w,OUTPUTS);
#endif
    std::int64_t total=0;
    for(int i=0;i<OUTPUTS;++i) total+=std::int32_t(x[i])*std::int32_t(w[i]);
    return total;
}
std::int32_t trunc_div(std::int64_t n,std::int32_t d) {
    return static_cast<std::int32_t>(n / d);
}
}
int king_bucket(const sb::Position& p,sb::Color perspective) {
    int k=p.king_square(perspective);
    if(k<0) return 0;
    int rank=sb::rank_of(k), file=sb::file_of(k);
    if(perspective==sb::BLACK) rank=7-rank;
    file=std::min(file,7-file);
    return rank*4+file;
}
int feature_index(const sb::Position& p,sb::Square square,sb::Color perspective) {
    if(square<0||square>=64) return -1;
    const auto pc=p.board[square];
    if(pc==sb::EMPTY) return -1;
    int sq=square;
    if(perspective==sb::BLACK) sq^=56;
    int file=sb::file_of(sq), rank=sb::rank_of(sq);
    const int k=p.king_square(perspective);
    if(k>=0 && sb::file_of(k)>=4) file=7-file;
    const int relative=(sb::color_of(pc)==perspective?0:6)+int(sb::type_of(pc));
    return king_bucket(p,perspective)*INPUTS+relative*64+rank*8+file;
}
namespace {
int feature_index_for_piece(int bucket,int canonical_square,sb::Piece pc,sb::Color perspective) {
    const int relative=(sb::color_of(pc)==perspective?0:6)+int(sb::type_of(pc));
    return bucket*INPUTS+relative*64+sb::rank_of(canonical_square)*8+sb::file_of(canonical_square);
}
#if SB4_HAS_AVX2_TARGET
SB4_TARGET_AVX2
#endif
void add_feature(std::array<std::int32_t,ACC_SIZE>& sums,const std::int16_t* weights,int sign) {
#if SB4_HAS_AVX2_TARGET
    if(has_avx2()) {
        const __m256i sgn=_mm256_set1_epi32(sign);
        for(int i=0;i<ACC_SIZE;i+=8) {
            const __m128i w16=_mm_loadu_si128(reinterpret_cast<const __m128i*>(weights+i));
            const __m256i w32=_mm256_cvtepi16_epi32(w16);
            __m256i x=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(sums.data()+i));
            x=_mm256_add_epi32(x,_mm256_mullo_epi32(w32,sgn));
            _mm256_storeu_si256(reinterpret_cast<__m256i*>(sums.data()+i),x);
        }
        return;
    }
    for(int i=0;i<ACC_SIZE;i+=4) {
        const __m128i w16=_mm_loadl_epi64(reinterpret_cast<const __m128i*>(weights+i));
        const __m128i wsign=_mm_cmpgt_epi16(_mm_setzero_si128(),w16);
        const __m128i w32=_mm_unpacklo_epi16(w16,wsign);
        const __m128i x=_mm_loadu_si128(reinterpret_cast<const __m128i*>(sums.data()+i));
        const __m128i d=sign>0?w32:_mm_sub_epi32(_mm_setzero_si128(),w32);
        _mm_storeu_si128(reinterpret_cast<__m128i*>(sums.data()+i),_mm_add_epi32(x,d));
    }
#else
    for(int i=0;i<ACC_SIZE;++i)sums[i]+=sign*std::int32_t(weights[i]);
#endif
}
std::array<std::uint64_t,12> bitboards(const sb::Position& p,sb::Color perspective) {
    std::array<std::uint64_t,12> result{};
    const int king=p.king_square(perspective);
    const bool mirror=king>=0&&sb::file_of(king)>=4;
    int i=0;
    for(int color=0;color<2;++color)for(int type=0;type<6;++type) {
        std::uint64_t bits=p.piece_bb[color][type],canonical=0;
        while(bits){const int sq=std::countr_zero(bits);bits&=bits-1;int target=sq;
            if(perspective==sb::BLACK)target^=56;
            if(mirror)target=(sb::rank_of(target)*8)+(7-sb::file_of(target));
            canonical|=std::uint64_t(1)<<target;
        }
        result[i++]=canonical;
    }
    return result;
}
}

bool load(Network& net,const std::string& path) {
    std::ifstream file;
    std::istringstream embedded;
    std::istream* input=nullptr;
    if(path=="<embedded>") {
#ifdef SHADOWBOT_HAS_EMBEDDED_NNUE3
        const auto size=static_cast<std::size_t>(shadowbot4_nnue3_end-shadowbot4_nnue3_start);
        if(size==0) return false;
        embedded.str(std::string(reinterpret_cast<const char*>(shadowbot4_nnue3_start),size));
        input=&embedded;
#else
        return false;
#endif
    } else {
        file.open(path,std::ios::binary);
        if(!file) return false;
        input=&file;
    }
    std::istream& f=*input;
    char legacy_magic[8]{};
    f.read(legacy_magic,8);
    if(f && std::memcmp(legacy_magic,"SBNNUE2",7)==0) {
        std::uint32_t inputs=0,hidden=0,layer=0,outputs=0;
        Network candidate;
        if(!read_exact(f,&inputs,1)||!read_exact(f,&hidden,1)||!read_exact(f,&layer,1)||
           !read_exact(f,&outputs,1)||!read_exact(f,&candidate.legacy_output_bias,1)||
           inputs!=7680||hidden!=256||layer!=32||outputs!=1)return false;
        candidate.legacy_feature_weights.resize(std::size_t(7680)*256);
        candidate.legacy_hidden_weights.resize(std::size_t(512)*32);
        if(!read_exact(f,candidate.legacy_feature_bias.data(),256)||
           !read_exact(f,candidate.legacy_feature_weights.data(),candidate.legacy_feature_weights.size())||
           !read_exact(f,candidate.legacy_hidden_bias.data(),32)||
           !read_exact(f,candidate.legacy_hidden_weights.data(),candidate.legacy_hidden_weights.size())||
           !read_exact(f,&candidate.legacy_final_bias,1)||
           !read_exact(f,candidate.legacy_final_weights.data(),32)||f.peek()!=EOF)return false;
        candidate.legacy2=true;candidate.loaded=true;net=std::move(candidate);return true;
    }
    f.clear();f.seekg(0);
    std::uint32_t magic=0,version=0,inputs=0,acc=0,buckets=0;
    std::int16_t qa=0,qb=0;
    std::int32_t scale=0;
    if(!read_exact(f,&magic,1)||!read_exact(f,&version,1)||
       !read_exact(f,&inputs,1)||!read_exact(f,&acc,1)||
       !read_exact(f,&buckets,1)||!read_exact(f,&qa,1)||
       !read_exact(f,&qb,1)||!read_exact(f,&scale,1)) return false;
    if(magic!=MAGIC||version!=VERSION||inputs!=INPUTS||acc!=ACC_SIZE||
       buckets!=OUTPUT_BUCKETS||qa!=QA||qb!=QB||scale!=SCALE) return false;
    Network candidate;
    candidate.feature_weights.resize(std::size_t(FEATURES)*ACC_SIZE);
    if(!read_exact(f,candidate.feature_bias.data(),ACC_SIZE)||
       !read_exact(f,candidate.feature_weights.data(),candidate.feature_weights.size())||
       !read_exact(f,candidate.output_weights.data(),candidate.output_weights.size())||
       !read_exact(f,&candidate.output_bias,1)||f.peek()!=EOF) return false;
    candidate.loaded=true;
    net=std::move(candidate);
    return true;
}
void refresh_perspective(const Network& n,const sb::Position& p,sb::Color color,Accumulator& a) {
    auto& dst=(color==sb::WHITE)?a.white:a.black;
    if(!n.loaded||n.feature_weights.size()!=std::size_t(FEATURES)*ACC_SIZE){dst.fill(0);return;}
    const int perspective=color==sb::WHITE?0:1;
    const int bucket=king_bucket(p,color);
    auto& cache=n.finny[perspective][bucket];
    const auto current=bitboards(p,color);
    std::array<std::int32_t,ACC_SIZE> sums{};
    if(cache.valid) {
        for(int i=0;i<ACC_SIZE;++i)sums[i]=cache.accumulator[i];
        for(int slot=0;slot<12;++slot) {
            std::uint64_t changed=cache.piece_bitboards[slot]^current[slot];
            const int color_index=slot/6,type_index=slot%6;
            const auto pc=sb::make_piece(static_cast<sb::Color>(color_index),static_cast<sb::PieceType>(type_index));
            while(changed) {
                const int sq=std::countr_zero(changed);changed&=changed-1;
                const bool was=(cache.piece_bitboards[slot]&(std::uint64_t(1)<<sq))!=0;
                const int feature=feature_index_for_piece(bucket,sq,pc,color);
                add_feature(sums,n.feature_weights.data()+std::size_t(feature)*ACC_SIZE,was?-1:1);
            }
        }
    } else {
        for(int i=0;i<ACC_SIZE;++i)sums[i]=n.feature_bias[i];
        for(int slot=0;slot<12;++slot) {
            std::uint64_t bits=current[slot];
            const int color_index=slot/6,type_index=slot%6;
            const auto pc=sb::make_piece(static_cast<sb::Color>(color_index),static_cast<sb::PieceType>(type_index));
            while(bits){const int sq=std::countr_zero(bits);bits&=bits-1;
                const int feature=feature_index_for_piece(bucket,sq,pc,color);
                add_feature(sums,n.feature_weights.data()+std::size_t(feature)*ACC_SIZE,1);
            }
        }
    }
    for(int i=0;i<ACC_SIZE;++i)cache.accumulator[i]=static_cast<std::int16_t>(clamp_acc(sums[i]));
    cache.piece_bitboards=current;cache.valid=true;
    dst=cache.accumulator;
}
void refresh(const Network& n,const sb::Position& p,Accumulator& a) {
    refresh_perspective(n,p,sb::WHITE,a);
    refresh_perspective(n,p,sb::BLACK,a);
}
void update(const Network& n,const sb::Position&,const sb::Position& after,Accumulator& a) {
    // Finny entries are indexed by perspective and mirrored king bucket. A king
    // move selects the matching cache and applies only XOR-detected piece deltas.
    refresh_perspective(n,after,sb::WHITE,a);
    refresh_perspective(n,after,sb::BLACK,a);
}

namespace {
int legacy2_eval(const Network& n,const sb::Position& p) {
    std::array<std::int16_t,256> white{},black{};
    white=n.legacy_feature_bias;black=n.legacy_feature_bias;
    auto add_legacy=[&](std::array<std::int16_t,256>& acc,const std::int16_t* weights) {
        for(int i=0;i<256;++i)acc[i]=static_cast<std::int16_t>(std::clamp<int>(int(acc[i])+int(weights[i]),-30000,30000));
    };
    for(sb::Color perspective:{sb::WHITE,sb::BLACK}) {
        const int king=p.king_square(perspective);
        const int file=king<0?0:std::min(sb::file_of(king),7-sb::file_of(king));
        const int rank=king<0?0:sb::rank_of(king);
        const int bucket=std::min(4,rank*5/8)*2+(file>=2);
        auto& acc=perspective==sb::WHITE?white:black;
        for(int sq=0;sq<64;++sq) {
            const auto pc=p.board[sq];if(pc==sb::EMPTY)continue;
            int f=sb::file_of(sq);if(king>=0&&sb::file_of(king)>=4)f=7-f;
            const int feature=bucket*768+((sb::color_of(pc)==perspective?0:6)+int(sb::type_of(pc)))*64+sb::rank_of(sq)*8+f;
            add_legacy(acc,n.legacy_feature_weights.data()+std::size_t(feature)*256);
        }
    }
    std::array<std::int16_t,512> input{};
    const auto& stm=p.side==sb::WHITE?white:black;
    const auto& other=p.side==sb::WHITE?black:white;
    for(int i=0;i<256;++i){input[i]=std::clamp<int>(stm[i],0,127);input[256+i]=std::clamp<int>(other[i],0,127);}
    std::int64_t output=0;
    for(int h=0;h<32;++h) {
        std::int64_t sum=n.legacy_hidden_bias[h];
        const auto* weights=n.legacy_hidden_weights.data()+std::size_t(h)*512;
        for(int i=0;i<512;++i)sum+=std::int32_t(input[i])*std::int32_t(weights[i]);
        const int hidden=std::clamp<std::int64_t>(sum/64,0,127);
        output+=std::int64_t(hidden)*n.legacy_final_weights[h];
    }
    return std::clamp<int>(static_cast<int>(output/256)+n.legacy_final_bias+n.legacy_output_bias,-12000,12000);
}
}
int evaluate(const Network& n,const sb::Position& p,const Accumulator* given) {
    if(!n.loaded) return 0;
    if(n.legacy2)return legacy2_eval(n,p);
    if(n.feature_weights.size()!=std::size_t(FEATURES)*ACC_SIZE) return 0;
    Accumulator local;
    if(!given) { refresh(n,p,local); given=&local; }
    std::array<std::int16_t,OUTPUTS> x{};
    std::array<std::int16_t,PERSPECTIVE_OUTPUTS> first{},second{};
    const auto& stm=(p.sideToMove()==sb::WHITE)?given->white:given->black;
    const auto& nstm=(p.sideToMove()==sb::WHITE)?given->black:given->white;
    pairwise(stm.data(),first.data());
    pairwise(nstm.data(),second.data());
    std::copy(first.begin(),first.end(),x.begin());
    std::copy(second.begin(),second.end(),x.begin()+PERSPECTIVE_OUTPUTS);
    const int count=piece_count(p);
    const int bucket=std::clamp((count-2)/4,0,OUTPUT_BUCKETS-1);
    const auto* weights=n.output_weights.data()+std::size_t(bucket)*OUTPUTS;
    const std::int64_t sum=dot_output(x.data(),weights);
    return std::clamp(trunc_div(sum*SCALE,QA*QB)+n.output_bias,-12000,12000);
}

bool simd_parity_test() {
    std::array<std::int16_t,ACC_SIZE> accum{};
    std::array<std::int16_t,PERSPECTIVE_OUTPUTS> scalar_pair{},simd_pair{};
    std::array<std::int16_t,OUTPUTS> input{};
    std::array<std::int8_t,OUTPUTS> weights{};
    std::array<std::int32_t,ACC_SIZE> scalar_sum{},simd_sum{};
    std::uint32_t state=0x91e10da5u;
    auto next=[&](){state^=state<<13;state^=state>>17;state^=state<<5;return state;};
    for(int i=0;i<ACC_SIZE;++i){accum[i]=static_cast<std::int16_t>(int(next()%900)-300);scalar_sum[i]=simd_sum[i]=int(next()%20000)-10000;}
    for(int i=0;i<OUTPUTS;++i){input[i]=static_cast<std::int16_t>(next()%256);weights[i]=static_cast<std::int8_t>(int(next()%255)-127);}
    pairwise_scalar(accum.data(),scalar_pair.data());pairwise(accum.data(),simd_pair.data());
    if(scalar_pair!=simd_pair)return false;
    std::int64_t scalar_dot=0;
    for(int i=0;i<OUTPUTS;++i)scalar_dot+=std::int32_t(input[i])*std::int32_t(weights[i]);
    if(scalar_dot!=dot_output(input.data(),weights.data()))return false;
    const auto delta=accum;
    for(int i=0;i<ACC_SIZE;++i)scalar_sum[i]+=delta[i];
    add_feature(simd_sum,delta.data(),1);
    return scalar_sum==simd_sum;
}

}
