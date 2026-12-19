#pragma once
#include "position.hpp"
#include <vector>
namespace sb {
struct Move {int from,to;PieceType promotion=NO_PIECE;bool ep=false,castle=false;};
void generate_legal(Position& p,std::vector<Move>& out);
std::uint64_t perft(Position& p,int depth);
}