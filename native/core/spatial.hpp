// Global optimization with nonlinear functions: branch and bound over boxes.
//
// In a box every function lies between straight lines, so a linear program gives a bound. Where
// its solution breaks a function, a line of the convex envelope is added, and when that no longer
// helps the box is divided. Boxes shrink by propagating bounds through rows and functions, and
// local search supplies the solutions. Bounds go through Rigor, and all lines carry the rounding
// errors of their computation.
#pragma once

#include <condition_variable>
#include <deque>
#include <memory>
#include <mutex>
#include <queue>
#include <thread>

#include "climb.hpp"
#include "composites.hpp"
#include "curvature.hpp"
#include "rigor.hpp"

namespace eiya {

struct Box {
    Bounds b;
    double bound = -inf;
    int depth = 0, split = -1;  // the variable whose division made this box
    std::int64_t id = 0, parent = 0;
    std::shared_ptr<const std::vector<Line>> lines;
    std::shared_ptr<const std::vector<Plane>> planes;
    bool convex = false;
};

class Spatial {
public:
    struct Settings {
        int threads = 1;
        std::uint64_t seed = 0;
        double seconds = 1e9, relative = 1e-6, absolute = 1e-7;
        bool draw = false;
    };
    struct Found { std::vector<double> x; double value; };
    struct Report { std::int64_t id, parent; int depth, state; double bound; };

    Landscape land;
    Settings settings;
    std::atomic<bool> stop{false};
    std::mutex news_mutex;
    std::deque<Found> found;
    std::deque<Report> drawn;
    std::atomic<std::int64_t> nodes{0}, unproven{0}, pivots{0}, open_count{0};
    std::atomic<double> best{inf}, bound{-inf};
    std::atomic<bool> finished{false}, exhausted{false}, endless{false}, unlimited{false};

    Spatial(Landscape l, Settings s) : land(std::move(l)), settings(s) { trace(), lattice(), records_.resize(land.base.n); }
    ~Spatial() { halt(); }
    void start() { main_ = std::thread([this] { run(); }); }
    void halt() {
        stop = true;
        wake_.notify_all();
        if (main_.joinable()) main_.join();
    }

private:
    // The decisions behind every variable, as long as they are few.
    static constexpr std::size_t few = 12;
    std::vector<double> base_;  // the variable takes values base + k only, or NaN
    void lattice() {
        base_.assign(land.base.n, NAN);
        for (int j : land.free)
            if (land.base.integral[j]) base_[j] = 0;
        const Sparse& rows = land.base.rows;
        for (const Curve& c : land.curves) {
            if (c.op != Op::affine) continue;
            double at = -land.base.lo[c.a];
            for (int e = rows.begin(c.a); e < rows.end(c.a); ++e)
                if (rows.index[e] != c.out)
                    at += rows.value[e] == std::floor(rows.value[e]) ? rows.value[e] * base_[rows.index[e]] : NAN;
            base_[c.out] = at;
        }
    }
    std::vector<std::vector<int>> behind_;
    void trace() {
        behind_.resize(land.base.n);
        for (int j : land.free) behind_[j] = {j};
        const Sparse& rows = land.base.rows;
        for (const Curve& c : land.curves) {
            std::vector<int> all;
            bool lost = false;
            auto add = [&](int j) {
                if (behind_[j].empty()) lost = true;
                all.insert(all.end(), behind_[j].begin(), behind_[j].end());
            };
            if (c.op == Op::affine) {
                for (int e = rows.begin(c.a); e < rows.end(c.a); ++e)
                    if (rows.index[e] != c.out) add(rows.index[e]);
            } else {
                add(c.a);
                if (c.op == Op::product) add(c.b);
            }
            std::sort(all.begin(), all.end());
            all.erase(std::unique(all.begin(), all.end()), all.end());
            if (lost || all.size() > few) all.clear();
            behind_[c.out] = std::move(all);
        }
    }
    // How much of the open gap the division of a variable has closed so far.
    struct Record { double sum = 0; int count = 0; };
    std::mutex record_mutex_;
    std::vector<Record> records_;
    void learn(int j, double share) {
        std::lock_guard<std::mutex> lock(record_mutex_);
        records_[j].sum += std::min(1.0, std::max(0.0, share));
        ++records_[j].count;
    }
    Record record(int j) {
        std::lock_guard<std::mutex> lock(record_mutex_);
        return records_[j];
    }
    struct Later {
        bool operator()(const Box& a, const Box& b) const { return a.bound > b.bound; }
    };
    std::thread main_;
    std::mutex mutex_;
    std::condition_variable wake_;
    std::vector<Box> heap_;  // smallest bound first
    std::vector<Box> deep_;  // last in, first out, once the heap has filled its memory
    double deep_low_ = inf;  // no bound in deep_ is below this
    std::vector<double> doing_;
    int idle_ = 0;
    std::int64_t ids_ = 1;
    double lost_ = inf;  // smallest bound of boxes that were given up
    std::vector<double> champion_;
    Clock::time_point began_;

    bool late() const { return stop || seconds_since(began_) > settings.seconds; }
    double cutoff() const {
        const double v = best.load(std::memory_order_relaxed);
        return std::isfinite(v) ? v - room(v) : inf;
    }
    double room(double v) const { return std::max(settings.absolute, settings.relative * std::fabs(v)); }
    void draw(const Box& n, int state) {
        if (!settings.draw) return;
        std::lock_guard<std::mutex> lock(news_mutex);
        if (drawn.size() < 4000) drawn.push_back({n.id, n.parent, n.depth, state, n.bound});
    }
    void offer(const std::vector<double>& x) {
        const double v = land.cost(x);
        std::lock_guard<std::mutex> lock(news_mutex);
        if (v >= best.load()) return;
        best = v;
        champion_ = x;
        found.push_back({x, v});
        if (endless && v < -1e20) unlimited = true, stop = true;
    }

    struct Worker;
    void run();
    void roots(Worker& w, Bounds& b);
    void tidy(const Bounds& b);
    void starts(Worker& w, const Bounds& b, int from, int step, int count);
    double reach(Worker& w, const Bounds& b, int j, double sign, int rounds = 40);
    void tighten(Worker& w);
    std::shared_ptr<const Bounds> known_;  // limits that hold for every box
    std::int64_t review_ = 200;
    std::shared_ptr<const Bounds> known() {
        std::lock_guard<std::mutex> lock(news_mutex);
        return known_;
    }
    void push(Box&& n);
    bool pop(int who, Box& n);
    void settle();
};

struct Spatial::Worker {
    Spatial& s;
    const Landscape& land;
    int who;
    std::mt19937_64 random;
    Rigor rigor;
    DualSimplex lp;
    Climber climber;
    Curvature curvature;
    Composites composites;
    Model work;
    std::vector<Line> lines;
    std::vector<Plane> planes;
    std::vector<double> x, y;
    std::vector<int> fractional;

    Worker(Spatial& search, int number)
        : s(search), land(search.land), who(number), random(search.settings.seed * 7919 + number),
          climber(search.land), curvature(search.land), composites(search.land) {}

    // Shrink the box with rows, functions and the best known value. False if nothing is left.
    bool shrink(Bounds& b, int rounds = 12) {
        const Model& p = land.base;
        for (int round = 0; round < rounds; ++round) {
            double moved = 0;
            auto cut = [&](int j, Range r) {
                if (p.integral[j]) r = {std::ceil(r.lo - 1e-9), std::floor(r.hi + 1e-9)};
                const double width = b.ub[j] - b.lb[j];
                const double tiny = 1e-13 * (1 + std::max(std::fabs(r.lo), std::fabs(r.hi)));
                if (r.lo > b.lb[j]) {
                    if (r.lo > b.ub[j] + tiny) return false;
                    const double v = std::min(r.lo, b.ub[j]);
                    moved = std::max(moved, std::isfinite(width) ? (v - b.lb[j]) / (width + 1e-300) : 1.0);
                    b.lb[j] = v;
                }
                if (r.hi < b.ub[j]) {
                    if (r.hi < b.lb[j] - tiny) return false;
                    const double v = std::max(r.hi, b.lb[j]);
                    moved = std::max(moved, std::isfinite(width) ? (b.ub[j] - v) / (width + 1e-300) : 1.0);
                    b.ub[j] = v;
                }
                return true;
            };
            // Forwards through sums and functions, then rows, so that one round reaches the end.
            for (const Curve& c : land.curves) {
                if (c.op == Op::affine) {
                    if (!row(b, c.a, cut)) return false;
                    continue;
                }
                if (c.op == Op::product) {
                    const Range a{b.lb[c.a], b.ub[c.a]};
                    const Range q{b.lb[c.b], b.ub[c.b]};
                    if (!cut(c.out, times(a, q))) return false;
                    for (int side : {0, 1}) {  // a = out / b if b keeps its sign
                        const int from = side ? c.a : c.b, to = side ? c.b : c.a;
                        const double lo = b.lb[from], hi = b.ub[from];
                        if (lo > 1e-12 || hi < -1e-12)
                            if (!cut(to, times({b.lb[c.out], b.ub[c.out]}, widened(1 / hi, 1 / lo)))) return false;
                    }
                    continue;
                }
                const Range d = domain(c);
                if (!cut(c.a, d)) return false;
                if (!cut(c.out, image(c, b.lb[c.a], b.ub[c.a]))) return false;
                if (!cut(c.a, preimage(c, {b.lb[c.out], b.ub[c.out]}, b.lb[c.a], b.ub[c.a]))) return false;
            }
            for (int i = 0; i < p.m; ++i)
                if (!land.defines[i] && !row(b, i, cut)) return false;
            for (auto c = land.curves.rbegin(); c != land.curves.rend(); ++c)
                if (c->op == Op::affine && !row(b, c->a, cut)) return false;
            if (!below_best(b, cut)) return false;
            if (moved < 0.02) break;
        }
        return true;
    }

    // Limits that one row implies for its variables.
    template <class Cut>
    bool row(const Bounds& b, int i, Cut cut) {
        const Model& p = land.base;
        const int from = p.rows.begin(i), to = p.rows.end(i);
        for (int side : {1, -1}) {  // sum <= high, then -sum <= -low
            const double limit = side > 0 ? p.hi[i] : -p.lo[i];
            if (!std::isfinite(limit)) continue;
            double low = 0, size = std::fabs(limit);
            int open = 0, which = -1;
            auto least = [&](int e) {
                const double c = side * p.rows.value[e];
                return c * (c > 0 ? b.lb[p.rows.index[e]] : b.ub[p.rows.index[e]]);
            };
            for (int e = from; e < to; ++e) {
                if (p.rows.value[e] == 0) continue;
                const double v = least(e);
                if (std::isfinite(v)) low += v, size += std::fabs(v);
                else ++open, which = e;
            }
            const double room = 1e-15 * (to - from + 3) * size + 1e-300;
            if (open == 0 && low - room > limit + p.allowed[i]) return false;
            if (open > 1) continue;
            for (int e = from; e < to; ++e) {
                const double c = side * p.rows.value[e];
                if (c == 0 || (open && e != which)) continue;
                const double v = (limit - (open ? low : low - least(e)) + room) / c;
                if (!cut(p.rows.index[e], c > 0 ? Range{-inf, v} : Range{v, inf})) return false;
            }
        }
        return true;
    }

    // cost x <= best value, as one more row.
    template <class Cut>
    bool below_best(const Bounds& b, Cut cut) {
        const double limit = s.best.load(std::memory_order_relaxed);
        if (!std::isfinite(limit)) return true;
        const Model& p = land.base;
        double low = 0, size = std::fabs(limit);
        int open = 0, which = -1;
        for (int j = 0; j < p.n; ++j) {
            if (p.cost[j] == 0) continue;
            const double at = p.cost[j] > 0 ? b.lb[j] : b.ub[j];
            if (std::isfinite(at)) low += p.cost[j] * at, size += std::fabs(p.cost[j] * at);
            else ++open, which = j;
        }
        if (open > 1) return true;
        const double room = 1e-12 * size + 1e-12;
        for (int j = 0; j < p.n; ++j) {
            const double c = p.cost[j];
            if (c == 0 || (open && j != which)) continue;
            const double at = c > 0 ? b.lb[j] : b.ub[j];
            const double rest = open ? low : low - c * at, most = (limit - rest + room) / c;
            if (!cut(j, c > 0 ? Range{-inf, most} : Range{most, inf})) return false;
        }
        return true;
    }

    // What the ranges alone say about the objective.
    double interval(const Bounds& b) const {
        const Model& p = land.base;
        double low = 0, size = 0;
        for (int j = 0; j < p.n; ++j) {
            if (p.cost[j] == 0) continue;
            const double v = p.cost[j] * (p.cost[j] > 0 ? b.lb[j] : b.ub[j]);
            low += v, size += std::fabs(v);
        }
        return std::isfinite(size) ? low - 1e-14 * p.n * size : -inf;
    }

    void build() {
        const Model& p = land.base;
        work.n = p.n;
        work.m = p.m;
        work.rows = p.rows;
        work.lo = p.lo;
        work.hi = p.hi;
        work.cost = p.cost;
        work.integral = p.integral;
        std::vector<int> at;
        std::vector<double> what;
        for (const Line& l : lines) {
            at.assign(1, l.out);
            what.assign(1, 1.0);
            auto add = [&](int j, double c) {
                if (j < 0 || c == 0) return;
                for (std::size_t i = 0; i < at.size(); ++i)
                    if (at[i] == j) { what[i] += c; return; }
                at.push_back(j);
                what.push_back(c);
            };
            add(l.a, l.ca);
            add(l.b, l.cb);
            work.add_row(at, what, l.low, l.high);
        }
        for (const Plane& t : planes) work.add_row(t.index, t.value, t.low, inf);
        work.finish();
    }

    // Linear programs want limits. Where a variable has none it gets a distant one, and an
    // answer counts only if no price pushes against such a limit (`proven`).
    static constexpr double far = 1e7;
    static Bounds limited(Bounds b) {
        for (std::size_t j = 0; j < b.lb.size(); ++j) {
            if (!std::isfinite(b.lb[j])) b.lb[j] = std::min(-far, b.ub[j] - far);
            if (!std::isfinite(b.ub[j])) b.ub[j] = std::max(far, b.lb[j] + far);
        }
        return b;
    }
    bool leans(const Bounds& real) const {
        double size = 0;
        for (double d : rigor.reduced()) size = std::max(size, std::fabs(d));
        for (std::size_t j = 0; j < real.lb.size(); ++j) {
            const double d = rigor.reduced()[j];
            if (std::fabs(d) > 1e-11 * (1 + size) && !std::isfinite(d > 0 ? real.lb[j] : real.ub[j]))
                return true;
        }
        return false;
    }
    double proven(const Model& q, const Bounds& real, const Bounds& used) {
        const double v = rigor.objective(q, lp.prices(), used);
        return leans(real) ? -inf : v;
    }

    // Where moving away from a limit costs more than there is to gain, the range ends earlier.
    // The prices belong to the bound `here`, which may be weaker than what the box inherited.
    bool priced(Box& n, double here) {
        const double gain = s.cutoff() - here;
        if (!(gain >= 0) || !std::isfinite(gain)) return false;
        bool much = false;
        for (int j = 0; j < land.base.n; ++j) {
            const double d = rigor.reduced()[j], width = n.b.ub[j] - n.b.lb[j];
            if (!(std::fabs(d) * width > gain * 1.02) || std::fabs(d) < 1e-7) continue;
            const double reach = gain / std::fabs(d) * (1 + 1e-9) + 1e-9;
            const double side = d > 0 ? n.b.lb[j] : n.b.ub[j];
            if (!std::isfinite(side) || reach >= width) continue;
            if (d > 0) n.b.ub[j] = side + reach; else n.b.lb[j] = side - reach;
            if (land.base.integral[j])
                n.b.ub[j] = std::floor(n.b.ub[j] + 1e-9), n.b.lb[j] = std::ceil(n.b.lb[j] - 1e-9);
            much = much || reach < 0.9 * width;
        }
        return much;
    }

    // Bound the box with a relaxation. Returns false if the box is done.
    bool relax(Box& n, int rounds) {
        const Model& p = land.base;
        std::vector<signed char> status;
        double last = n.bound, here = -inf;
        int extra = 0;
        x.resize(p.n);
        for (int round = 0;; ++round) {
            build();
            const Bounds used = limited(n.b);
            work.lb = used.lb;
            work.ub = used.ub;
            lp.load(work);
            if (!status.empty()) lp.install(status);
            const long before = lp.iterations;
            LpStatus state = lp.solve(s.cutoff(), 3000 + 20L * work.m, s.stop);
            const auto unsure = [&] {
                return state == LpStatus::trouble ||
                       (state == LpStatus::infeasible &&
                        !(rigor.excludes(work, lp.ray(), used, s.cutoff()) && !leans(n.b)));
            };
            if (!status.empty() && unsure()) {  // once more, without the old basis
                lp.load(work);
                state = lp.solve(s.cutoff(), 3000 + 20L * work.m, s.stop);
            }
            s.pivots += lp.iterations - before;
            if (state == LpStatus::infeasible) {
                if (rigor.excludes(work, lp.ray(), used, s.cutoff()) && !leans(n.b)) return false;
                ++odd;
                return true;  // the numbers do not prove it, so the box is divided
            }
            if (state != LpStatus::trouble)
                n.bound = std::max(n.bound, here = proven(work, n.b, used));
            if (n.bound >= s.cutoff()) return false;
            if (state != LpStatus::optimal) { ++odd; return true; }
            for (int j = 0; j < p.n; ++j) x[j] = std::min(used.ub[j], std::max(used.lb[j], lp.value(j)));
            const bool narrowed = std::isfinite(s.best.load()) && priced(n, here);
            if (narrowed) {
                ++extra;
                if (!shrink(n.b, 4)) return false;
                for (int j = 0; j < p.n; ++j) x[j] = std::min(n.b.ub[j], std::max(n.b.lb[j], x[j]));
            }
            // Shorter ranges make better lines, so another look pays.
            const bool again = narrowed && extra <= 3;
            if ((round >= rounds && !again) || s.late()) return true;
            const bool slow = !again && round > (n.depth == 0 ? 10 : 1) && n.bound - last < 1e-3 * std::fabs(s.best.load() - n.bound);
            if (slow) return true;
            last = n.bound;
            // Drop lines that do not matter here, add the ones that are broken.
            status = lp.status();
            std::vector<Line> kept;
            std::vector<signed char> states(status.begin(), status.begin() + p.n + p.m);
            for (std::size_t i = 0; i < lines.size(); ++i)
                if (status[p.n + p.m + i] != eiya::basic)
                    kept.push_back(lines[i]), states.push_back(status[p.n + p.m + i]);
            bool more = false;
            for (const Curve& c : land.curves) {
                if (c.op == Op::affine) continue;
                const auto add = [&](const Line& l) {
                    const double scale = 1 + std::fabs(l.ca) + std::fabs(l.cb);
                    if (l.violation(x) > 1e-7 * scale * (1 + std::fabs(x[l.out]) * 1e-2))
                        kept.push_back(l), states.push_back(eiya::basic), more = true;
                };
                support(c, n.b, x, add);
                if (c.op != Op::product && std::isfinite(s.base_[c.a]))
                    between(c, n.b.lb[c.a], n.b.ub[c.a], x[c.a], s.base_[c.a], add);
            }
            std::size_t used_planes = 0;
            for (std::size_t i = 0; i < planes.size(); ++i) {
                const signed char state = status[p.n + p.m + lines.size() + i];
                if (state == eiya::basic) continue;
                states.push_back(state);
                if (used_planes != i) planes[used_planes] = std::move(planes[i]);
                ++used_planes;
            }
            planes.resize(used_planes);
            composites.support(x, [&](Plane&& t) { planes.push_back(std::move(t)), more = true; });
            if (!more && !again) return true;
            lines = std::move(kept);
            status = std::move(states);
        }
    }
    long odd = 0;

    // Turn a point of the relaxation into a solution.
    void round_and_climb(const Box& n, bool climb) {
        y = x;
        for (int j : land.free)
            if (land.base.integral[j]) y[j] = std::round(y[j]);
        bool fine = false;
        std::vector<double> z = y;
        if (land.complete(z)) {
            land.broken(z, fine);
            if (fine) s.offer(z);
        }
        if (climb && climber.run(y, n.b, 60, s.stop)) s.offer(y);
    }

    // The variable whose division promises most: fractional integers first, then the argument of
    // the function that the relaxation breaks most, weighted by what its lines are worth.
    int choose(const Box& n, double& at) {
        const Model& p = land.base;
        int best = -1;
        double most = 1e-6;
        for (int j = 0; j < p.n; ++j)
            if (p.integral[j] && n.b.ub[j] - n.b.lb[j] > 0.5) {
                const double f = std::fabs(x[j] - std::round(x[j]));
                if (f > most) most = f, best = j;
            }
        if (best >= 0) { at = x[best]; return best; }
        most = 0;
        std::vector<double> worth(p.n, 0.0);
        const auto& price = lp.prices();
        for (std::size_t i = 0; i < lines.size() && p.m + i < price.size(); ++i)
            worth[lines[i].out] += std::fabs(price[p.m + i]);
        std::vector<double> scores(p.n, 0.0);
        auto length = [&](const Bounds& b, int v) { return std::min(b.ub[v] - b.lb[v], far); };
        auto width = [&](int v) { return length(n.b, v) / (1e-12 + length(root, v)); };
        auto wide = [&](int v) { return n.b.ub[v] - n.b.lb[v] > 1e-11 * (1 + std::fabs(x[v])); };
        for (const Curve& c : land.curves) {
            if (c.op == Op::affine) continue;
            const double truth = c.op == Op::product ? x[c.a] * x[c.b] : value(c, x[c.a]);
            double error = std::fabs(x[c.out] - truth);
            if (!std::isfinite(error)) error = 1e6;
            const double score = error * (worth[c.out] + 1e-4);
            if (!(score > 0)) continue;
            const std::vector<int>& decisions = s.behind_[c.out];
            if (decisions.empty()) {
                int j = c.a;
                if (c.op == Op::product && width(c.b) > width(c.a)) j = c.b;
                if (wide(j)) scores[j] += score;
                continue;
            }
            // Dividing a decision tightens every function above it.
            double all = 0;
            for (int j : decisions) all += width(j);
            for (int j : decisions)
                if (wide(j)) scores[j] += score * width(j) / (all + 1e-300);
        }
        ranking.clear();
        for (int j = 0; j < p.n; ++j)
            if (scores[j] > 0) ranking.push_back(j);
        const std::size_t top = std::min<std::size_t>(ranking.size(), 6);
        std::partial_sort(ranking.begin(), ranking.begin() + top, ranking.end(),
                          [&](int i, int j) { return scores[i] > scores[j]; });
        ranking.resize(top);
        if (top) best = ranking[0];
        if (top > 1 && std::isfinite(s.best.load())) best = experienced(n, scores);
        if (best < 0) {  // the relaxation is exact here, or nothing is left to divide
            double widest = 1e-9;
            for (const Curve& c : land.curves) {
                if (c.op == Op::affine) continue;
                const double w = n.b.ub[c.a] - n.b.lb[c.a];
                if (w > widest) widest = w, best = c.a;
            }
            for (int j = 0; j < p.n && best < 0; ++j)
                if (p.integral[j] && n.b.ub[j] > n.b.lb[j]) best = j;
            if (best >= 0) at = middle(n.b)[best];
            return best;
        }
        at = place(n, best);
        return best;
    }
    std::vector<int> ranking;

    // Where to divide the range of a variable.
    double place(const Box& n, int best) const {
        const double l = n.b.lb[best], u = n.b.ub[best], w = u - l;
        if (!std::isfinite(w)) {  // outwards in growing steps
            const double near = std::min(std::max(x[best], -1e5), 1e5);
            return std::isfinite(l)   ? l + std::max({1.0, std::fabs(l), near - l})
                   : std::isfinite(u) ? u - std::max({1.0, std::fabs(u), u - near})
                                      : near;
        }
        const double at = 0.7 * x[best] + 0.3 * (0.5 * (l + u));
        return std::min(std::max(at, l + 0.12 * w), u - 0.12 * w);
    }

    // Among promising variables, take the one whose division has closed most of the gap. Without
    // experience, try both halves: a poor choice high up in the tree multiplies all work below.
    int experienced(const Box& n, const std::vector<double>& scores) {
        double most = -1;
        int choice = ranking[0];
        const std::vector<int> candidates = ranking;
        for (int j : candidates) {
            if (scores[j] < 0.02 * scores[candidates[0]]) break;
            Record r = s.record(j);
            if (r.count < 8 && n.depth < 30) {
                attempt(n, j);
                r = s.record(j);
            }
            const double value = (r.count ? r.sum / r.count : 0) + 1e-3 * scores[j] / scores[candidates[0]];
            if (value > most) most = value, choice = j;
        }
        return choice;
    }
    void attempt(const Box& n, int j) {
        const std::vector<Line> lines_before = lines;
        const std::vector<Plane> planes_before = planes;
        const std::vector<double> x_before = x;
        const long odd_before = odd;
        const double at = place(n, j), gap = s.cutoff() - n.bound;
        const bool integer = land.base.integral[j];
        for (bool up : {false, true}) {
            Box child;
            child.b = n.b;
            child.bound = n.bound;
            child.depth = n.depth + 1;
            if (up) child.b.lb[j] = integer ? std::floor(at) + 1 : at;
            else child.b.ub[j] = integer ? std::floor(at) : at;
            lines = lines_before, planes = planes_before, x = x_before;
            const bool open = child.b.lb[j] <= child.b.ub[j] && shrink(child.b, 4) && relax(child, 1);
            if (gap > 0) s.learn(j, open ? (child.bound - n.bound) / gap : 1);
        }
        lines = lines_before, planes = planes_before, x = x_before, odd = odd_before;
    }
    Bounds root;

    // A box in which no function has room left is decided by one point: that of the relaxation,
    // which is exact here, or the box itself if it is a point.
    bool settled(const Box& n) {
        std::vector<double> z = odd ? middle(n.b) : x;
        bool point = true, fine = false;
        for (int j : land.free) {
            point = point && n.b.ub[j] - n.b.lb[j] <= 1e-9 * (1 + std::fabs(z[j]));
            if (land.base.integral[j]) z[j] = std::round(z[j]);
        }
        if (!land.complete(z)) return point;
        land.broken(z, fine, 1);
        if (fine) s.offer(z);
        if (fine && (point || land.cost(z) <= n.bound + s.room(s.best.load()))) return true;
        land.broken(z, fine, 2);
        return point && !fine;
    }

    // Fix one integer variable after the other and let the rows react. False if that fails.
    bool settle_integers(Bounds b) {
        const Model& p = land.base;
        std::vector<int> order;
        for (int j : land.free)
            if (p.integral[j]) order.push_back(j);
        auto distance = [&](int j) { return std::fabs(x[j] - std::round(x[j])); };
        std::sort(order.begin(), order.end(), [&](int i, int j) { return distance(i) < distance(j); });
        for (int j : order) {
            if (b.lb[j] == b.ub[j]) continue;
            double v = std::round(std::min(b.ub[j], std::max(b.lb[j], x[j])));
            bool good = false;
            for (int side = 0; side < 2 && !good; ++side) {
                Bounds c = b;
                c.lb[j] = c.ub[j] = v;
                good = shrink(c, 3);
                if (good) b = std::move(c);
                else v += x[j] > v || v == b.lb[j] ? 1 : -1;
                if (!good && (v < b.lb[j] || v > b.ub[j])) return false;
            }
            if (!good) return false;
        }
        y = x;
        for (int j : land.free) y[j] = std::min(b.ub[j], std::max(b.lb[j], y[j]));
        if (!climber.run(y, b, 60, s.stop)) return false;
        s.offer(y);
        return true;
    }

    // Work on one box. True if `next` holds a child to go on with at once.
    bool handle(Box n, Box& next, bool dive) {
        const double before = n.bound, limit = s.cutoff();
        divided = false;
        const bool more = process(n, next, dive);
        if (n.split >= 0 && std::isfinite(limit) && limit > before && std::isfinite(before))
            s.learn(n.split, divided ? (n.bound - before) / (limit - before) : 1);
        return more;
    }
    bool divided = false;

    bool process(Box& n, Box& next, bool dive) {
        ++s.nodes;
        if (!std::isfinite(s.best.load()) && *land.share < 1 &&
            (s.nodes > 20000 || seconds_since(s.began_) > 0.3 * s.settings.seconds))
            *land.share = 1;
        if (const auto known = s.known()) {
            for (std::size_t j = 0; j < n.b.lb.size(); ++j) {
                n.b.lb[j] = std::max(n.b.lb[j], known->lb[j]);
                n.b.ub[j] = std::min(n.b.ub[j], known->ub[j]);
                if (n.b.lb[j] > n.b.ub[j]) { s.draw(n, 2); return false; }
            }
        }
        if (n.bound >= s.cutoff() || !shrink(n.b)) { s.draw(n, 2); return false; }
        n.bound = std::max(n.bound, interval(n.b));
        lines = n.lines ? *n.lines : std::vector<Line>();
        planes = n.planes ? *n.planes : std::vector<Plane>();
        odd = 0;
        if (!relax(n, n.depth == 0 ? 200 : 4)) { s.draw(n, 2); return false; }
        const bool climb = n.depth < 6 || !std::isfinite(s.best.load()) || random() % 64 == 0;
        if (!odd) round_and_climb(n, climb);
        if (!odd && whole && (std::isfinite(s.best.load()) ? random() % 128 == 0 : n.depth % 4 == 0))
            settle_integers(n.b);
        if (n.bound >= s.cutoff() || !flatten(n)) { s.draw(n, 3); return false; }
        double at = 0;
        if (odd) x = middle(n.b);
        const int j = choose(n, at);
        if (j < 0 && settled(n)) { s.draw(n, 2); return false; }
        if (j < 0) {
            // Too small to divide. Its bound stays part of the answer.
            ++s.unproven;
            std::lock_guard<std::mutex> lock(s.mutex_);
            s.lost_ = std::min(s.lost_, n.bound);
            return false;
        }
        divided = true;
        s.draw(n, 1);
        auto shared = std::make_shared<const std::vector<Line>>(lines);
        auto flat = planes.empty() ? nullptr : std::make_shared<const std::vector<Plane>>(planes);
        const bool above = x[j] > at || (x[j] == at && random() % 2);
        bool more = false;
        for (bool up : {false, true}) {
            Box child;
            child.b = n.b;
            child.bound = n.bound;
            child.depth = n.depth + 1;
            child.parent = n.id;
            child.split = j;
            child.lines = shared;
            child.planes = flat;
            child.convex = n.convex;
            const bool integer = land.base.integral[j];
            const double split = integer ? std::floor(at) : at;
            if (up) child.b.lb[j] = integer ? split + 1 : split; else child.b.ub[j] = split;
            if (!(child.b.lb[j] <= child.b.ub[j])) continue;
            if (dive && up == above) next = std::move(child), more = true;
            else s.push(std::move(child));
        }
        return more;
    }
    const bool whole = std::any_of(land.free.begin(), land.free.end(), [&](int j) { return land.base.integral[j]; });
    // Close to the best plan, boxes would multiply: lines for single functions cannot follow
    // the curved valley around it. But there the objective, together with the rows at their
    // prices, is convex as a whole, and a tangent plane bounds it exactly. False if that ends it.
    bool flatten(Box& n) {
        if (!curvature.useful() || !std::isfinite(s.best.load()) || odd) return true;
        if (!n.convex && n.depth % curvature.pace()) return true;
        n.convex = false;
        const Model& p = land.base;
        std::vector<double> z = x, g, weight;
        for (int round = 0; round < 6; ++round) {
            weight = p.cost;
            for (int i = 0; i < p.m; ++i) {
                const double y = land.defines[i] ? 0 : lp.prices()[i];
                if (y == 0) continue;
                for (int e = p.rows.begin(i); e < p.rows.end(i); ++e)
                    weight[p.rows.index[e]] -= y * p.rows.value[e];
            }
            if (!curvature.convex(n.b, weight)) return true;
            n.convex = true;
            // The best place for a plane is the minimum on the box, then the new relaxation.
            z = x;
            if (round == 0) {
                if (climber.run(z, n.b, 60, s.stop)) {
                    if (integral(z)) s.offer(z);
                } else {
                    z = x;
                }
            }
            if (!climber.tangent(z, weight, g)) return true;
            double low = 0, size = 0;
            for (int j = 0; j < p.n; ++j) low += weight[j] * z[j], size += std::fabs(weight[j] * z[j]);
            for (std::size_t i = 0; i < g.size(); ++i)
                low -= g[i] * z[land.free[i]], size += std::fabs(g[i] * z[land.free[i]]);
            // What rounding may have changed, including the slope itself.
            double loose = 1e-13 * size + 1e-15;
            for (std::size_t i = 0; i < g.size(); ++i) {
                const double edge = std::max(std::fabs(n.b.lb[land.free[i]]), std::fabs(n.b.ub[land.free[i]]));
                loose += 1e-13 * std::fabs(g[i]) * std::min(edge, far);
            }
            Plane t{{}, {}, low - loose};
            for (std::size_t i = 0; i < g.size(); ++i) weight[land.free[i]] -= g[i];
            for (int j = 0; j < p.n; ++j)
                if (weight[j] != 0) t.index.push_back(j), t.value.push_back(weight[j]);
            if (t.index.empty()) return true;
            planes.push_back(std::move(t));
            const double before = n.bound;
            if (!relax(n, 1)) return false;
            if (odd || n.bound - before < 0.1 * (s.best.load() - n.bound)) break;
        }
        return true;
    }
    bool integral(const std::vector<double>& z) const {
        for (int j : land.free)
            if (land.base.integral[j] && std::fabs(z[j] - std::round(z[j])) > 1e-9) return false;
        return true;
    }
    static std::vector<double> middle(const Bounds& b) {
        std::vector<double> v(b.lb.size());
        for (std::size_t j = 0; j < v.size(); ++j) {
            const bool low = std::isfinite(b.lb[j]), high = std::isfinite(b.ub[j]);
            v[j] = low && high ? 0.5 * (b.lb[j] + b.ub[j])
                   : low       ? b.lb[j] + 1 + std::fabs(b.lb[j])
                   : high      ? b.ub[j] - 1 - std::fabs(b.ub[j])
                               : 0;
        }
        return v;
    }
};

inline void Spatial::push(Box&& n) {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        n.id = ++ids_;
        draw(n, 0);
        if (heap_.size() * land.base.n < 40'000'000) {
            heap_.push_back(std::move(n));
            std::push_heap(heap_.begin(), heap_.end(), Later());
        } else {
            deep_low_ = std::min(deep_low_, n.bound);
            deep_.push_back(std::move(n));
        }
        open_count = static_cast<std::int64_t>(heap_.size() + deep_.size());
    }
    wake_.notify_one();
}

inline void Spatial::settle() {  // with mutex_ held
    double low = lost_;
    for (double v : doing_) low = std::min(low, v);
    if (!heap_.empty()) low = std::min(low, heap_.front().bound);
    if (!deep_.empty()) low = std::min(low, deep_low_);
    if (low == inf) return;
    if (low > bound.load()) bound = std::min(low, best.load());
}

inline bool Spatial::pop(int who, Box& n) {
    std::unique_lock<std::mutex> lock(mutex_);
    doing_[who] = inf;
    ++idle_;
    settle();
    while (heap_.empty() && deep_.empty()) {
        if (idle_ == settings.threads || late()) {
            if (idle_ == settings.threads && !late()) exhausted = true;
            wake_.notify_all();
            return false;
        }
        wake_.wait_for(lock, std::chrono::milliseconds(20));
    }
    if (late()) return false;
    if (!deep_.empty()) {
        n = std::move(deep_.back());
        deep_.pop_back();
        if (deep_.empty()) deep_low_ = inf;
    } else {
        std::pop_heap(heap_.begin(), heap_.end(), Later());
        n = std::move(heap_.back());
        heap_.pop_back();
    }
    doing_[who] = n.bound;
    --idle_;
    open_count = static_cast<std::int64_t>(heap_.size() + deep_.size());
    return true;
}

// Largest value of sign x_j over all points that are at least as good as the best one, by a
// relaxation of that set. Infinity if it does not say.
inline double Spatial::reach(Worker& w, const Bounds& b, int j, double sign, int rounds) {
    const Model& p = land.base;
    Model q = p;
    q.cost.assign(p.n, 0.0);
    q.cost[j] = -sign;
    std::vector<int> at;
    std::vector<double> what;
    for (int i = 0; i < p.n; ++i)
        if (p.cost[i] != 0) at.push_back(i), what.push_back(p.cost[i]);
    if (!at.empty()) q.add_row(at, what, -inf, best.load());
    double most = inf;
    std::vector<double> x(p.n);
    for (int round = 0; round < rounds && !late(); ++round) {
        const Bounds wide = w.limited(b);
        q.lb = wide.lb;
        q.ub = wide.ub;
        q.finish();
        w.lp.load(q);
        if (w.lp.solve(inf, 3000 + 20L * q.m, stop) != LpStatus::optimal) return most;
        most = std::min(most, -w.proven(q, b, wide));
        for (int i = 0; i < p.n; ++i) x[i] = w.lp.value(i);
        const int rows = q.m;
        for (const Curve& c : land.curves) {
            if (c.op == Op::affine) continue;
            support(c, b, x, [&](const Line& l) {
                if (l.violation(x) <= 1e-6 * (1 + std::fabs(x[l.out]))) return;
                at.assign({l.out, l.a});
                what.assign({1.0, l.ca});
                if (l.b >= 0) {
                    if (l.b == l.a) what[1] += l.cb;
                    else at.push_back(l.b), what.push_back(l.cb);
                }
                q.add_row(at, what, l.low, l.high);
            });
        }
        if (q.m == rows) break;
    }
    return most;
}

// Shorten the ranges of all arguments of functions with linear programs, for every box at once.
inline void Spatial::tighten(Worker& w) {
    const auto before = known();
    Bounds b = before ? *before : w.root;
    std::vector<char> seen(land.base.n, 0);
    std::vector<int> targets;
    auto want = [&](int j) {
        if (!seen[j]) seen[j] = 1, targets.push_back(j);
    };
    for (const Curve& c : land.curves)
        if (c.op != Op::affine) {
            want(c.a);
            if (c.op == Op::product) want(c.b);
        }
    const auto from = Clock::now();
    const double allowed = std::min(0.05 * settings.seconds, 0.2 + 0.1 * seconds_since(began_));
    bool better = false;
    for (int j : targets) {
        for (double sign : {1.0, -1.0}) {
            if (late() || seconds_since(from) > allowed) break;
            const double width = b.ub[j] - b.lb[j];
            if (!(width > 1e-7)) continue;
            const double most = reach(w, b, j, sign, 3);
            const double edge = sign > 0 ? b.ub[j] : -b.lb[j];
            const double value = most + 1e-9 * (1 + std::fabs(most));
            if (!(value < edge - 0.02 * std::min(width, 1e9))) continue;
            if (sign > 0) b.ub[j] = std::max(value, b.lb[j]); else b.lb[j] = std::min(-value, b.ub[j]);
            if (land.base.integral[j]) b.ub[j] = std::floor(b.ub[j] + 1e-6), b.lb[j] = std::ceil(b.lb[j] - 1e-6);
            better = true;
        }
    }
    if (!better) return;
    // Points that are better than the best one lie in b. If there are none, the search ends itself.
    Bounds c = b;
    if (w.shrink(c, 20)) b = std::move(c);
    std::lock_guard<std::mutex> lock(news_mutex);
    known_ = std::make_shared<const Bounds>(std::move(b));
}

// Local searches from random points of the box.
inline void Spatial::starts(Worker& w, const Bounds& b, int from, int step, int count) {
    for (int k = from; k < count && !late(); k += step) {
        std::mt19937_64 random(settings.seed * 1000003 + k);
        std::vector<double> x(land.base.n, 0.0);
        for (int j : land.free) {
            const double l = std::isfinite(b.lb[j]) ? b.lb[j] : std::min(-10.0, b.ub[j] - 10);
            const double u = std::isfinite(b.ub[j]) ? b.ub[j] : std::max(10.0, b.lb[j] + 10);
            double t = std::uniform_real_distribution<double>(0, 1)(random);
            if (k == 0) t = 0.5;
            // Wide ranges: small numbers are more likely than large ones.
            x[j] = u - l > 1e3 && l <= 0 && u >= 0
                       ? (t < 0.5 ? -1 : 1) * std::pow(10, 4 * std::fabs(2 * t - 1) - 2)
                       : l + t * (u - l);
            x[j] = std::min(b.ub[j], std::max(b.lb[j], x[j]));
            if (land.base.integral[j]) x[j] = std::min(b.ub[j], std::max(b.lb[j], std::round(x[j])));
        }
        if (w.climber.run(x, b, 80, stop)) offer(x);
    }
}

// Limit variables that have no limits by what a solution at least as good as the best one can be.
inline void Spatial::roots(Worker& w, Bounds& b) {
    const Model& p = land.base;
    auto open = [&](const Bounds& q) {
        for (int j = 0; j < p.n; ++j)
            if (!std::isfinite(q.lb[j]) || !std::isfinite(q.ub[j])) return true;
        return false;
    };
    if (open(b)) {
        for (int j : land.free) endless = endless || !std::isfinite(b.lb[j]) || !std::isfinite(b.ub[j]);
        // With a solution in hand, "at least as good" may already bound every variable.
        starts(w, b, 0, 1, 30);
        Bounds q = b;
        if (!w.shrink(q, 60)) { bound = best.load(); b.lb.clear(); return; }
        for (int pass = 0; pass < 3 && open(q) && std::isfinite(best.load()); ++pass) {
            bool better = false;
            for (int j : land.free)
                for (double sign : {1.0, -1.0}) {
                    double& side = sign > 0 ? q.ub[j] : q.lb[j];
                    if (std::isfinite(side)) continue;
                    const double far = reach(w, q, j, sign);
                    if (std::isfinite(far)) side = sign * (far + 1e-6 * (1 + std::fabs(far))), better = true;
                }
            if (!better) break;
            if (!w.shrink(q, 60)) { bound = best.load(); b.lb.clear(); return; }
        }
        endless = false;
        for (int j : land.free) endless = endless || !std::isfinite(q.lb[j]) || !std::isfinite(q.ub[j]);
        b = q;
    }
}

// If only the full tolerance led to a solution, try to end with a cleaner one.
inline void Spatial::tidy(const Bounds& b) {
    if (*land.share == Landscape::clean) return;
    *land.share = Landscape::clean;
    Climber climber(land);
    std::vector<double> x = champion_;
    if (!climber.run(x, b, 60, stop)) return;
    const double v = land.cost(x);
    if (v > best.load() + room(best.load())) return;
    std::lock_guard<std::mutex> lock(news_mutex);
    found.push_back({x, v});
}

inline void Spatial::run() {
    began_ = Clock::now();
    settings.threads = std::max(1, settings.threads);
    land.base.finish();
    doing_.assign(settings.threads, inf);
    Worker first(*this, 0);
    Bounds b{land.base.lb, land.base.ub};
    const bool some = first.shrink(b, 60);
    if (some) roots(first, b);
    if (!some || b.lb.empty()) {
        exhausted = true;
        finished = true;
        return;
    }
    Box root;
    root.b = b;
    push(std::move(root));
    std::vector<std::thread> threads;
    const int count = 8 + 2 * static_cast<int>(std::min<std::size_t>(40, land.free.size()));
    for (int i = 0; i < settings.threads; ++i)
        threads.emplace_back([this, i, count, &b] {
            Worker w(*this, i);
            w.root = b;
            // One thread bounds the root at once, the others look for solutions first.
            if (i > 0 || settings.threads == 1) starts(w, b, i, settings.threads, count);
            Box n, next;
            long picked = 0;
            while (pop(i, n)) {
                // Without a solution every thread goes deep. Later one in sixteen does.
                const bool dive = !std::isfinite(best.load()) || ++picked % 16 == 0;
                while (w.handle(std::move(n), next, dive) && !late()) n = std::move(next);
                if (i == 0 && nodes > review_) {
                    tighten(w);
                    review_ = 4 * nodes;
                }
            }
        });
    for (auto& t : threads) t.join();
    if (!late() && !champion_.empty() && land.base.m > 0) tidy(b);
    {
        std::lock_guard<std::mutex> lock(mutex_);
        settle();
        if (exhausted && unproven == 0) bound = std::isfinite(best.load()) ? std::max(bound.load(), cutoff()) : inf;
    }
    finished = true;
}

}  // namespace eiya
