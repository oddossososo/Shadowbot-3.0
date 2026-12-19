#include "bitboard.hpp"
namespace sb {
Piece make_piece(Color c,PieceType p){return Piece(1+int(c)*6+int(p));}
Color color_of(Piece p){return p>=BP?BLACK:WHITE;}
PieceType type_of(Piece p){return p==EMPTY?NO_PIECE:PieceType((int(p)-1)%6);}
std::string square_name(Square s){if(s<0||s>=64)return "-";return std::string{char('a'+file_of(s)),char('1'+rank_of(s))};}
Square parse_square(const std::string& s){if(s.size()!=2||s[0]<'a'||s[0]>'h'||s[1]<'1'||s[1]>'8')return -1;return make_square(s[0]-'a',s[1]-'1');}
}