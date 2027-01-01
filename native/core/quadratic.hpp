// Small convex quadratic programs: the dual active set method of Goldfarb and Idnani (1983).
//
//     minimize  x'Gx / 2 + g'x   subject to   a_k'x >= b_k, and a_k'x = b_k for the first ones
//
// It starts at the minimum without limits and adds violated ones, one at a time. Every step is
// dual feasible, so it ends after finitely many steps with multipliers, or with the proof that
// no point exists. G has to be positive definite.
#pragma once

#include <algorithm>
#include <cmath>
#include <limits>
#include <vector>

namespace eiya {

class Quadratic {
    int n_ = 0, active_ = 0;
    std::vector<double> j_, r_, d_, z_, w_;  // J = L^-T Q and R, both n x n by rows
    std::vector<int> which_;
    std::vector<double> u_;

    double& J(int i, int k) { return j_[static_cast<std::size_t>(i) * n_ + k]; }
    double& R(int i, int k) { return r_[static_cast<std::size_t>(i) * n_ + k]; }

    bool add() {
        for (int k = n_ - 1; k > active_; --k) {
            double c = d_[k - 1], s = d_[k];
            const double h = std::hypot(c, s);
            if (h == 0) continue;
            d_[k] = 0;
            s /= h, c /= h;
            if (c < 0) c = -c, s = -s, d_[k - 1] = -h; else d_[k - 1] = h;
            const double x = s / (1 + c);
            for (int i = 0; i < n_; ++i) {
                const double a = J(i, k - 1), b = J(i, k);
                J(i, k - 1) = a * c + b * s;
                J(i, k) = x * (a + J(i, k - 1)) - b;
            }
        }
        ++active_;
        for (int i = 0; i < active_; ++i) R(i, active_ - 1) = d_[i];
        return d_[active_ - 1] != 0;
    }
    void drop(int at) {
        for (int k = at; k < active_ - 1; ++k) {
            which_[k] = which_[k + 1];
            u_[k] = u_[k + 1];
            for (int i = 0; i < n_; ++i) R(i, k) = R(i, k + 1);
        }
        which_[active_ - 1] = which_[active_], u_[active_ - 1] = u_[active_];
        u_[active_] = 0;
        for (int i = 0; i < active_; ++i) R(i, active_ - 1) = 0;
        --active_;
        for (int k = at; k < active_; ++k) {
            double c = R(k, k), s = R(k + 1, k);
            const double h = std::hypot(c, s);
            if (h == 0) continue;
            c /= h, s /= h;
            R(k + 1, k) = 0;
            if (c < 0) R(k, k) = -h, c = -c, s = -s; else R(k, k) = h;
            const double x = s / (1 + c);
            for (int i = k + 1; i < active_; ++i) {
                const double a = R(k, i), b = R(k + 1, i);
                R(k, i) = a * c + b * s;
                R(k + 1, i) = x * (a + R(k, i)) - b;
            }
            for (int i = 0; i < n_; ++i) {
                const double a = J(i, k), b = J(i, k + 1);
                J(i, k) = a * c + b * s;
                J(i, k + 1) = x * (J(i, k) + a) - b;
            }
        }
    }
public:
    enum class Status { optimal, infeasible, trouble };

    // a holds the limits by rows. u gets one multiplier per limit, or the weights with which the
    // limits contradict each other.
    Status solve(const std::vector<double>& G, const std::vector<double>& g, const std::vector<double>& a,
                 const std::vector<double>& b, int equal, std::vector<double>& x, std::vector<double>& u) {
        constexpr double inf = std::numeric_limits<double>::infinity();
        n_ = static_cast<int>(g.size());
        const int m = static_cast<int>(b.size()), n = n_;
        std::vector<double> l(G);
        for (int i = 0; i < n; ++i) {  // Cholesky, lower triangle
            for (int k = 0; k <= i; ++k) {
                double s = l[i * n + k];
                for (int t = 0; t < k; ++t) s -= l[i * n + t] * l[k * n + t];
                if (i == k) {
                    if (!(s > 0)) return Status::trouble;
                    l[i * n + i] = std::sqrt(s);
                } else {
                    l[i * n + k] = s / l[k * n + k];
                }
            }
        }
        j_.assign(static_cast<std::size_t>(n) * n, 0.0);
        r_.assign(static_cast<std::size_t>(n) * (n + 1), 0.0);
        for (int c = 0; c < n; ++c) {  // J = L^-T, column by column
            for (int i = c; i >= 0; --i) {
                double s = i == c ? 1.0 : 0.0;
                for (int t = i + 1; t <= c; ++t) s -= l[t * n + i] * J(t, c);
                J(i, c) = s / l[i * n + i];
            }
        }
        d_.assign(n, 0.0), z_.assign(n, 0.0), w_.assign(n + 1, 0.0);
        which_.assign(n + 2, -1), u_.assign(n + 2, 0.0);
        active_ = 0;
        x.assign(n, 0.0);
        for (int k = 0; k < n; ++k) {  // x = -J J' g
            double s = 0;
            for (int i = 0; i < n; ++i) s += J(i, k) * g[i];
            for (int i = 0; i < n; ++i) x[i] -= J(i, k) * s;
        }
        // Below this a direction is rounding: the limit depends on the active ones.
        double widest = 0;
        for (double v : j_) widest = std::max(widest, v * v);
        const double noise = 1e-22 * n * widest;
        auto direction = [&](const double* np) {
            for (int k = 0; k < n; ++k) {
                d_[k] = 0;
                for (int i = 0; i < n; ++i) d_[k] += J(i, k) * np[i];
            }
            for (int i = 0; i < n; ++i) {
                z_[i] = 0;
                for (int k = active_; k < n; ++k) z_[i] += J(i, k) * d_[k];
            }
            for (int i = active_ - 1; i >= 0; --i) {
                double s = d_[i];
                for (int k = i + 1; k < active_; ++k) s -= R(i, k) * w_[k];
                w_[i] = s / R(i, i);
            }
        };
        auto slack = [&](int k) {
            double s = -b[k];
            for (int i = 0; i < n; ++i) s += a[static_cast<std::size_t>(k) * n + i] * x[i];
            return s;
        };
        auto curve = [&](const double* np) {
            double s = 0;
            for (int i = 0; i < n; ++i) s += z_[i] * np[i];
            return s;
        };
        std::vector<char> in(m, 0);
        auto contradiction = [&](int k) {  // an equation that the earlier ones exclude
            const double sign = slack(k) < 0 ? 1 : -1;
            u.assign(m, 0.0);
            u[k] = sign;
            for (int i = 0; i < active_; ++i) u[which_[i]] = -sign * w_[i];
            return Status::infeasible;
        };
        for (int k = 0; k < equal; ++k) {
            const double* const np = a.data() + static_cast<std::size_t>(k) * n;
            if (active_ >= n) {
                direction(np);
                if (std::fabs(slack(k)) > 1e-7 * (1 + std::fabs(b[k]))) return contradiction(k);
                continue;
            }
            direction(np);
            const double c = curve(np), s = slack(k);
            double norm = 0;
            for (int i = 0; i < n; ++i) norm += np[i] * np[i];
            if (c <= noise * norm) {  // it follows from the others, or contradicts them
                if (std::fabs(s) > 1e-7 * (1 + std::fabs(b[k]))) return contradiction(k);
                continue;
            }
            const double t = -s / c;
            for (int i = 0; i < n; ++i) x[i] += t * z_[i];
            for (int i = 0; i < active_; ++i) u_[i] -= t * w_[i];
            u_[active_] = t;
            which_[active_] = k;
            in[k] = 1;
            if (!add()) return Status::trouble;
        }
        const int fixed = active_;
        for (int turn = 0; turn < 50 * (n + m) + 100; ++turn) {
            int ip = -1;
            double worst = -1e-9;  // smaller violations are rounding
            for (int k = equal; k < m; ++k) {
                if (in[k]) continue;
                const double s = slack(k) / (1 + std::fabs(b[k]));
                if (s < worst) worst = s, ip = k;
            }
            if (ip < 0) {
                u.assign(m, 0.0);
                for (int i = 0; i < active_; ++i) u[which_[i]] = u_[i];
                return Status::optimal;
            }
            const double* const np = a.data() + static_cast<std::size_t>(ip) * n;
            u_[active_] = 0;
            which_[active_] = ip;
            for (int inner = 0;; ++inner) {
                if (inner > 10 * (n + 2)) return Status::trouble;
                direction(np);
                double t1 = inf, top = 0;
                for (int k = 0; k < active_; ++k) top = std::max(top, std::fabs(w_[k]));
                int out = -1;
                for (int k = fixed; k < active_; ++k)
                    if (w_[k] > 1e-10 * top && u_[k] / w_[k] < t1) t1 = u_[k] / w_[k], out = k;
                const double c = curve(np), s = slack(ip);
                double norm = 0;
                for (int i = 0; i < n; ++i) norm += np[i] * np[i];
                const bool flat = active_ >= n || c <= noise * norm;
                const double t2 = flat ? inf : -s / c;
                const double t = std::min(t1, t2);
                if (!std::isfinite(t)) {
                    // This limit and the active ones, with these weights, add up to a contradiction.
                    u.assign(m, 0.0);
                    u[ip] = 1;
                    for (int k = 0; k < active_; ++k) u[which_[k]] = k < fixed ? -w_[k] : std::max(0.0, -w_[k]);
                    return -s > 1e-7 * (1 + std::fabs(b[ip])) ? Status::infeasible : Status::trouble;
                }
                if (!flat) for (int i = 0; i < n; ++i) x[i] += t * z_[i];
                for (int i = 0; i < active_; ++i) u_[i] -= t * w_[i];
                u_[active_] += t;
                if (t == t2) {
                    if (!add()) return Status::trouble;
                    in[ip] = 1;
                    break;
                }
                in[which_[out]] = 0;
                drop(out);
            }
        }
        return Status::trouble;
    }
};

}  // namespace eiya
