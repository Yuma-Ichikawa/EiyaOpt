// Shorter ranges from rows, functions and the best known value, by interval arithmetic.
#pragma once

#include <atomic>

#include "landscape.hpp"

namespace eiya {

class Shrinker {
    const Landscape& land_;
    const std::atomic<double>& best_;

public:
    Shrinker(const Landscape& land, const std::atomic<double>& best) : land_(land), best_(best) {}

    // Shrink the box with rows, functions and the best known value. False if nothing is left.
    bool shrink(Bounds& b, int rounds = 12) {
        const Model& p = land_.base;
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
            for (const Curve& c : land_.curves) {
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
                if (!land_.defines[i] && !row(b, i, cut)) return false;
            for (auto c = land_.curves.rbegin(); c != land_.curves.rend(); ++c)
                if (c->op == Op::affine && !row(b, c->a, cut)) return false;
            if (!below_best(b, cut)) return false;
            if (moved < 0.02) break;
        }
        return true;
    }

    // Limits that one row implies for its variables.
    template <class Cut>
    bool row(const Bounds& b, int i, Cut cut) {
        const Model& p = land_.base;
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
        const double limit = best_.load(std::memory_order_relaxed);
        if (!std::isfinite(limit)) return true;
        const Model& p = land_.base;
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
        const Model& p = land_.base;
        double low = 0, size = 0;
        for (int j = 0; j < p.n; ++j) {
            if (p.cost[j] == 0) continue;
            const double v = p.cost[j] * (p.cost[j] > 0 ? b.lb[j] : b.ub[j]);
            low += v, size += std::fabs(v);
        }
        return std::isfinite(size) ? low - 1e-14 * p.n * size : -inf;
    }
};

}  // namespace eiya
