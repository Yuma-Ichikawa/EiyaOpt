// Good plans by ruin and recreate: take strings of neighbouring stops out of nearby routes, put
// them back one by one at the cheapest place, sometimes blinking, and accept the result as in
// simulated annealing (Christiaens and Vanden Berghe, 2020).
#pragma once

#include "deliveries.hpp"

#include <chrono>
#include <cmath>
#include <random>

namespace deliveries {
class Fleet {
    const Map& m_;
    int fewest_, most_;
    std::mt19937_64 random_;
    std::vector<std::vector<int>> near_;
    std::vector<Kinds> at_, latest_;  // arrival, and the latest one that keeps the rest in time
    std::vector<int> where_;
    std::vector<double> demand_, width_, far_;
    std::vector<int> absent_;
    struct Saved { int route; std::vector<int> stops; };
    std::vector<Saved> saved_;
    std::vector<char> touched_;
    double missing_ = 1, scale_ = 1;

    double uniform() { return static_cast<double>(random_() >> 11) * 0x1.0p-53; }
    int below(int n) { return static_cast<int>(random_() % static_cast<unsigned>(n)); }

    void schedule(int r) {
        const auto& stops = routes[r];
        int before = 0;
        Kinds level{};
        for (int s : stops) {
            m_.go(before, level, s, at_[s]);
            level = at_[s], before = s, where_[s] = r;
        }
        for (std::size_t i = stops.size(); i-- > 0;) {
            const int s = stops[i];
            for (int k = 0; k < m_.kinds; ++k) {
                const Amount rest = i + 1 < stops.size() ? latest_[stops[i + 1]][k] - m_.p(k, s, stops[i + 1]) : m_.end(k, s);
                latest_[s][k] = std::min(m_.hi(k, s), rest);
            }
        }
    }
    double length(const std::vector<int>& stops) const {
        if (stops.empty()) return 0;
        double sum = m_.c(0, stops[0]) + m_.c(stops.back(), 0);
        for (std::size_t i = 1; i < stops.size(); ++i) sum += m_.c(stops[i - 1], stops[i]);
        return sum;
    }
    void save(int r) {
        if (touched_[r]) return;
        touched_[r] = 1;
        saved_.push_back({r, routes[r]});
    }
    // The places of a route without the stops between two positions may be too late, if a detour
    // is faster than the direct way. Then the stop stays.
    bool possible(const std::vector<int>& stops) const {
        Kinds level{}, next{};
        int before = 0;
        for (int s : stops) {
            if (m_.c(before, s) == inf || !m_.go(before, level, s, next)) return false;
            level = next, before = s;
        }
        return stops.empty() || (m_.c(before, 0) < inf && m_.home(before, level));
    }

    void ruin() {
        int used = 0, all = 0;
        for (const auto& r : routes) if (!r.empty()) ++used, all += static_cast<int>(r.size());
        if (!all) return;
        const double longest = std::min(10.0, static_cast<double>(all) / used);
        const double strings = 4.0 * 10.0 / (1.0 + longest) - 1.0;
        const int count = static_cast<int>(1 + uniform() * strings);
        const int seed = 1 + below(m_.n);
        int done = 0;
        for (std::size_t q = 0; q <= near_[seed].size() && done < count; ++q) {
            const int c = q ? near_[seed][q - 1] : seed;
            const int r = where_[c];
            if (r < 0 || touched_[r]) continue;
            auto& stops = routes[r];
            const int size = static_cast<int>(stops.size());
            const int cut = static_cast<int>(1 + uniform() * std::min<double>(size, longest));
            const int place = static_cast<int>(std::find(stops.begin(), stops.end(), c) - stops.begin());
            int keep = 0;  // stops in the middle of the string that stay
            if (cut > 1 && cut < size && uniform() < 0.5)
                while (cut + keep < size && uniform() > 0.01) { ++keep; if (uniform() < 0.5) break; }
            const int span = cut + keep;
            const int first = std::max(0, place - span + 1), final = std::min(place, size - span);
            const int begin = first + below(std::max(1, final - first + 1));
            const int hold = keep ? begin + 1 + below(cut) : 0;
            std::vector<int> rest;
            for (int i = 0; i < size; ++i)
                if (i < begin || i >= begin + span || (keep && i >= hold && i < hold + keep)) rest.push_back(stops[i]);
            if (!possible(rest)) continue;
            save(r);
            for (int s : stops) where_[s] = -1;
            for (int s : rest) where_[s] = r;
            for (int s : stops) if (where_[s] < 0) absent_.push_back(s);
            cost += length(rest) - length(stops);
            stops = std::move(rest);
            schedule(r);
            ++done;
        }
    }

    void recreate() {
        for (std::size_t i = absent_.size(); i > 1; --i) std::swap(absent_[i - 1], absent_[below(static_cast<int>(i))]);
        const int how = below(14);
        if (how >= 4) {
            const auto& key = how < 8 ? demand_ : how < 11 ? width_ : far_;
            const double sign = how == 13 ? 1 : -1;  // largest first, except for the near ones
            std::stable_sort(absent_.begin(), absent_.end(), [&](int a, int b) { return sign * key[a] < sign * key[b]; });
        }
        std::vector<int> left;
        for (int c : absent_) {
            double best = inf;
            int route = -1;
            std::size_t place = 0;
            int used = 0, free = -1;
            for (int r = 0; r < static_cast<int>(routes.size()); ++r) {
                const auto& stops = routes[r];
                if (stops.empty()) {
                    if (free < 0) free = r;
                    continue;
                }
                ++used;
                for (std::size_t i = 0; i <= stops.size(); ++i) {
                    const int a = i ? stops[i - 1] : 0, b = i < stops.size() ? stops[i] : 0;
                    const double more = m_.c(a, c) + m_.c(c, b) - m_.c(a, b);
                    if (!(more < best) || (random_() & 127) == 0) continue;
                    Kinds here;
                    if (!m_.go(a, at_[a], c, here)) continue;
                    bool good = true;
                    for (int k = 0; k < m_.kinds && good; ++k)
                        good = b ? here[k] + m_.p(k, c, b) <= latest_[b][k] : here[k] <= m_.end(k, c);
                    if (good) best = more, route = r, place = i;
                }
            }
            if (used < most_ && free >= 0) {
                const double alone = m_.c(0, c) + m_.c(c, 0);
                const double bonus = used < fewest_ ? missing_ : 0;
                Kinds here;
                if (alone - bonus < best && m_.go(0, {}, c, here) && m_.home(c, here)) best = alone, route = free, place = 0;
            }
            if (route < 0) {
                left.push_back(c);
                continue;
            }
            save(route);
            routes[route].insert(routes[route].begin() + static_cast<std::ptrdiff_t>(place), c);
            cost += best;
            schedule(route);
        }
        absent_ = std::move(left);
    }
    double total() const {
        int used = 0;
        for (const auto& r : routes) used += !r.empty();
        return cost + missing_ * (static_cast<double>(absent_.size()) + std::max(0, fewest_ - used));
    }

public:
    std::vector<std::vector<int>> routes;
    double cost = 0;
    bool whole = false;  // every stop is on a route, and the number of routes is allowed
    long turns = 0;

    Fleet(const Map& m, int fewest, int most, std::uint64_t seed)
        : m_(m), fewest_(fewest), most_(std::min(most, m.n)), random_(seed), near_(m.n + 1), at_(m.n + 1), latest_(m.n + 1),
          where_(m.n + 1, -1), demand_(m.n + 1), width_(m.n + 1), far_(m.n + 1), touched_(static_cast<std::size_t>(most_)),
          routes(static_cast<std::size_t>(most_)) {
        double top = 0;
        for (double c : m.cost) if (c < inf) top = std::max(top, std::fabs(c));
        missing_ = 20 * top + 1;
        auto distance = [&](int a, int b) { return std::min(m.c(a, b), 2 * top + 1) + std::min(m.c(b, a), 2 * top + 1); };
        scale_ = 0;
        for (int i = 1; i <= m.n; ++i) {
            for (int j = 1; j <= m.n; ++j) if (j != i) near_[i].push_back(j);
            std::stable_sort(near_[i].begin(), near_[i].end(), [&](int a, int b) { return distance(i, a) < distance(i, b); });
            if (!near_[i].empty()) scale_ += std::fabs(distance(i, near_[i][0])) / m.n;
            far_[i] = distance(0, i);
            for (int k = 0; k < m.kinds; ++k) {
                Amount least = std::numeric_limits<Amount>::max();
                for (int j = 1; j <= m.n; ++j) if (j != i) least = std::min(least, m.p(k, j, i));
                demand_[i] += static_cast<double>(std::max<Amount>(least, 0)) / static_cast<double>(std::max<Amount>(m.hi(k, i), 1));
                width_[i] -= static_cast<double>(m.hi(k, i) - m.lo(k, i)) / static_cast<double>(std::max<Amount>(m.hi(k, i), 1));
            }
            absent_.push_back(i);
        }
        scale_ = std::max(scale_, 1e-6 * top);
    }

    void adopt(const std::vector<std::vector<int>>& plan) {
        for (std::size_t r = 0; r < plan.size() && r < routes.size(); ++r) {
            if (!possible(plan[r])) continue;
            routes[r] = plan[r];
            cost += length(plan[r]);
            schedule(static_cast<int>(r));
        }
        absent_.clear();
        for (int i = 1; i <= m_.n; ++i) if (where_[i] < 0) absent_.push_back(i);
    }

    // halt: another thread sets it to end the search.
    void search(long rounds, double seconds, double heat, const volatile char* halt) {
        const auto began = std::chrono::steady_clock::now();
        recreate();
        saved_.clear();
        std::fill(touched_.begin(), touched_.end(), 0);
        double now = total(), best = now;
        auto best_routes = routes;
                std::size_t best_absent = absent_.size();
        const double hot = heat * scale_, cool = std::pow(0.01, 1.0 / static_cast<double>(std::max(1L, rounds)));
        double warmth = hot;
        for (turns = 0; turns < rounds; ++turns, warmth *= cool) {
            if (turns % 128 == 0 &&
                (*halt || std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() > seconds)) break;
            const double before = cost;
            const std::vector<int> gone = absent_;
            ruin();
            recreate();
            const double value = total();
            if (value < now - warmth * std::log(std::max(uniform(), 1e-300))) {
                now = value;
                if (value < best - 1e-9) best = value, best_routes = routes, best_absent = absent_.size();
            } else {
                for (const Saved& s : saved_) for (int c : routes[s.route]) where_[c] = -1;
                for (Saved& s : saved_) routes[s.route] = std::move(s.stops), schedule(s.route);
                absent_ = gone;
                for (int c : absent_) where_[c] = -1;
                cost = before;
            }
            for (const Saved& s : saved_) touched_[s.route] = 0;
            saved_.clear();
        }
        routes = std::move(best_routes);
        cost = 0;
        int used = 0;
        for (const auto& r : routes) cost += length(r), used += !r.empty();
        whole = best_absent == 0 && used >= fewest_;
    }
};
}  // namespace deliveries
