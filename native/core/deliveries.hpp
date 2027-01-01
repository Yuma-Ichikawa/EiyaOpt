// A depot, stops, and quantities such as loads and times that grow along a route.
#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <limits>
#include <vector>

namespace deliveries {
constexpr double inf = std::numeric_limits<double>::infinity();
constexpr int most_kinds = 4;
constexpr int most_exact = 128;  // stops that fit into a Set
using Word = std::uint64_t;
using Amount = std::int64_t;
using Kinds = std::array<Amount, most_kinds>;

struct Map {
    int n = 0, kinds = 0;             // stops 1..n, depot 0
    std::vector<double> cost;         // (n + 1)^2, infinite without an arc
    std::vector<Amount> pause;        // kinds x (n + 1)^2. Kind 0 grows on every arc between stops
    std::vector<Amount> low, high, last;  // kinds x (n + 1): limits on arrival, and before the depot

    std::size_t at(int i, int j) const { return static_cast<std::size_t>(i) * (n + 1) + j; }
    double c(int i, int j) const { return cost[at(i, j)]; }
    Amount p(int k, int i, int j) const { return pause[(static_cast<std::size_t>(k) * (n + 1) + i) * (n + 1) + j]; }
    Amount lo(int k, int i) const { return low[at(k, i)]; }
    Amount hi(int k, int i) const { return high[at(k, i)]; }
    Amount end(int k, int i) const { return last[at(k, i)]; }

    // The quantities on arrival at j after leaving i with `from`. False if a limit is broken.
    bool go(int i, const Kinds& from, int j, Kinds& to) const {
        for (int k = 0; k < kinds; ++k) {
            to[k] = std::max((i ? from[k] : 0) + p(k, i, j), lo(k, j));
            if (to[k] > hi(k, j)) return false;
        }
        return true;
    }
    bool home(int i, const Kinds& from) const {
        for (int k = 0; k < kinds; ++k) if (from[k] > end(k, i)) return false;
        return true;
    }
};

// A set of stops.
struct Set {
    Word a = 0, b = 0;
    bool has(int stop) const { const int i = stop - 1; return (i < 64 ? a >> i : b >> (i - 64)) & 1; }
    void put(int stop) { const int i = stop - 1; (i < 64 ? a : b) |= Word{1} << (i & 63); }
    bool within(const Set& o) const { return !(a & ~o.a) && !(b & ~o.b); }
    bool operator==(const Set& o) const { return a == o.a && b == o.b; }
    Set operator&(const Set& o) const { return {a & o.a, b & o.b}; }
};
}  // namespace deliveries
