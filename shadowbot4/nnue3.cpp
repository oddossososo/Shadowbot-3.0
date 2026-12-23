#include "nnue3.hpp"
#include <algorithm>
#include <array>
#include <cstring>
#include <fstream>
#include <limits>
#if defined(__x86_64__) || defined(__i386__)
#include <cpuid.h>
#include <immintrin.h>
#endif
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
#include <arm_neon.h>
#endif

namespace shadowbot::nnue3 {
namespace {
template<class T> bool read_exact(std::ifstream& f, T* p, std::size_t count) {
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
            n += __builtin_popcountll(static_cast<unsigned long long>(p.piece_bb[c][t]));
    return n;
}
bool has_avx2() {
#if defined(__x86_64__) || defined(__i386__)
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
#if defined(__x86_64__) || defined(__i386__)
__attribute__((target("avx2")))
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
__attribute__((target("avx2")))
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
#if defined(__x86_64__) || defined(__i386__)
    if(has_avx2()) { pairwise_avx2(a,out); return; }
#endif
#if defined(__ARM_NEON) || defined(__ARM_NEON__)
    pairwise_neon(a,out); return;
#endif
    pairwise_scalar(a,out);
}
std::int64_t dot_output(const std::int16_t* x,const std::int8_t* w) {
#if defined(__x86_64__) || defined(__i386__)
    if(has_avx2()) return dot_avx2(x,w,OUTPUTS);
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
    int k=p.king_square(perspective);
    int sq=square;
    if(perspective==sb::BLACK) sq^=56;
    int file=sb::file_of(sq), rank=sb::rank_of(sq);
    if(k>=0 && sb::file_of(k)>=4) file=7-file;
    const int relative=(sb::color_of(pc)==perspective?0:6)+int(sb::type_of(pc));
    return king_bucket(p,perspective)*INPUTS+relative*64+rank*8+file;
}
bool load(Network& net,const std::string& path) {
    std::ifstream f(path,std::ios::binary);
    if(!f) return false;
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
void refresh_perspective(const Network& n,const sb::Position& p,sb::Color c,Accumulator& a) {
    auto& dst=(c==sb::WHITE)?a.white:a.black;
    if(!n.loaded||n.feature_weights.size()!=std::size_t(FEATURES)*ACC_SIZE) { dst.fill(0); return; }
    std::array<std::int32_t,ACC_SIZE> sums{};
    for(int i=0;i<ACC_SIZE;++i) sums[i]=n.feature_bias[i];
    for(int sq=0;sq<64;++sq) if(p.board[sq]!=sb::EMPTY) {
        const int f=feature_index(p,sq,c);
        if(f<0||f>=FEATURES) continue;
        const auto* w=n.feature_weights.data()+std::size_t(f)*ACC_SIZE;
        for(int j=0;j<ACC_SIZE;++j) sums[j]+=w[j];
    }
    for(int j=0;j<ACC_SIZE;++j) dst[j]=static_cast<std::int16_t>(clamp_acc(sums[j]));
}
void refresh(const Network& n,const sb::Position& p,Accumulator& a) {
    refresh_perspective(n,p,sb::WHITE,a);
    refresh_perspective(n,p,sb::BLACK,a);
}
void update(const Network& n,const sb::Position& before,const sb::Position& after,Accumulator& a) {
    if(!n.loaded||n.feature_weights.size()!=std::size_t(FEATURES)*ACC_SIZE) { refresh(n,after,a); return; }
    // Correctness-first incremental path: retain cached accumulators only when
    // the perspective's king bucket and horizontal mirror are unchanged.
    for(sb::Color c:{sb::WHITE,sb::BLACK}) {
        const int oldk=before.king_square(c),newk=after.king_square(c);
        const bool oldmirror=oldk>=0&&sb::file_of(oldk)>=4;
        const bool newmirror=newk>=0&&sb::file_of(newk)>=4;
        if(king_bucket(before,c)!=king_bucket(after,c)||oldmirror!=newmirror) {
            refresh_perspective(n,after,c,a);
            continue;
        }
        auto& dst=(c==sb::WHITE)?a.white:a.black;
        std::array<std::int32_t,ACC_SIZE> sums{};
        for(int i=0;i<ACC_SIZE;++i) sums[i]=dst[i];
        for(int sq=0;sq<64;++sq) {
            const auto oldp=before.board[sq],newp=after.board[sq];
            if(oldp==newp) continue;
            if(oldp!=sb::EMPTY) {
                const int f=feature_index(before,sq,c);
                const auto* w=n.feature_weights.data()+std::size_t(f)*ACC_SIZE;
                for(int j=0;j<ACC_SIZE;++j) sums[j]-=w[j];
            }
            if(newp!=sb::EMPTY) {
                const int f=feature_index(after,sq,c);
                const auto* w=n.feature_weights.data()+std::size_t(f)*ACC_SIZE;
                for(int j=0;j<ACC_SIZE;++j) sums[j]+=w[j];
            }
        }
        for(int j=0;j<ACC_SIZE;++j) dst[j]=static_cast<std::int16_t>(clamp_acc(sums[j]));
    }
}
int evaluate(const Network& n,const sb::Position& p,const Accumulator* given) {
    if(!n.loaded||n.feature_weights.size()!=std::size_t(FEATURES)*ACC_SIZE) return 0;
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
}
