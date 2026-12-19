#pragma once
#include "position.hpp"
#include <array>
#include <cstdint>
#include <string>
#include <vector>
namespace shadowbot::nnue {
inline constexpr int INPUTS=768, BUCKETS=10, FEATURES=INPUTS*BUCKETS, ACC_SIZE=256;
struct alignas(64) Accumulator { alignas(64) std::array<std::int16_t,256> white{},black{}; };
struct Network {
 enum class Format:std::uint8_t { None,Legacy1,Bucketed2 };
 Format format=Format::None; bool loaded=false; std::int32_t output_bias=0;
 std::array<std::int16_t,32> legacy_hidden_bias{},legacy_output_weights{};
 std::vector<std::int16_t> legacy_input_weights;
 std::array<std::int16_t,256> feature_bias{};
 std::vector<std::int16_t> feature_weights;
 std::array<std::int32_t,32> hidden_bias{};
 std::vector<std::int8_t> hidden_weights;
 std::int32_t final_bias=0; std::array<std::int16_t,32> final_weights{};
};
bool load(Network&,const std::string&);
int king_bucket(const sb::Position&,sb::Color);
int feature_index(const sb::Position&,sb::Square,sb::Color);
struct MoveDelta { std::array<int,4> squares{}; std::array<sb::Piece,4> old_pieces{}; std::array<std::array<int,4>,2> old_features{}; std::array<int,2> old_bucket{}; std::array<int,2> old_mirror{}; };
MoveDelta prepare_move(const sb::Position&,const sb::Move&);
void apply_move(const Network&,const sb::Position&,const sb::Move&,const MoveDelta&,Accumulator&);
void refresh(const Network&,const sb::Position&,Accumulator&);
void refresh_perspective(const Network&,const sb::Position&,sb::Color,Accumulator&);
void update_piece(const Network&,Accumulator&,sb::Color,int,int);
int evaluate(const Network&,const sb::Position&,const Accumulator* = nullptr);
}
