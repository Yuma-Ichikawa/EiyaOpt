// Choose a few, and how much of each: convex quadratic programs with on/off decisions.
//
//     minimize  x'Rx + sum_i d_i x_i^2 + c'x + f'z
//     subject to  lo <= M (x, z) <= hi,   l_i z_i <= x_i <= u_i z_i,   z_i in {0, 1}
//
// Portfolios with a limited number of positions, regression on a few variables and quadratic
// costs of machines that can be off have this form. Relaxing z naively says almost nothing.
// Here d_i x_i^2 becomes d_i x_i^2 / z_i, its perspective, which is exact for z in {0, 1}.
//
// A node is solved by the alternating direction method of multipliers. Pairs (x_i, z_i) separate,
// the rest is one linear system whose matrix is the same in all nodes, so an iteration is a few
// products with matrices. Any multipliers give a valid bound in closed form, so a node may end
// long before it has converged (the idea of Hazimeh, Mazumder and Saab, 2022, for regression).
#pragma once

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <deque>
#include <limits>
#include <mutex>
#include <random>
#include <thread>
#include <vector>

namespace eiya {

struct Pairs {
    static constexpr double inf = std::numeric_limits<double>::infinity();
    int n = 0, m = 0;
    std::vector<double> rest;         // R, n x n
    std::vector<double> alone;        // d
    std::vector<double> cx, cz, low, high;
    std::vector<signed char> state;   // 0: off, 1: on, -1: open
    std::vector<double> rows;         // M, m x 2n: first x, then z
    std::vector<double> lo, hi;
    double row(int i, int j) const { return rows[static_cast<std::size_t>(i) * 2 * n + j]; }
};

// Gauss-Jordan inverse of a symmetric positive definite matrix.
inline std::vector<double> inverted(std::vector<double> a, int n) {
    for (int k = 0; k < n; ++k) {
        double* const top = a.data() + static_cast<std::size_t>(k) * n;
        const double pivot = 1 / top[k];
        for (int j = 0; j < n; ++j) top[j] *= pivot;
        top[k] = pivot;
        for (int i = 0; i < n; ++i) {
            if (i == k) continue;
            double* const row = a.data() + static_cast<std::size_t>(i) * n;
            const double f = row[k];
            if (f == 0) continue;
            row[k] = 0;
            for (int j = 0; j < n; ++j) row[j] -= f * top[j];
        }
    }
    return a;
}

inline void multiply(const std::vector<double>& a, int rows, int columns, const double* x, double* y) {
    for (int i = 0; i < rows; ++i) {
        const double* const r = a.data() + static_cast<std::size_t>(i) * columns;
        double s0 = 0, s1 = 0, s2 = 0, s3 = 0;
        int j = 0;
        for (; j + 4 <= columns; j += 4) {
            s0 += r[j] * x[j], s1 += r[j + 1] * x[j + 1];
            s2 += r[j + 2] * x[j + 2], s3 += r[j + 3] * x[j + 3];
        }
        for (; j < columns; ++j) s0 += r[j] * x[j];
        y[i] = s0 + s1 + s2 + s3;
    }
}

// The matrices of the method for one choice of its step size.
class Relaxation {
    const Pairs& p_;
    std::vector<double> inner_;   // (2 R + rho I)^-1
    std::vector<double> wide_;    // K0^-1 M', stored by rows of M
    std::vector<double> small_;   // (S^-1) for the rows
    std::vector<double> y_, r_, t_, q_, g_, back_;

public:
    double rho;
    std::vector<double> sigma;  // step size per row

    // The state of a node: pairs before their projection, and rows before theirs.
    struct State { std::vector<double> w, v; };

    Relaxation(const Pairs& p, double step) : p_(p), rho(step) { factorize(); }

    void factorize() {
        const int n = p_.n, m = p_.m;
        std::vector<double> k(p_.rest);
        for (double& v : k) v *= 2;
        for (int i = 0; i < n; ++i) k[static_cast<std::size_t>(i) * n + i] += rho;
        inner_ = inverted(std::move(k), n);
        sigma.resize(m);
        for (int i = 0; i < m; ++i) sigma[i] = p_.lo[i] == p_.hi[i] ? 30 * rho : rho;
        wide_.assign(static_cast<std::size_t>(m) * 2 * n, 0.0);
        for (int i = 0; i < m; ++i) {
            double* const w = wide_.data() + static_cast<std::size_t>(i) * 2 * n;
            multiply(inner_, n, n, p_.rows.data() + static_cast<std::size_t>(i) * 2 * n, w);
            for (int j = n; j < 2 * n; ++j) w[j] = p_.row(i, j) / rho;
        }
        std::vector<double> s(static_cast<std::size_t>(m) * m);
        for (int i = 0; i < m; ++i)
            for (int k2 = 0; k2 < m; ++k2) {
                double v = i == k2 ? 1 / sigma[i] : 0;
                for (int j = 0; j < 2 * n; ++j) v += p_.row(i, j) * wide_[static_cast<std::size_t>(k2) * 2 * n + j];
                s[static_cast<std::size_t>(i) * m + k2] = v;
            }
        small_ = inverted(std::move(s), m);
        y_.assign(2 * n, 0.0), r_.assign(2 * n, 0.0), g_.assign(2 * n, 0.0);
        t_.assign(m, 0.0), q_.assign(m, 0.0), back_.assign(2 * n, 0.0);
    }

    State fresh() const { return {std::vector<double>(2 * p_.n, 0.0), std::vector<double>(p_.m, 0.0)}; }

    // The closest pair to (a, b), where distance counts rho / 2 and the curve d x^2 / z.
    void project(int i, signed char state, double a, double b, double& x, double& z) const {
        const double d = p_.alone[i], l = p_.low[i], u = p_.high[i];
        if (state == 0) { x = z = 0; return; }
        if (state > 0) {
            z = 1;
            x = std::min(u, std::max(l, rho * a / (2 * d + rho)));
            return;
        }
        // Without limits: (z - b) (2 d + rho z)^2 = d rho a^2, which has one root above b.
        double at = std::max(b, 0.0);
        if (d > 0) {
            const double right = d * rho * a * a;
            if (b < 0 && -b * 4 * d * d >= right) { x = z = 0; return; }
            at = std::max(at, b + right / ((2 * d + rho * 1.5) * (2 * d + rho * 1.5)));
            for (int k = 0; k < 30; ++k) {
                const double h = 2 * d + rho * at, value = (at - b) * h * h - right;
                const double next = at - value / (h * h + 2 * rho * (at - b) * h);
                if (std::fabs(next - at) <= 1e-13 * (1 + at)) { at = next; break; }
                at = std::max(next, 0.0);
            }
        }
        const double ratio = 2 * d + rho * at > 0 ? rho * a / (2 * d + rho * at) : (a > 0 ? u : l);
        if (ratio > u || ratio < l) {
            const double r = ratio > u ? u : l;
            at = (rho * (r * a + b) - d * r * r) / (rho * (r * r + 1));
        }
        if (at <= 0) { x = z = 0; return; }
        if (at >= 1) {
            z = 1;
            x = std::min(u, std::max(l, rho * a / (2 * d + rho)));
            return;
        }
        z = at;
        x = z * std::min(u, std::max(l, rho * a / (2 * d + rho * z)));
    }

    void pairs(const State& s, const std::vector<signed char>& state, std::vector<double>& p) const {
        const int n = p_.n;
        p.resize(2 * n);
        for (int i = 0; i < n; ++i) project(i, state[i], s.w[i], s.w[n + i], p[i], p[n + i]);
    }

    // Some iterations. Returns the largest distance between the two copies of the variables.
    double iterate(State& s, const std::vector<signed char>& state, std::vector<double>& p, int count) {
        const int n = p_.n, m = p_.m;
        constexpr double over = 1.6;
        double distance = 0;
        pairs(s, state, p);
        std::vector<double>& side = q_;
        for (int turn = 0; turn < count; ++turn) {
            // K y = rho (2 p - w) + M' sigma (2 s - v) - cost
            for (int j = 0; j < 2 * n; ++j) r_[j] = rho * (2 * p[j] - s.w[j]) - (j < n ? p_.cx[j] : p_.cz[j - n]);
            for (int i = 0; i < m; ++i) {
                side[i] = std::min(p_.hi[i], std::max(p_.lo[i], s.v[i]));
                const double f = sigma[i] * (2 * side[i] - s.v[i]);
                if (f == 0) continue;
                const double* const row = p_.rows.data() + static_cast<std::size_t>(i) * 2 * n;
                for (int j = 0; j < 2 * n; ++j) r_[j] += f * row[j];
            }
            solve(r_, y_);
            distance = 0;
            for (int i = 0; i < m; ++i) {
                const double* const row = p_.rows.data() + static_cast<std::size_t>(i) * 2 * n;
                double a = 0;
                for (int j = 0; j < 2 * n; ++j) a += row[j] * y_[j];
                distance = std::max(distance, std::fabs(a - side[i]));
                s.v[i] += over * (a - side[i]);
            }
            for (int j = 0; j < 2 * n; ++j) {
                distance = std::max(distance, std::fabs(y_[j] - p[j]));
                s.w[j] += over * (y_[j] - p[j]);
            }
            pairs(s, state, p);
        }
        return distance;
    }

    // What the multipliers of a state prove: no plan with these on/off states costs less.
    // gain[i] is the value of a pair if it is on, compared with off.
    double bound(const State& s, const std::vector<signed char>& state, const std::vector<double>& p,
                 std::vector<double>& gain) {
        mu_.resize(p_.m);
        for (int i = 0; i < p_.m; ++i)
            mu_[i] = sigma[i] * (s.v[i] - std::min(p_.hi[i], std::max(p_.lo[i], s.v[i])));
        return bound(mu_, state, p, gain);
    }

    // The same for any multipliers of the rows and any amounts p.
    double bound(const std::vector<double>& prices, const std::vector<signed char>& state,
                 const std::vector<double>& p, std::vector<double>& gain) {
        const int n = p_.n, m = p_.m;
        // For x the multipliers follow from the point, for z from the rows.
        multiply(p_.rest, n, n, p.data(), y_.data());
        double value = 0, size = 0;
        for (int i = 0; i < n; ++i) value -= y_[i] * p[i], g_[i] = p_.cx[i] + 2 * y_[i], g_[n + i] = p_.cz[i];
        for (int i = 0; i < m; ++i) {
            double mu = prices[i];
            if (mu > 0 && !std::isfinite(p_.hi[i])) mu = 0;
            if (mu < 0 && !std::isfinite(p_.lo[i])) mu = 0;
            if (mu == 0) continue;
            value -= mu * (mu > 0 ? p_.hi[i] : p_.lo[i]);
            size += std::fabs(mu * (mu > 0 ? p_.hi[i] : p_.lo[i]));
            const double* const row = p_.rows.data() + static_cast<std::size_t>(i) * 2 * n;
            for (int j = 0; j < 2 * n; ++j) g_[j] += mu * row[j];
        }
        gain.resize(n);
        for (int i = 0; i < n; ++i) {
            const double d = p_.alone[i], g = g_[i];
            double x = d > 0 ? -g / (2 * d) : g > 0 ? p_.low[i] : p_.high[i];
            x = std::min(p_.high[i], std::max(p_.low[i], x));
            gain[i] = d * x * x + g * x + g_[n + i];
            value += state[i] == 0 ? 0.0 : state[i] > 0 ? gain[i] : std::min(0.0, gain[i]);
            size += std::fabs(gain[i]);
        }
        return value - 1e-14 * (size + std::fabs(value)) * (n + m);
    }

private:
    void solve(const std::vector<double>& r, std::vector<double>& y) {
        const int n = p_.n, m = p_.m;
        multiply(inner_, n, n, r.data(), y.data());
        for (int j = n; j < 2 * n; ++j) y[j] = r[j] / rho;
        if (m == 0) return;
        multiply(wide_, m, 2 * n, r.data(), t_.data());
        std::vector<double>& u = u_;
        u.resize(m);
        multiply(small_, m, m, t_.data(), u.data());
        for (int i = 0; i < m; ++i) {
            const double f = u[i];
            if (f == 0) continue;
            const double* const w = wide_.data() + static_cast<std::size_t>(i) * 2 * n;
            for (int j = 0; j < 2 * n; ++j) y[j] -= f * w[j];
        }
    }
    std::vector<double> u_, mu_;

public:
    // Whether the direction in which the rows drift proves that they cannot hold together.
    bool separates(const std::vector<double>& drift, const std::vector<signed char>& state) const {
        const int n = p_.n, m = p_.m;
        std::vector<double> g(2 * n, 0.0);
        double value = 0, size = 0;
        for (int i = 0; i < m; ++i) {
            double mu = drift[i];
            if (mu > 0 && !std::isfinite(p_.hi[i])) mu = 0;
            if (mu < 0 && !std::isfinite(p_.lo[i])) mu = 0;
            if (mu == 0) continue;
            const double term = mu * (mu > 0 ? p_.hi[i] : p_.lo[i]);
            value -= term, size += std::fabs(term) + std::fabs(mu);
            for (int j = 0; j < 2 * n; ++j) g[j] += mu * p_.row(i, j);
        }
        for (int i = 0; i < n; ++i) {
            const double on = std::min(g[i] * p_.low[i], g[i] * p_.high[i]) + g[n + i];
            value += state[i] == 0 ? 0.0 : state[i] > 0 ? on : std::min(0.0, on);
            size += std::fabs(on);
        }
        return value > 1e-9 * size && size > 0;
    }
};

}  // namespace eiya
