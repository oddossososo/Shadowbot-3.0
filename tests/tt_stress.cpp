#include "tt.hpp"
#include <atomic>
#include <cassert>
#include <cstdint>
#include <thread>
#include <vector>

int main() {
    shadowbot::tt::Table table;
    table.resize(1u << 12);
    constexpr int writers = 8, rounds = 150000;
    std::atomic<bool> failed{false};
    std::vector<std::thread> threads;
    for (int id = 0; id < writers; ++id) {
        threads.emplace_back([&, id] {
            for (int i = 1; i <= rounds; ++i) {
                const std::uint64_t key = (std::uint64_t(id + 1) << 48) |
                                          (std::uint64_t(i) * 0x9e3779b97f4a7c15ULL);
                const auto score = static_cast<std::int16_t>((i % 20001) - 10000);
                const auto depth = static_cast<std::uint8_t>(i % 128);
                const auto move = static_cast<std::uint32_t>((i * 17 + id) & 0x1ffff);
                table.store(key, score, depth, 0, move);
                shadowbot::tt::Record r{};
                if (table.probe(key, r) &&
                    (r.score != score || r.depth != depth || r.move != move))
                    failed.store(true, std::memory_order_relaxed);
            }
        });
    }
    for (auto& t : threads) t.join();
    assert(!failed.load());
    table.new_generation(); // force the final known-value probe past any stale collision
    shadowbot::tt::Record r{};
    table.store(0x12345678ULL, -321, 42, 0, 0x1abcd);
    assert(table.probe(0x12345678ULL, r));
    assert(r.score == -321 && r.depth == 42 && r.move == 0x1abcd);
    assert(!table.probe(0x87654321ULL, r));
}
