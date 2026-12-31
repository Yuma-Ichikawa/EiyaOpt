// Is a weighted sum of the variables convex on a box, as a function of the free ones? Second
// derivatives are bounded with interval arithmetic.
//
// Close to a minimum, boxes multiply because lines cannot follow a curved valley. Once the
// objective is known to be convex on the box, one tangent plane bounds all of it exactly.
#pragma once

#include "climb.hpp"

namespace eiya {

class Curvature {
    const Landscape& land_;
    int k_ = 0;
    std::vector<int> place_;                    // position of a variable among the free ones
    std::vector<std::vector<Range>> first_, second_;  // per variable, empty if it is constant
    std::vector<char> needed_;

    static Range plus(Range a, Range b) { return {a.lo + b.lo, a.hi + b.hi}; }
    static Range scaled(double c, Range a) { return c >= 0 ? Range{c * a.lo, c * a.hi} : Range{c * a.hi, c * a.lo}; }
    std::size_t at(int i, int j) const { return static_cast<std::size_t>(i) * k_ + j; }

    // Ranges of the first and second derivative of one function.
    static bool derivatives(const Curve& c, double l, double u, Range& d, Range& dd) {
        switch (c.op) {
            case Op::exp: d = dd = image(c, l, u); return true;
            case Op::log: {
                if (l <= 0) return false;
                d = widened(1 / u, 1 / l);
                dd = widened(-1 / (l * l), -1 / (u * u));
                return true;
            }
            case Op::entropy: {
                if (l <= 0) return false;
                d = widened(std::log(l) + 1, std::log(u) + 1);
                dd = widened(1 / u, 1 / l);
                return true;
            }
            case Op::sin: {
                const Curve sine{Op::sin, 0, 0, 0, 0};
                d = image(sine, l + pi / 2, u + pi / 2);
                const Range s = image(sine, l, u);
                d = {d.lo - 1e-14, d.hi + 1e-14};
                dd = {-s.hi, -s.lo};
                return true;
            }
            case Op::tanh: {
                const Range t = widened(std::tanh(l), std::tanh(u));
                const Range sq = l <= 0 && u >= 0 ? Range{0, std::max(t.lo * t.lo, t.hi * t.hi)}
                                                  : Range{std::min(t.lo * t.lo, t.hi * t.hi), std::max(t.lo * t.lo, t.hi * t.hi)};
                d = widened(1 - sq.hi, 1 - sq.lo);
                dd = scaled(-2, times(t, d));
                return true;
            }
            case Op::abs:
                if (l < 0 && u > 0) return false;
                d = l >= 0 ? Range{1, 1} : Range{-1, -1};
                dd = {0, 0};
                return true;
            case Op::power: {
                auto part = [&](double factor, double p) {
                    if (factor == 0) return Range{0, 0};
                    if (p == 0) return Range{factor, factor};
                    if (p == 1) return scaled(factor, {l, u});
                    return scaled(factor, image(Curve{Op::power, 0, 0, 0, p}, l, u));
                };
                d = part(c.p, c.p - 1);
                dd = part(c.p * (c.p - 1), c.p - 2);
                return std::isfinite(d.lo) && std::isfinite(d.hi) && std::isfinite(dd.lo) && std::isfinite(dd.hi);
            }
            default: return false;
        }
    }

public:
    explicit Curvature(const Landscape& land) : land_(land), place_(land.base.n, -1) {
        for (int j : land.free) place_[j] = k_++;
    }
    bool useful() const { return k_ > 0 && k_ <= 40; }
    // Large forms are looked at less often.
    int pace() const { return k_ <= 12 ? 2 : 4; }

private:
    // Only what the sum depends on matters.
    void trace(const std::vector<double>& weight) {
        const Landscape& land = land_;
        needed_.assign(land.base.n, 0);
        for (int j = 0; j < land.base.n; ++j) needed_[j] = weight[j] != 0;
        for (auto c = land.curves.rbegin(); c != land.curves.rend(); ++c) {
            if (!needed_[c->out]) continue;
            if (c->op == Op::affine) {
                const Sparse& rows = land.base.rows;
                for (int e = rows.begin(c->a); e < rows.end(c->a); ++e) needed_[rows.index[e]] = 1;
            } else {
                needed_[c->a] = 1;
                if (c->op == Op::product) needed_[c->b] = 1;
            }
        }
    }

public:
    // Whether weight x is convex on the box. Integer variables count as continuous.
    bool convex(const Bounds& b, const std::vector<double>& weight) {
        const int n = land_.base.n;
        trace(weight);
        first_.assign(n, {});
        second_.assign(n, {});
        for (int j = 0; j < n; ++j)
            if (place_[j] >= 0) first_[j].assign(k_, Range{0, 0}), first_[j][place_[j]] = {1, 1};
        const std::size_t size = static_cast<std::size_t>(k_) * k_;
        const Range zero{0, 0};
        auto combine = [&](int out, int in, Range f) {  // out += f in, up to second order
            if (first_[in].empty()) return;
            if (first_[out].empty()) first_[out].assign(k_, zero);
            for (int i = 0; i < k_; ++i) first_[out][i] = plus(first_[out][i], times(f, first_[in][i]));
            if (second_[in].empty()) return;
            if (second_[out].empty()) second_[out].assign(size, zero);
            for (std::size_t e = 0; e < size; ++e)
                second_[out][e] = plus(second_[out][e], times(f, second_[in][e]));
        };
        auto outer = [&](int out, Range f, const std::vector<Range>& g, const std::vector<Range>& h) {
            if (g.empty() || h.empty() || (f.lo == 0 && f.hi == 0)) return;
            if (second_[out].empty()) second_[out].assign(size, zero);
            for (int i = 0; i < k_; ++i) {
                if (g[i].lo == 0 && g[i].hi == 0) continue;
                for (int j = 0; j < k_; ++j) {
                    Range q = times(g[i], h[j]);
                    if (&g == &h && i == j) q.lo = std::max(0.0, q.lo);  // a square
                    second_[out][at(i, j)] = plus(second_[out][at(i, j)], times(f, q));
                }
            }
        };
        for (const Curve& c : land_.curves) {
            if (!needed_[c.out]) continue;
            if (c.op == Op::affine) {
                const Sparse& rows = land_.base.rows;
                for (int e = rows.begin(c.a); e < rows.end(c.a); ++e)
                    if (rows.index[e] != c.out) combine(c.out, rows.index[e], {rows.value[e], rows.value[e]});
            } else if (c.op == Op::product) {
                combine(c.out, c.a, {b.lb[c.b], b.ub[c.b]});
                combine(c.out, c.b, {b.lb[c.a], b.ub[c.a]});
                outer(c.out, {1, 1}, first_[c.a], first_[c.b]);
                outer(c.out, {1, 1}, first_[c.b], first_[c.a]);
            } else {
                Range d, dd;
                if (!derivatives(c, b.lb[c.a], b.ub[c.a], d, dd)) return false;
                combine(c.out, c.a, d);
                outer(c.out, dd, first_[c.a], first_[c.a]);
            }
        }
        std::vector<Range> total(size, zero);
        for (int j = 0; j < n; ++j)
            if (weight[j] != 0 && !second_[j].empty())
                for (std::size_t e = 0; e < size; ++e)
                    total[e] = plus(total[e], scaled(weight[j], second_[j][e]));
        return semidefinite(total);
    }

private:
    // Center minus the largest possible deviation, checked with a Cholesky factorization.
    bool semidefinite(const std::vector<Range>& h) const {
        std::vector<double> scale(k_), a(h.size());
        double rough = 0;
        for (int i = 0; i < k_; ++i) {
            const Range d = h[at(i, i)];
            if (!(d.lo > -1e-14) || !std::isfinite(d.hi)) return false;
            scale[i] = d.hi > 0 ? 1 / std::sqrt(0.5 * (d.lo + d.hi) + 1e-300) : 0;
            if (d.hi == 0)  // the objective does not depend on it: the row has to vanish
                for (int j = 0; j < k_; ++j)
                    if (h[at(i, j)].lo != 0 || h[at(i, j)].hi != 0) return false;
        }
        for (int i = 0; i < k_; ++i) {
            double row = 0;
            for (int j = 0; j < k_; ++j) {
                const Range q = h[at(i, j)];
                const double f = scale[i] * scale[j];
                a[at(i, j)] = 0.5 * (q.lo + q.hi) * f;
                row += 0.5 * (q.hi - q.lo) * f + 1e-13 * std::max(std::fabs(q.lo), std::fabs(q.hi)) * f;
            }
            rough = std::max(rough, row);
        }
        if (!(rough < 1)) return false;
        for (int i = 0; i < k_; ++i) {
            if (scale[i] == 0) continue;
            for (int j = 0; j <= i; ++j) {
                if (scale[j] == 0) continue;
                double v = 0.5 * (a[at(i, j)] + a[at(j, i)]) - (i == j ? rough + 1e-12 : 0);
                for (int e = 0; e < j; ++e) v -= a[at(i, e)] * a[at(j, e)] * (scale[e] != 0);
                if (i == j) {
                    if (!(v > 0)) return false;
                    a[at(i, i)] = std::sqrt(v);
                } else {
                    a[at(i, j)] = v / a[at(j, j)];
                }
            }
        }
        return true;
    }
};

}  // namespace eiya
