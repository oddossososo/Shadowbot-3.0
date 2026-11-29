#include <iostream>
#include <string>

namespace marlin {

void print_uci_identity() {
    std::cout << "id name Marlin 2.0\n";
    std::cout << "id author Marlin Project\n";
    std::cout << "uciok\n";
}

void handle_position(const std::string&) {
    // TODO: Parse startpos/FEN and apply the supplied move list.
}

void handle_go(const std::string&) {
    // TODO: Search the current position and emit a legal bestmove.
    // Until the chess core exists, never pretend to calculate a move.
    std::cout << "info string search is not implemented yet\n";
    std::cout << "bestmove 0000\n";
}

} // namespace marlin

int main() {
    std::string line;

    while (std::getline(std::cin, line)) {
        if (line == "uci") {
            marlin::print_uci_identity();
        } else if (line == "isready") {
            std::cout << "readyok\n";
        } else if (line.rfind("position ", 0) == 0) {
            marlin::handle_position(line);
        } else if (line.rfind("go", 0) == 0) {
            marlin::handle_go(line);
        } else if (line == "ucinewgame") {
            // TODO: Reset position and search state.
        } else if (line == "quit") {
            break;
        }
    }

    return 0;
}
