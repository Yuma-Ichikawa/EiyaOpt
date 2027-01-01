// The best amounts once all on/off decisions are made, and the multipliers that prove it.
#pragma once

#include "quadratic.hpp"
#include "selection.hpp"

namespace eiya {

class Leaf {
    const Pairs& p_;
    Quadratic method_;
    std::vector<int> on_;
    std::vector<double> q_, c_, g_, a_, b_, x_, last_, u_;
    std::vector<int> origin_;  // row of each limit: i + 1 for its upper side, -i - 1 for the others

public:
    std::vector<double> mu;  // multipliers of the rows, in the convention of Relaxation
    bool certain = false;    // mu belongs to the last answer: amounts, or limits that contradict
    bool obvious = false;    // a limit without amounts is broken

    explicit Leaf(const Pairs& p) : p_(p) {}

    // The cost of a selection, with its amounts in out (one per pair). Infinity if it is impossible.
    double solve(const std::vector<signed char>& state, std::vector<double>& out) {
        certain = obvious = false;
        on_.clear();
        for (int i = 0; i < p_.n; ++i)
            if (state[i] > 0 && p_.high[i] > p_.low[i]) on_.push_back(i);
        const int n = static_cast<int>(on_.size()), m = p_.m;
        out.assign(p_.n, 0.0);
        double fixed = 0;
        for (int i = 0; i < p_.n; ++i)
            if (state[i] > 0) {
                fixed += p_.cz[i];
                if (p_.high[i] <= p_.low[i]) out[i] = p_.low[i];
            }
        // Amounts without a range act like constants.
        std::vector<double> push(p_.n, 0.0);
        for (int i = 0; i < p_.n; ++i) {
            if (out[i] == 0) continue;
            fixed += p_.cx[i] * out[i] + p_.alone[i] * out[i] * out[i];
            for (int j = 0; j < p_.n; ++j) {
                const double r = p_.rest[static_cast<std::size_t>(i) * p_.n + j];
                push[j] += r * out[i];
                if (out[j] != 0) fixed += r * out[i] * out[j];
            }
        }
        a_.clear(), b_.clear(), origin_.clear();
        int equal = 0;
        for (int kind : {0, 1})  // equations first
            for (int i = 0; i < m; ++i) {
                if ((p_.lo[i] == p_.hi[i]) != (kind == 0)) continue;
                double shift = 0;
                bool any = false;
                for (int j = 0; j < p_.n; ++j)
                    if (state[j] > 0) shift += p_.row(i, p_.n + j) + p_.row(i, j) * out[j];
                for (int j : on_) any = any || p_.row(i, j) != 0;
                for (int side : {-1, 1}) {
                    const double limit = (side > 0 ? p_.hi[i] : p_.lo[i]) - shift;
                    if (!std::isfinite(limit) || (kind == 0 && side > 0)) continue;
                    if (!any) {
                        if (side > 0 ? limit < -1e-9 : limit > 1e-9 || (kind == 0 && limit < -1e-9)) { certain = obvious = true; return Pairs::inf; }
                        continue;
                    }
                    for (int j : on_) a_.push_back(side > 0 ? -p_.row(i, j) : p_.row(i, j));
                    b_.push_back(side > 0 ? -limit : limit);
                    origin_.push_back(side * (i + 1));
                    equal += kind == 0;
                }
            }
        for (int j = 0; j < n; ++j)
            for (int side : {-1, 1}) {
                for (int k = 0; k < n; ++k) a_.push_back(k == j ? -side : 0.0);
                b_.push_back(side > 0 ? -p_.high[on_[j]] : p_.low[on_[j]]);
                origin_.push_back(0);
            }
        mu.assign(m, 0.0);
        if (n == 0) { certain = true; return fixed; }
        q_.resize(static_cast<std::size_t>(n) * n);
        c_.resize(n), g_.resize(n);
        double largest = 0;
        for (int i = 0; i < n; ++i) {
            for (int j = 0; j < n; ++j) q_[i * n + j] = 2 * p_.rest[static_cast<std::size_t>(on_[i]) * p_.n + on_[j]];
            q_[i * n + i] += 2 * p_.alone[on_[i]];
            c_[i] = p_.cx[on_[i]] + 2 * push[on_[i]];
            largest = std::max({largest, q_[i * n + i], std::fabs(c_[i])});
        }
        // A form without full rank gets a little curvature around the last point, which vanishes.
        for (double share : {1e-7, 1e-5, 1e-3}) {
            const double near = share * (largest > 0 ? largest : 1);
            for (int i = 0; i < n; ++i) q_[i * n + i] += near;
            last_.assign(n, 0.0);
            auto status = Quadratic::Status::trouble;
            for (int turn = 0; turn < 60; ++turn) {
                for (int i = 0; i < n; ++i) g_[i] = c_[i] - near * last_[i];
                status = method_.solve(q_, g_, a_, b_, equal, x_, u_);
                if (status != Quadratic::Status::optimal) break;
                double moved = 0;
                for (int i = 0; i < n; ++i) moved = std::max(moved, std::fabs(x_[i] - last_[i]));
                last_ = x_;
                if (moved < 1e-10) break;
            }
            for (int i = 0; i < n; ++i) q_[i * n + i] -= near;
            if (status == Quadratic::Status::trouble) continue;
            mu.assign(m, 0.0);
            for (std::size_t k = 0; k < origin_.size(); ++k)
                if (origin_[k]) mu[std::abs(origin_[k]) - 1] += origin_[k] > 0 ? u_[k] : -u_[k];
            certain = true;  // the caller checks what the multipliers prove
            if (status == Quadratic::Status::infeasible) return Pairs::inf;
            break;
        }
        if (!certain) return Pairs::inf;
        double value = fixed;
        for (int i = 0; i < n; ++i) {
            double s = 0;
            for (int j = 0; j < n; ++j) s += q_[i * n + j] * x_[j];
            value += x_[i] * (0.5 * s + c_[i]);
            out[on_[i]] = std::min(p_.high[on_[i]], std::max(p_.low[on_[i]], x_[i]));
        }
        return value;
    }
};

}  // namespace eiya
