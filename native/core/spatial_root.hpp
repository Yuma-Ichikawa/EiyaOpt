// What concerns all boxes at once: starting points, limits for open ranges, shorter ranges.
#pragma once

#include "spatial_worker.hpp"

namespace eiya {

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
    if (w.shrinker.shrink(c, 20)) b = std::move(c);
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
        if (!w.shrinker.shrink(q, 60)) { bound = best.load(); b.lb.clear(); return; }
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
            if (!w.shrinker.shrink(q, 60)) { bound = best.load(); b.lb.clear(); return; }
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

}  // namespace eiya
