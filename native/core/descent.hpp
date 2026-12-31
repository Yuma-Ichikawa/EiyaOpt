// Local search with gradients only, for many variables and for the last digits.
//
// L-BFGS (Liu and Nocedal, 1989) on the variables that are free to move. Rows enter through an
// augmented Lagrangian: a multiplier per row learns the force that keeps the row satisfied, so
// the penalty itself can stay moderate.
#pragma once

#include <atomic>
#include <deque>

#include "landscape.hpp"

namespace eiya {

class Descent {
    const Landscape& land_;
    std::vector<int> move_;
    std::vector<double> force_;  // multiplier per row, then per variable with a function
    double penalty_ = 0;
    std::vector<double> weight_;

    struct Pair { std::vector<double> s, y; double rho; };

    // Force of one limit and its share of the objective.
    static double push(double v, double low, double high, double force, double penalty, double& sum) {
        const double t = v + force / penalty;
        const double over = t > high ? t - high : t < low ? t - low : 0;
        sum += 0.5 * penalty * over * over - 0.5 * force * force / penalty;
        return penalty * over;
    }

    // Value and, if asked for, gradient of the augmented Lagrangian. x is complete.
    double merit(const std::vector<double>& x, std::vector<double>* g) {
        const Model& p = land_.base;
        double v = land_.cost(x);
        if (g) weight_ = p.cost;
        if (penalty_ > 0) {
            for (int i = 0; i < p.m; ++i) {
                if (land_.defines[i]) continue;
                const double f = push(land_.activity(i, x), p.lo[i], p.hi[i], force_[i], penalty_, v);
                if (g && f != 0)
                    for (int e = p.rows.begin(i); e < p.rows.end(i); ++e)
                        weight_[p.rows.index[e]] += f * p.rows.value[e];
            }
            for (const Curve& c : land_.curves) {
                if (!std::isfinite(p.lb[c.out]) && !std::isfinite(p.ub[c.out])) continue;
                const double f = push(x[c.out], p.lb[c.out], p.ub[c.out], force_[p.m + c.out], penalty_, v);
                if (g) weight_[c.out] += f;
            }
        }
        if (g) {
            land_.pull(x, weight_);
            g->resize(move_.size());
            for (std::size_t i = 0; i < move_.size(); ++i) (*g)[i] = weight_[move_[i]];
        }
        return v;
    }

    // Minimize the merit function from x. With `inside`, only feasible points are accepted.
    void minimize(std::vector<double>& x, const Bounds& b, int steps, bool inside,
                  const std::atomic<bool>& stop) {
        const std::size_t k = move_.size();
        std::vector<double> g, d(k), next, h, z, alpha;
        std::deque<Pair> memory;
        double now = merit(x, &g);
        for (int step = 0; step < steps && !stop.load(std::memory_order_relaxed); ++step) {
            // Variables that press against a limit stay there.
            auto pressed = [&](std::size_t i) {
                const int j = move_[i];
                return (x[j] <= b.lb[j] && g[i] > 0) || (x[j] >= b.ub[j] && g[i] < 0);
            };
            for (std::size_t i = 0; i < k; ++i) d[i] = pressed(i) ? 0 : -g[i];
            alpha.assign(memory.size(), 0.0);
            for (std::size_t m = memory.size(); m-- > 0;) {
                double t = 0;
                for (std::size_t i = 0; i < k; ++i) t += memory[m].s[i] * d[i];
                alpha[m] = t * memory[m].rho;
                for (std::size_t i = 0; i < k; ++i) d[i] -= alpha[m] * memory[m].y[i];
            }
            if (!memory.empty()) {
                double yy = 0;
                for (double v : memory.back().y) yy += v * v;
                const double f = 1 / (memory.back().rho * yy);
                for (double& v : d) v *= f;
            }
            for (std::size_t m = 0; m < memory.size(); ++m) {
                double t = 0;
                for (std::size_t i = 0; i < k; ++i) t += memory[m].y[i] * d[i];
                const double beta = alpha[m] - t * memory[m].rho;
                for (std::size_t i = 0; i < k; ++i) d[i] += beta * memory[m].s[i];
            }
            double down = 0, size = 0;
            for (std::size_t i = 0; i < k; ++i) {
                if (pressed(i)) d[i] = 0;
                down += d[i] * g[i];
                size += std::fabs(g[i]) * (d[i] != 0);
            }
            if (!(down < 0) || !std::isfinite(down)) {
                if (memory.empty()) return;
                memory.clear();
                continue;
            }
            double t = memory.empty() ? std::min(1.0, 1 / size) : 1, then = inf;
            bool good = false;
            for (int tries = 0; tries < 40 && !good; ++tries, t *= good ? 1 : 0.5) {
                z = x;
                for (std::size_t i = 0; i < k; ++i) {
                    const int j = move_[i];
                    z[j] = std::min(b.ub[j], std::max(b.lb[j], x[j] + t * d[i]));
                }
                if (!land_.complete(z)) continue;
                bool fine = true;
                if (inside) land_.broken(z, fine);
                then = merit(z, nullptr);
                good = fine && then <= now + 1e-4 * t * down;
            }
            if (!good || now - then <= 1e-16 * std::fabs(now)) {
                if (good) x = z, now = then;
                if (memory.empty()) return;
                memory.clear();
                now = merit(x, &g);
                continue;
            }
            merit(z, &h);
            Pair pair{std::vector<double>(k), std::vector<double>(k), 0};
            double sy = 0, yy = 0;
            for (std::size_t i = 0; i < k; ++i) {
                pair.s[i] = z[move_[i]] - x[move_[i]];
                pair.y[i] = h[i] - g[i];
                sy += pair.s[i] * pair.y[i], yy += pair.y[i] * pair.y[i];
            }
            x.swap(z);
            g.swap(h);
            now = then;
            if (sy > 1e-14 * yy && std::isfinite(sy)) {
                pair.rho = 1 / sy;
                memory.push_back(std::move(pair));
                if (memory.size() > 20) memory.pop_front();
            }
        }
    }

public:
    explicit Descent(const Landscape& land) : land_(land) {}

    // Improve a feasible point without leaving the feasible set.
    void polish(std::vector<double>& x, const std::vector<int>& move, const Bounds& b,
                const std::atomic<bool>& stop) {
        move_ = move;
        penalty_ = 0;
        minimize(x, b, 300, true, stop);
    }

    // Look for a good feasible point near x. False if there is none.
    bool run(std::vector<double>& x, const std::vector<int>& move, const Bounds& b,
             const std::atomic<bool>& stop) {
        const Model& p = land_.base;
        move_ = move;
        force_.assign(p.m + p.n, 0.0);
        std::vector<double> best;
        double best_cost = inf, last = inf;
        penalty_ = 10;
        for (double c : p.cost) penalty_ = std::max(penalty_, 10 * std::fabs(c));
        for (int round = 0; round < 30 && !stop.load(std::memory_order_relaxed); ++round) {
            minimize(x, b, 500, false, stop);
            bool fine = false;
            const double wrong = land_.broken(x, fine), cost = land_.cost(x);
            if (fine && cost < best_cost) best = x, best_cost = cost;
            if (wrong <= 1e-9 && fine) break;
            double none = 0;
            for (int i = 0; i < p.m; ++i)
                if (!land_.defines[i])
                    force_[i] = push(land_.activity(i, x), p.lo[i], p.hi[i], force_[i], penalty_, none);
            for (const Curve& c : land_.curves)
                force_[p.m + c.out] = push(x[c.out], p.lb[c.out], p.ub[c.out], force_[p.m + c.out], penalty_, none);
            if (wrong > 0.25 * last) penalty_ = std::min(1e10, 4 * penalty_);
            last = wrong;
        }
        if (best.empty()) return false;
        x = best;
        polish(x, move, b, stop);
        return true;
    }
};

}  // namespace eiya
