// Routes as labels: partial routes that dominate each other (Desrochers, 1986).
//
// A triple is a cut on three stops: two visits to them cost its price, as do two more. Labels
// remember for each one whether the next visit pays.
//
// Price: routes with a negative reduced cost. They may come back to a stop after it was forgotten
//        (ng-routes, Baldacci, Mingozzi and Roberti, 2011), which keeps the number of labels small.
//        Labels grow from both ends and meet in the middle (Righini and Salani, 2006).
// List:  every route without repetition whose reduced cost is below a limit. If the limit is the
//        distance between the best plan and the bound, every better plan consists of these
//        (Baldacci, Christofides and Mingozzi, 2008).
#pragma once

#include "deliveries.hpp"

#include <chrono>
#include <queue>
#include <unordered_map>
#if defined(_MSC_VER)
#include <intrin.h>
#endif

namespace deliveries {
struct Route {
    double value, real;  // reduced and true cost
    std::vector<int> stops;
};

class Clock {
    std::chrono::steady_clock::time_point began_ = std::chrono::steady_clock::now();
    double seconds_;

public:
    explicit Clock(double seconds) : seconds_(seconds) {}
    bool late() const {
        return std::chrono::duration<double>(std::chrono::steady_clock::now() - began_).count() > seconds_;
    }
};

struct Triples {
    std::vector<double> price;  // at most 128
    std::vector<Set> at;        // for every stop, the triples it belongs to

    static std::size_t lowest(Word w) {  // the position of the lowest bit
#if defined(_MSC_VER)
        unsigned long at;
        _BitScanForward64(&at, w);
        return at;
#else
        return static_cast<std::size_t>(__builtin_ctzll(w));
#endif
    }
    void add(int a, int b, int c, double amount) {
        price.push_back(amount);
        for (int stop : {a, b, c}) at[static_cast<std::size_t>(stop)].put(static_cast<int>(price.size()));
    }
    double sum(const Set& some) const {
        double total = 0;
        for (Word w = some.a; w; w &= w - 1) total += price[lowest(w)];
        for (Word w = some.b; w; w &= w - 1) total += price[64 + lowest(w)];
        return total;
    }
};

// The same deliveries, driven backwards. Level t becomes top - t, where top is the highest level.
inline Map backwards(const Map& m, std::vector<double>& reduced, Kinds& top) {
    Map b = m;
    std::vector<double> turned(reduced.size());
    for (int i = 0; i <= m.n; ++i)
        for (int j = 0; j <= m.n; ++j) b.cost[m.at(i, j)] = m.c(j, i), turned[m.at(i, j)] = reduced[m.at(j, i)];
    reduced = std::move(turned);
    for (int k = 0; k < m.kinds; ++k) {
        top[k] = 0;
        for (int i = 1; i <= m.n; ++i) top[k] = std::max(top[k], m.hi(k, i));
        auto pause = [&](int i, int j) -> Amount& {
            return b.pause[(static_cast<std::size_t>(k) * (m.n + 1) + i) * (m.n + 1) + j];
        };
        for (int i = 1; i <= m.n; ++i) {
            b.low[m.at(k, i)] = top[k] - m.hi(k, i);
            b.high[m.at(k, i)] = top[k] - m.lo(k, i);
            b.last[m.at(k, i)] = top[k] - m.p(k, 0, i);
            pause(0, i) = top[k] - std::min(m.end(k, i), m.hi(k, i));
            for (int j = 1; j <= m.n; ++j) pause(i, j) = m.p(k, j, i);
        }
    }
    return b;
}

// The least reduced cost of the way home, from a stop at a level of kind 0. Visits are not
// remembered and levels are rounded down, so it is a lower bound.
class Homeward {
    Amount base_ = 0, width_ = 1, levels_ = 0;
    int n_ = 0;
    std::vector<double> value_;

public:
    void build(const Map& m, const std::vector<double>& reduced) {
        n_ = m.n;
        Amount top = 0, step = std::numeric_limits<Amount>::max();
        base_ = step;
        for (int i = 1; i <= m.n; ++i) {
            base_ = std::min(base_, m.lo(0, i)), top = std::max(top, m.hi(0, i));
            for (int j = 1; j <= m.n; ++j) if (i != j && m.c(i, j) < inf) step = std::min(step, m.p(0, i, j));
        }
        const Amount span = std::max<Amount>(top - base_, 0) + 1;
        width_ = std::clamp<Amount>(span / 1000, 1, std::max<Amount>(step, 1));
        levels_ = (span + width_ - 1) / width_;
        value_.assign(static_cast<std::size_t>(levels_) * (n_ + 1), inf);
        for (Amount t = levels_ - 1; t >= 0; --t)
            for (int i = 1; i <= n_; ++i) {
                const Amount now = std::max(t * width_ + base_, m.lo(0, i));
                if (now > m.hi(0, i) || (now - base_) / width_ != t) continue;
                double best = now <= m.end(0, i) && m.c(i, 0) < inf ? reduced[m.at(i, 0)] : inf;
                for (int j = 1; j <= n_; ++j) {
                    if (j == i || m.c(i, j) == inf) continue;
                    const Amount then = std::max(now + m.p(0, i, j), m.lo(0, j));
                    if (then <= m.hi(0, j)) best = std::min(best, reduced[m.at(i, j)] + (*this)(j, then));
                }
                value_[static_cast<std::size_t>(t) * (n_ + 1) + i] = best;
            }
    }
    double operator()(int i, Amount at) const {
        return value_[static_cast<std::size_t>((at - base_) / width_) * (n_ + 1) + i];
    }
};

struct Label {
    double value;
    Kinds at;
    Set seen, closed;  // visited and remembered, and out of reach altogether
    Set due;           // triples that were visited an odd number of times
    int stop, before;
    bool dead;
};

// Partial routes in one direction, in the order of their level of kind 0.
class Labels {
public:
    const Map m;
    const std::vector<double> reduced;
    const Triples& triples;
    Homeward home;
    std::vector<Label> all;
    std::vector<std::vector<int>> at;  // by stop, those that no other one dominates
    double limit = 0;                  // partial routes that cannot end below it are dropped

    Labels(Map map, std::vector<double> costs, const Triples& cuts)
        : m(std::move(map)), reduced(std::move(costs)), triples(cuts), at(static_cast<std::size_t>(m.n) + 1) {
        home.build(m, reduced);
        all.push_back(Label{0, {}, {}, {}, {}, 0, -1, false});
    }
    double r(int i, int j) const { return reduced[m.at(i, j)]; }

    bool step(const Label& from, int j, Label& to) const {
        if (from.closed.has(j) || m.c(from.stop, j) == inf || !m.go(from.stop, from.at, j, to.at)) return false;
        to.value = from.value + r(from.stop, j);
        to.due = from.due;
        if (!triples.price.empty()) {
            const Set& here = triples.at[static_cast<std::size_t>(j)];
            to.value += triples.sum(from.due & here);
            to.due = {from.due.a ^ here.a, from.due.b ^ here.b};
        }
        to.stop = j;
        to.dead = false;
        return true;
    }
    bool ends(const Label& l) const { return m.c(l.stop, 0) < inf && m.home(l.stop, l.at); }
    bool lower(const Label& a, const Label& b) const {
        for (int k = 0; k < m.kinds; ++k) if (a.at[k] > b.at[k]) return false;
        return true;
    }
    void trace(int id, std::vector<int>& stops) const {  // from the last stop to the first one
        for (int i = id; all[i].stop; i = all[i].before) stops.push_back(all[i].stop);
    }

    // near[j]: the stops that a route at j still remembers. quick: remember everything, but let
    // labels dominate regardless of their visits, which can miss routes. direct: no detour reaches
    // a stop earlier than the direct way.
    void extend(int id, const std::vector<Set>& near, bool quick, bool direct) {
        Label next;
        for (int j = 1; j <= m.n; ++j) {
            const Label& from = all[id];
            if (!step(from, j, next) || next.value + home(j, next.at[0]) > limit) continue;
            next.before = id;
            next.seen = quick ? from.seen : from.seen & near[j];
            next.seen.put(j);
            next.closed = next.seen;
            if (direct)
                for (int i = 1; i <= m.n; ++i)
                    for (int k = 0; k < m.kinds; ++k)
                        if (next.at[k] + m.p(k, j, i) > m.hi(k, i)) { next.closed.put(i); break; }
            insert(next, quick);
        }
    }

    bool empty() {
        while (!queue_.empty() && all[queue_.top().second].dead) queue_.pop();
        return queue_.empty();
    }
    Amount level() const { return queue_.top().first; }
    std::size_t waiting() const { return queue_.size(); }
    int pop() {
        const int id = queue_.top().second;
        queue_.pop();
        return id;
    }
    void push(const Label& l) {
        queue_.push({l.at[0], static_cast<int>(all.size())});
        all.push_back(l);
    }

private:
    using Item = std::pair<Amount, int>;
    std::priority_queue<Item, std::vector<Item>, std::greater<Item>> queue_;

    bool better(const Label& a, const Label& b, bool quick) const {
        if (a.value > b.value + 1e-10 || !lower(a, b)) return false;
        if (quick) return true;
        if (!a.closed.within(b.closed)) return false;
        // What the first one may still have to pay earlier than the second.
        const Set more{a.due.a & ~b.due.a, a.due.b & ~b.due.b};
        return (!more.a && !more.b) || a.value + triples.sum(more) <= b.value + 1e-10;
    }
    void insert(const Label& l, bool quick) {
        auto& list = at[l.stop];
        for (int i : list) if (better(all[i], l, quick)) return;
        std::size_t kept = 0;
        for (int i : list)
            if (better(l, all[i], quick)) all[i].dead = true; else list[kept++] = i;
        list.resize(kept);
        list.push_back(static_cast<int>(all.size()));
        push(l);
    }
};

constexpr std::size_t most_labels = 4'000'000;

// Labels from the other end, by stop and sorted by value, to complete a partial route.
class Endings {
    struct Ending {
        double value;  // without what the visit to the stop itself cost
        Kinds latest;
        Set seen, due;  // the triples before the visit to the stop
        Amount level;
        int id;
    };
    const Triples& triples_;
    int kinds_;
    std::vector<std::vector<Ending>> at_;

public:
    Endings(const Labels& back, const Kinds& top) : triples_(back.triples), kinds_(back.m.kinds), at_(back.at.size()) {
        for (std::size_t stop = 1; stop < at_.size(); ++stop) {
            const Set none{};
            const Set& here = triples_.price.empty() ? none : triples_.at[stop];
            for (int id : back.at[stop]) {
                const Label& l = back.all[id];
                Ending e{l.value, {}, l.seen, {l.due.a ^ here.a, l.due.b ^ here.b}, l.at[0], id};
                for (int k = 0; k < kinds_; ++k) e.latest[k] = top[k] - l.at[k];
                e.value -= triples_.sum(e.due & here);
                at_[stop].push_back(e);
            }
            std::sort(at_[stop].begin(), at_[stop].end(), [](const Ending& a, const Ending& b) {
                return a.value != b.value ? a.value < b.value : a.id < b.id;
            });
        }
    }
    // The cheapest ending for a label, as (value of the whole route, backward label).
    std::pair<double, int> best(const Label& l, double limit, Amount below = std::numeric_limits<Amount>::max()) const {
        std::pair<double, int> out{inf, -1};
        for (const Ending& e : at_[static_cast<std::size_t>(l.stop)]) {
            const double least = l.value + e.value;
            if (least > limit || least >= out.first) break;
            bool good = e.level < below;
            for (int k = 0; k < kinds_ && good; ++k) good = l.at[k] <= e.latest[k];
            const Set both = l.seen & e.seen;  // only the stop itself
            if (!good || both.a & (both.a - 1) || both.b & (both.b - 1) || (both.a && both.b)) continue;
            const double value = least + triples_.sum(l.due & e.due);
            if (value < out.first) out = {value, e.id};
        }
        return out.first <= limit ? out : std::pair<double, int>{inf, -1};
    }
};

class Price {
public:
    std::vector<Route> routes;
    double least = 0;  // the least reduced cost that was found
    bool complete = true;

    void run(const Map& m, const std::vector<double>& reduced, const Triples& triples, const std::vector<Set>& near,
             std::size_t most, double seconds, bool quick, bool direct) {
        const Clock clock(seconds);
        Labels ahead(m, reduced, triples);
        ahead.limit = -1e-7;
        struct Found { double value; int first, second; };
        std::vector<Found> found;
        auto finish = [&](int id) {
            const Label& l = ahead.all[id];
            const double value = l.value + (ahead.ends(l) ? ahead.r(l.stop, 0) : inf);
            if (value < -1e-7) found.push_back({value, id, -1});
        };
        auto slow = [&](long turn, std::size_t labels) {
            if (turn % 256 || (!clock.late() && labels < most_labels)) return false;
            complete = false;
            return true;
        };
        ahead.extend(0, near, quick, direct);
        if (quick) {
            for (long turn = 1; !ahead.empty() && !slow(turn, ahead.all.size()); ++turn) {
                const int id = ahead.pop();
                finish(id);
                ahead.extend(id, near, true, direct);
            }
            return collect(m, ahead, ahead, found, most);
        }
        std::vector<double> turned = reduced;
        Kinds top;
        const Map reverse = backwards(m, turned, top);
        Labels back(reverse, turned, triples);
        back.limit = -1e-7;
        back.extend(0, near, false, direct);
        // Forward labels up to some level, and backward labels above it. The side with less work
        // goes first, and the level is where they meet.
        std::vector<int> done{0};
        Amount meet = top[0];
        for (long turn = 1; !ahead.empty(); ++turn) {
            const bool behind = !back.empty();
            if (!behind || ahead.level() + back.level() > top[0] || slow(turn, ahead.all.size() + back.all.size())) {
                meet = ahead.level() - 1;
                break;
            }
            if (ahead.waiting() <= back.waiting()) {
                const int id = ahead.pop();
                done.push_back(id);
                finish(id);
                ahead.extend(id, near, false, direct);
            } else {
                back.extend(back.pop(), near, false, direct);
            }
        }
        // What starts ahead and crosses the level continues with an ending from behind.
        const Endings endings(back, top);
        Label next;
        for (int id : done) {
            if (ahead.all[id].dead) continue;
            double best = -1e-7;
            Found join{0, id, -1};
            for (int j = 1; j <= m.n; ++j) {
                const Label& from = ahead.all[id];
                if (!ahead.step(from, j, next) || next.at[0] <= meet) continue;
                next.seen = from.seen & near[j];
                next.seen.put(j);
                const auto [value, other] = endings.best(next, best, top[0] - meet);
                if (other >= 0 && value < best) best = value, join = {value, id, other};
            }
            if (join.second >= 0) found.push_back(join);
        }
        collect(m, ahead, back, found, most);
    }

private:
    // The best ones first, but not all of them through the same stops.
    template <class Found>
    void collect(const Map& m, const Labels& ahead, const Labels& back, std::vector<Found>& found, std::size_t most) {
        std::stable_sort(found.begin(), found.end(), [](const Found& a, const Found& b) { return a.value < b.value; });
        if (!found.empty()) least = found[0].value;
        std::vector<int> uses(static_cast<std::size_t>(m.n) + 1, 0);
        for (const Found& f : found) {
            if (routes.size() >= most) break;
            Route route{f.value, 0, {}};
            ahead.trace(f.first, route.stops);
            std::reverse(route.stops.begin(), route.stops.end());
            if (f.second >= 0) back.trace(f.second, route.stops);
            int top = 0;
            for (int s : route.stops) top = std::max(top, uses[static_cast<std::size_t>(s)]);
            if (top >= 10) continue;
            for (int s : route.stops) ++uses[static_cast<std::size_t>(s)];
            route.real = length(m, route.stops);
            routes.push_back(std::move(route));
        }
    }

public:
    static double length(const Map& m, const std::vector<int>& stops) {
        double sum = m.c(0, stops.front()) + m.c(stops.back(), 0);
        for (std::size_t i = 1; i < stops.size(); ++i) sum += m.c(stops[i - 1], stops[i]);
        return sum;
    }
};

class List {
    struct Hash {
        std::size_t operator()(const std::pair<Set, int>& k) const {
            Word h = k.first.a * 0x9E3779B97F4A7C15ull ^ (k.first.b + 0x517CC1B727220A95ull) * 0xC2B2AE3D27D4EB4Full;
            h ^= h >> 29;
            return static_cast<std::size_t>(h * 31 + static_cast<Word>(k.second));
        }
    };

public:
    std::vector<Route> routes;
    bool complete = true;

    // One route, the shortest, for every set of stops. Partial routes are only kept if an ending
    // brings them home below the limit.
    void run(const Map& m, const std::vector<double>& reduced, const Triples& triples, const std::vector<Set>& near,
             double limit, std::size_t most, double seconds, bool direct) {
        const Clock clock(seconds);
        std::vector<double> turned = reduced;
        Kinds top;
        const Map reverse = backwards(m, turned, top);
        Labels back(reverse, turned, triples);
        back.limit = limit;
        back.extend(0, near, false, direct);
        for (long turn = 1; !back.empty(); ++turn) {
            back.extend(back.pop(), near, false, direct);
            if (turn % 256 == 0 && (clock.late() || back.all.size() > most_labels)) {
                complete = false;
                return;
            }
        }
        const Endings endings(back, top);
        Labels ahead(m, reduced, triples);
        std::vector<double> real{0};
        std::unordered_map<std::pair<Set, int>, std::vector<int>, Hash> known;
        std::unordered_map<std::pair<Set, int>, std::pair<double, int>, Hash> cheapest;
        auto extend = [&](int id) {
            Label next;
            for (int j = 1; j <= m.n; ++j) {
                const Label& from = ahead.all[id];
                if (!ahead.step(from, j, next) || next.value + ahead.home(j, next.at[0]) > limit) continue;
                next.before = id;
                next.seen = from.seen;
                next.seen.put(j);
                next.closed = next.seen;
                if (endings.best(next, limit).second < 0) continue;
                const double length = real[static_cast<std::size_t>(id)] + m.c(from.stop, j);
                auto& same = known[{next.seen, j}];
                bool beaten = false;
                for (int i : same)
                    beaten = beaten || (real[static_cast<std::size_t>(i)] <= length + 1e-10 && ahead.lower(ahead.all[i], next));
                if (beaten) continue;
                std::size_t kept = 0;
                for (int i : same)
                    if (length <= real[static_cast<std::size_t>(i)] && ahead.lower(next, ahead.all[i])) ahead.all[i].dead = true;
                    else same[kept++] = i;
                same.resize(kept);
                same.push_back(static_cast<int>(ahead.all.size()));
                ahead.push(next);
                real.push_back(length);
            }
        };
        extend(0);
        for (long turn = 1; !ahead.empty(); ++turn) {
            const int id = ahead.pop();
            const Label& l = ahead.all[id];
            if (ahead.ends(l) && l.value + ahead.r(l.stop, 0) <= limit) {
                const double length = real[static_cast<std::size_t>(id)] + m.c(l.stop, 0);
                auto [it, fresh] = cheapest.try_emplace({l.seen, 0}, length, id);
                if (!fresh && length < it->second.first) it->second = {length, id};
            }
            extend(id);
            if (cheapest.size() > most || ahead.all.size() > most_labels || (turn % 256 == 0 && clock.late())) {
                complete = false;
                return;
            }
        }
        for (const auto& [key, best] : cheapest) {
            const Label& l = ahead.all[best.second];
            Route route{l.value + ahead.r(l.stop, 0), best.first, {}};
            ahead.trace(best.second, route.stops);
            std::reverse(route.stops.begin(), route.stops.end());
            routes.push_back(std::move(route));
        }
        std::sort(routes.begin(), routes.end(), [](const Route& a, const Route& b) {
            return a.value != b.value ? a.value < b.value : a.stops < b.stops;
        });
    }
};
}  // namespace deliveries
