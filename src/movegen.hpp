#pragma once
#include "position.hpp"
#include <string>
#include <vector>
namespace sb {
struct Move {int from,to;PieceType promotion=NO_PIECE;bool ep=false,castle=false;};
void generate_legal(Position& p,std::vector<Move>& out);
void generate_captures(Position& p,std::vector<Move>& out);
void generate_quiets(Position& p,std::vector<Move>& out);
bool parse_uci_move(Position& p,const std::string& text,Move& out);
std::string move_to_uci(const Move& move);
bool insufficient_material(const Position& p);
std::uint64_t perft(Position& p,int depth);
}
