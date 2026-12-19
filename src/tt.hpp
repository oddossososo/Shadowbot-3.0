#pragma once
#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <thread>

namespace shadowbot::tt {
struct Record {
    std::uint64_t key = 0;
    std::int16_t score = 0;
    std::uint8_t depth = 0;
    std::uint8_t flag = 0;
    std::uint8_t generation = 0;
    std::uint32_t move = 0;
};

// Two independently lock-free 64-bit atomics form one 16-byte slot.
// The first word stores key XOR payload; the second stores the payload.
// Readers validate the payload around the XOR read and never observe a torn
// C++ object or a non-atomic move/score field.
struct alignas(16) Slot {
    std::atomic<std::uint64_t> key_xor_data{0};
    std::atomic<std::uint64_t> data{0};
};
static_assert(sizeof(Slot) == 16, "XOR TT slots must be exactly 16 bytes");
static_assert(std::atomic<std::uint64_t>::is_always_lock_free,
              "Shadowbot lockless TT requires lock-free 64-bit atomics");

class Table {
public:
    void resize(std::size_t count) {
        count = std::max<std::size_t>(1, count);
        slots_.reset(new Slot[count]);
        count_ = count;
        mask_ = count - 1;
        generation_.store(0, std::memory_order_relaxed);
    }
    void clear() noexcept {
        for (std::size_t i = 0; i < count_; ++i) {
            slots_[i].data.store(0, std::memory_order_seq_cst);
            slots_[i].key_xor_data.store(0, std::memory_order_seq_cst);
        }
    }
    std::size_t size() const noexcept { return count_; }
    void new_generation() noexcept {
        generation_.fetch_add(1, std::memory_order_relaxed);
    }
    bool probe(std::uint64_t key, Record& out) const noexcept {
        if (!slots_ || !count_) return false;
        const Slot& slot = slots_[key & mask_];
        const auto first = slot.data.load(std::memory_order_seq_cst);
        const auto mixed = slot.key_xor_data.load(std::memory_order_seq_cst);
        const auto second = slot.data.load(std::memory_order_seq_cst);
        if (first != second || (mixed ^ second) != key) return false;
        unpack(second, out);
        out.key = key;
        return true;
    }
    void store(std::uint64_t key, std::int16_t score, std::uint8_t depth,
               std::uint8_t flag, std::uint32_t move) noexcept {
        if (!slots_ || !count_) return;
        Slot& slot = slots_[key & mask_];
        Record old{};
        if (probe(key, old) && old.generation == generation_.load(std::memory_order_relaxed) &&
            depth < old.depth && flag != 0) return;
        // Replacement follows age/depth/exact policy. A same-generation
        // collision is retained unless the incoming search is at least as deep
        // or exact; an old generation is always replaceable.
        Record incumbent{};
        const auto previous_data = slot.data.load(std::memory_order_seq_cst);
        const auto previous_mix = slot.key_xor_data.load(std::memory_order_seq_cst);
        if ((previous_mix ^ previous_data) != 0) {
            unpack(previous_data, incumbent);
            const auto previous_key = previous_mix ^ previous_data;
            if (previous_key != key &&
                incumbent.generation == generation_.load(std::memory_order_relaxed) &&
                depth < incumbent.depth && flag != 0) return;
        }
        const auto gen = generation_.load(std::memory_order_relaxed);
        Record next{key, score, depth, flag, gen, move};
        const auto packed = pack(next);
        slot.data.store(packed, std::memory_order_seq_cst);
        slot.key_xor_data.store(key ^ packed, std::memory_order_seq_cst);
    }
private:
    static std::uint64_t pack(const Record& r) noexcept {
        return static_cast<std::uint16_t>(r.score) |
            (std::uint64_t(r.depth) << 16) |
            ((std::uint64_t(r.flag) & 3u) << 24) |
            (std::uint64_t(r.generation) << 26) |
            ((std::uint64_t(r.move) & 0x00ffffffu) << 34);
    }
    static void unpack(std::uint64_t v, Record& r) noexcept {
        r.score = static_cast<std::int16_t>(v & 0xffffu);
        r.depth = static_cast<std::uint8_t>((v >> 16) & 0xffu);
        r.flag = static_cast<std::uint8_t>((v >> 24) & 3u);
        r.generation = static_cast<std::uint8_t>((v >> 26) & 0xffu);
        r.move = static_cast<std::uint32_t>((v >> 34) & 0x00ffffffu);
    }
    std::unique_ptr<Slot[]> slots_;
    std::size_t count_ = 0, mask_ = 0;
    std::atomic<std::uint8_t> generation_{0};
};
} // namespace shadowbot::tt
