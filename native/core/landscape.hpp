// A problem with nonlinear functions: linear rows over all variables, and the functions that
// define some of the variables. Everything follows from the free ones, step by step.
#pragma once

#include <atomic>
#include <memory>

#include "curves.hpp"
#include "model.hpp"

namespace eiya {

struct Landscape {
    Model base;                 // linear rows over all variables, minimize cost x
    std::vector<Curve> curves;  // in the order in which they can be evaluated
    std::vector<int> free;      // variables that are not defined by a curve
    std::vector<char> defines;  // rows that only define an affine argument
    // Share of the tolerance that a solution may use. With badly scaled rows even a small error
    // can buy a lot, so the search asks for clean solutions as long as it can find any.
    static constexpr double clean = 1e-2;
    std::shared_ptr<std::atomic<double>> share = std::make_shared<std::atomic<double>>(clean);

    // Compute every defined variable. False outside of a domain.
    bool complete(std::vector<double>& x) const {
        for (const Curve& c : curves) {
            double v;
            if (c.op == Op::affine) {  // sum - out = -constant
                v = -base.lo[c.a];
                for (int k = base.rows.begin(c.a); k < base.rows.end(c.a); ++k)
                    if (base.rows.index[k] != c.out) v += base.rows.value[k] * x[base.rows.index[k]];
            } else if (c.op == Op::product) {
                v = x[c.a] * x[c.b];
            } else {
                const Range d = domain(c);
                // Rounding must not throw a point out of the domain it lies on the edge of.
                if (x[c.a] < d.lo && x[c.a] > d.lo - 1e-12) x[c.a] = d.lo;
                v = value(c, x[c.a]);
            }
            if (!std::isfinite(v)) return false;
            x[c.out] = v;
        }
        return true;
    }
    double activity(int i, const std::vector<double>& x) const {
        double a = 0;
        for (int k = base.rows.begin(i); k < base.rows.end(i); ++k)
            a += base.rows.value[k] * x[base.rows.index[k]];
        return a;
    }
    double cost(const std::vector<double>& x) const {
        double v = 0;
        for (int j = 0; j < base.n; ++j) v += base.cost[j] * x[j];
        return v;
    }
    // Derivative of weight x with respect to every variable, backwards through the functions.
    void pull(const std::vector<double>& x, std::vector<double>& weight) const {
        for (auto c = curves.rbegin(); c != curves.rend(); ++c) {
            const double w = weight[c->out];
            if (w == 0) continue;
            if (c->op == Op::affine) {
                for (int e = base.rows.begin(c->a); e < base.rows.end(c->a); ++e)
                    if (base.rows.index[e] != c->out) weight[base.rows.index[e]] += w * base.rows.value[e];
            } else if (c->op == Op::product) {
                weight[c->a] += w * x[c->b];
                weight[c->b] += w * x[c->a];
            } else {
                const double d = w * std::max(-1e8, std::min(1e8, slope(*c, x[c->a])));
                if (std::isfinite(d)) weight[c->a] += d;
            }
        }
    }
    // Sum of what is broken, and whether every limit holds within its tolerance.
    double broken(const std::vector<double>& x, bool& fine) const {
        return broken(x, fine, share->load(std::memory_order_relaxed));
    }
    double broken(const std::vector<double>& x, bool& fine, double allowed) const {
        double sum = 0;
        fine = true;
        for (int i = 0; i < base.m; ++i) {
            if (defines[i]) continue;
            const double a = activity(i, x), over = std::max(base.lo[i] - a, a - base.hi[i]);
            if (over > 0) sum += over;
            if (over > allowed * base.allowed[i]) fine = false;
        }
        for (int j = 0; j < base.n; ++j) {
            const double over = std::max(base.lb[j] - x[j], x[j] - base.ub[j]);
            if (over > 0) sum += over;
            if (over > 1e-9 * (1 + std::fabs(x[j]))) fine = false;
        }
        return sum;
    }
};

}  // namespace eiya
