#pragma once
#include "position.hpp"
#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace shadowbot::nnue3 {
inline constexpr std::uint32_t MAGIC = 0x334E4E53u;
inline constexpr std::uint32_t VERSION = 1;
inline constexpr int INPUTS = 768;
inline constexpr int KING_BUCKETS = 32;
inline constexpr int FEATURES = INPUTS * KING_BUCKETS;
inline constexpr int ACC_SIZE = 1536;
inline constexpr int PERSPECTIVE_OUTPUTS = 768;
inline constexpr int OUTPUTS = 1536;
inline constexpr int OUTPUT_BUCKETS = 8;
inline constexpr int QA = 255;
inline constexpr int QB = 64;
inline constexpr int SCALE = 400;

struct alignas(64) Accumulator {
    alignas(64) std::array<std::int16_t, ACC_SIZE> white{};
    alignas(64) std::array<std::int16_t, ACC_SIZE> black{};
};
struct alignas(64) FinnyEntry {
    alignas(64) std::array<std::int16_t, ACC_SIZE> accumulator{};
    std::array<std::uint64_t,12> piece_bitboards{};
    bool valid=false;
};
struct Network {
    bool loaded = false;
    bool legacy2 = false;
    std::int32_t legacy_output_bias = 0;
    std::array<std::int16_t,256> legacy_feature_bias{};
    std::vector<std::int16_t> legacy_feature_weights;
    std::array<std::int32_t,32> legacy_hidden_bias{};
    std::vector<std::int8_t> legacy_hidden_weights;
    std::int32_t legacy_final_bias = 0;
    std::array<std::int16_t,32> legacy_final_weights{};
    // Keep the 64-entry Finny cache on the heap. An inline cache made
    // Network/Engine objects hundreds of kilobytes and overflowed the
    // default 1 MiB Windows thread stack in regression tests and deep search.
    mutable std::array<std::vector<FinnyEntry>,2> finny{};
    Network() {
        for (auto& side_cache : finny) side_cache.resize(KING_BUCKETS);
    }
    std::int32_t output_bias = 0;
    std::array<std::int16_t, ACC_SIZE> feature_bias{};
    std::vector<std::int16_t> feature_weights;
    std::array<std::int8_t, OUTPUT_BUCKETS * OUTPUTS> output_weights{};
};
int king_bucket(const sb::Position&, sb::Color);
int feature_index(const sb::Position&, sb::Square, sb::Color);
bool load(Network&, const std::string&);
void refresh_perspective(const Network&, const sb::Position&, sb::Color, Accumulator&);
void refresh(const Network&, const sb::Position&, Accumulator&);
void update(const Network&, const sb::Position& before, const sb::Position& after, Accumulator&);
int evaluate(const Network&, const sb::Position&, const Accumulator* = nullptr);
bool simd_parity_test();
}
