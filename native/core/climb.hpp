// Local search for problems with nonlinear functions: sequential linear programming.
//
// At a point, every row is replaced
// by its linearization, and a linear program with a trust region gives the next point. A point
// that breaks rows pays for it, so the search also finds its way back into the feasible set.
#pragma once

#include "descent.hpp"
#include "landscape.hpp"
#include "lp.hpp"

namespace eiya {

class Climber {
    const Landscape& land_;
    std::vector<double> jacobian_;  // n x k by rows
    std::vector<int> move_;         // the variables that may move
    DualSimplex lp_;
    Descent descent_;

    void differentiate(const std::vector<double>& x) {
        const int k = static_cast<int>(move_.size());
        jacobian_.assign(static_cast<std::size_t>(land_.base.n) * k, 0.0);
        auto row = [&](int j) { return jacobian_.data() + static_cast<std::size_t>(j) * k; };
        for (int i = 0; i < k; ++i) row(move_[i])[i] = 1;
        auto add = [&](int to, int from, double f) {
            if (f == 0 || !std::isfinite(f)) return;
            double* t = row(to);
            const double* s = row(from);
            for (int i = 0; i < k; ++i) t[i] += f * s[i];
        };
        const Sparse& rows = land_.base.rows;
        for (const Curve& c : land_.curves) {
            if (c.op == Op::affine) {
                for (int e = rows.begin(c.a); e < rows.end(c.a); ++e)
                    if (rows.index[e] != c.out) add(c.out, rows.index[e], rows.value[e]);
            } else if (c.op == Op::product) {
                add(c.out, c.a, x[c.b]);
                add(c.out, c.b, x[c.a]);
            } else {
                add(c.out, c.a, std::max(-1e8, std::min(1e8, slope(c, x[c.a]))));
            }
        }
    }

public:
    explicit Climber(const Landscape& land) : land_(land), descent_(land) {}

    // Value and gradient of the objective with respect to all free variables.
    bool tangent(std::vector<double>& x, std::vector<double>& g) {
        if (!land_.complete(x)) return false;
        std::vector<double> weight = land_.base.cost;
        land_.pull(x, weight);
        g.clear();
        for (int j : land_.free) g.push_back(weight[j]);
        return std::all_of(g.begin(), g.end(), [](double v) { return std::isfinite(v); });
    }

    // Improve x within the box b. Integer variables keep their values.
    bool run(std::vector<double>& x, const Bounds& b, int steps, const std::atomic<bool>& stop) {
        const Model& p = land_.base;
        move_.clear();
        for (int j : land_.free)
            if (!p.integral[j] && b.ub[j] > b.lb[j]) move_.push_back(j);
        bool fine = false;
        if (!land_.complete(x)) return false;
        double broken = land_.broken(x, fine), cost = land_.cost(x);
        const int k = static_cast<int>(move_.size());
        if (k == 0) return fine;
        if (k > 150 || k * static_cast<long>(p.n) > 200'000) return descent_.run(x, move_, b, stop);
        std::vector<double> reach(k), y, best;
        double best_cost = inf;
        for (int i = 0; i < k; ++i) {
            const int j = move_[i];
            const double width = b.ub[j] - b.lb[j];
            reach[i] = std::isfinite(width) ? 0.25 * width : 1 + 0.5 * std::fabs(x[j]);
        }
        double price = 10;
        for (double c : p.cost) price = std::max(price, 10 * std::fabs(c));
        double scale = 1;
        // Where breaking a row still pays, its price has to rise.
        auto settled = [&] {
            if (fine || price > 1e10) return true;
            price *= 30;
            scale = std::max(scale, 1e-2);
            return false;
        };
        for (int step = 0; step < steps && (scale > 1e-13 || !settled()) && !stop.load(std::memory_order_relaxed); ++step) {
            if (fine && cost < best_cost) best_cost = cost, best = x;
            differentiate(x);
            // Variables: the moves, and one amount per row by which it may stay broken.
            Model q;
            std::vector<int> at;
            std::vector<double> what;
            q.n = k;
            q.cost.assign(k, 0.0);
            for (int j = 0; j < p.n; ++j)
                if (p.cost[j] != 0)
                    for (int i = 0; i < k; ++i) q.cost[i] += p.cost[j] * jacobian_[static_cast<std::size_t>(j) * k + i];
            if (step == 0)
                for (int i = 0; i < k; ++i) price = std::max(price, std::min(1e8, 10 * std::fabs(q.cost[i])));
            for (int i = 0; i < k; ++i) {
                const int j = move_[i];
                q.lb.push_back(std::max(b.lb[j] - x[j], -scale * reach[i]));
                q.ub.push_back(std::min(b.ub[j] - x[j], scale * reach[i]));
                if (q.lb[i] > q.ub[i]) q.lb[i] = q.ub[i] = 0;
            }
            auto limit = [&](const double* gradient, double low, double high) {
                at.clear();
                what.clear();
                double most = 0;
                for (int i = 0; i < k; ++i)
                    if (std::fabs(gradient[i]) > 1e-12)
                        at.push_back(i), what.push_back(gradient[i]),
                            most += std::fabs(gradient[i]) * scale * reach[i];
                if (low < -most && high > most) return;  // out of reach for this step
                for (double sign : {1.0, -1.0}) {
                    if (!std::isfinite(sign > 0 ? low : high)) continue;
                    at.push_back(q.n++);
                    what.push_back(sign);
                    q.cost.push_back(price);
                    q.lb.push_back(0);
                    q.ub.push_back(1e9);
                }
                q.add_row(at, what, low, high);
            };
            std::vector<double> gradient(k);
            for (int r = 0; r < p.m; ++r) {
                if (land_.defines[r]) continue;
                std::fill(gradient.begin(), gradient.end(), 0.0);
                for (int e = p.rows.begin(r); e < p.rows.end(r); ++e) {
                    const double* g = jacobian_.data() + static_cast<std::size_t>(p.rows.index[e]) * k;
                    for (int i = 0; i < k; ++i) gradient[i] += p.rows.value[e] * g[i];
                }
                const double a = land_.activity(r, x);
                limit(gradient.data(), p.lo[r] - a, p.hi[r] - a);
            }
            for (const Curve& c : land_.curves)
                if (std::isfinite(p.lb[c.out]) || std::isfinite(p.ub[c.out]))
                    limit(jacobian_.data() + static_cast<std::size_t>(c.out) * k,
                          p.lb[c.out] - x[c.out], p.ub[c.out] - x[c.out]);
            if (q.m > 400) return descent_.run(best.empty() ? x : x = best, move_, b, stop);
            q.integral.assign(q.n, 0);
            q.finish();
            lp_.load(q);
            if (lp_.solve(inf, 2000, stop) != LpStatus::optimal) {
                scale *= 0.25;
                continue;
            }
            const double hoped = -lp_.objective() + price * broken;
            y = x;
            for (int i = 0; i < k; ++i)
                y[move_[i]] = std::min(b.ub[move_[i]], std::max(b.lb[move_[i]], x[move_[i]] + lp_.value(i)));
            bool good = false;
            const bool inside = land_.complete(y);
            const double wrong = inside ? land_.broken(y, good) : inf, now = inside ? land_.cost(y) : inf;
            const double gain = cost + price * broken - now - price * wrong;
            if (inside && gain > 0) {
                x = y, cost = now, broken = wrong, fine = good;
                if (gain > 0.7 * hoped) scale = std::min(4.0, 2.5 * scale);
                else if (gain < 0.2 * hoped) scale *= 0.4;
                if (gain <= 1e-15 * (1 + std::fabs(cost)) && settled()) break;
            } else {
                scale *= 0.25;
                if (hoped <= 1e-14 * (1 + std::fabs(cost)) && settled()) break;
            }
        }
        if (fine && cost < best_cost) best_cost = cost, best = x;
        if (best.empty()) return false;
        x = best;
        descent_.polish(x, move_, b, stop);
        return true;
    }
};

}  // namespace eiya
