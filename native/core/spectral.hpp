// The positive part of a symmetric matrix: its positive eigenvalues and their vectors.
//
// Householder reduction to a tridiagonal matrix, eigenvalues by implicit QL, and vectors by
// inverse iteration, which costs little if only a few eigenvalues are positive. Residuals are
// checked, and QL with vectors takes over where inverse iteration is not accurate.
#pragma once

#include <algorithm>
#include <cmath>
#include <limits>
#include <vector>

namespace eiya {

inline double dot(const double* a, const double* b, int n) {
    double s[8] = {};
    int i = 0;
    for (; i + 8 <= n; i += 8)
        for (int k = 0; k < 8; ++k) s[k] += a[i + k] * b[i + k];
    double rest = 0;
    for (; i < n; ++i) rest += a[i] * b[i];
    return ((s[0] + s[4]) + (s[1] + s[5])) + ((s[2] + s[6]) + (s[3] + s[7])) + rest;
}
inline void axpy(double f, const double* x, double* y, int n) {
    for (int i = 0; i < n; ++i) y[i] += f * x[i];
}

class Spectral {
    int n_ = 0;
    std::vector<double> d_, e_, beta_, p_, d2_, e2_, work_;
    std::vector<double> z_;  // vectors of the tridiagonal matrix, one per row

    // Eigenvalues of the tridiagonal matrix d, e. With z, its rows turn into the vectors.
    bool ql(std::vector<double>& d, std::vector<double>& e, double* z) {
        for (int l = 0; l < n_; ++l) {
            for (int turn = 0;; ++turn) {
                int m = l;
                for (; m < n_ - 1; ++m) {
                    const double size = std::fabs(d[m]) + std::fabs(d[m + 1]);
                    if (std::fabs(e[m]) <= std::numeric_limits<double>::epsilon() * size) break;
                }
                if (m == l) break;
                if (turn == 60) return false;
                double g = (d[l + 1] - d[l]) / (2 * e[l]), r = std::hypot(g, 1.0);
                g = d[m] - d[l] + e[l] / (g + std::copysign(r, g));
                double s = 1, c = 1, p = 0;
                int i = m - 1;
                for (; i >= l; --i) {
                    double f = s * e[i];
                    const double b = c * e[i];
                    r = std::sqrt(f * f + g * g);
                    e[i + 1] = r;
                    if (r == 0) {
                        d[i + 1] -= p;
                        e[m] = 0;
                        break;
                    }
                    s = f / r, c = g / r;
                    g = d[i + 1] - p;
                    r = (d[i] - g) * s + 2 * c * b;
                    p = s * r;
                    d[i + 1] = g + p;
                    g = c * r - b;
                    if (z) {
                        double* lower = z + static_cast<std::size_t>(i) * n_;
                        double* upper = lower + n_;
                        for (int k = 0; k < n_; ++k) {
                            const double u = upper[k], v = lower[k];
                            upper[k] = s * v + c * u;
                            lower[k] = c * v - s * u;
                        }
                    }
                }
                if (r == 0 && i >= l) continue;
                d[l] -= p;
                e[l] = g;
                e[m] = 0;
            }
        }
        return true;
    }

    // One vector of the tridiagonal matrix for an eigenvalue. Solves with partial pivoting.
    void solve(double value, double* x) {
        double *a = work_.data(), *b = a + n_, *c = b + n_;
        // Row i holds a (diagonal), b (next), c (after next) once the rows before are eliminated.
        const double tiny = std::numeric_limits<double>::min() * 1e10 + norm_ * 1e-17;
        double diagonal = d_[0] - value, next = n_ > 1 ? e_[0] : 0;
        for (int i = 0; i + 1 < n_; ++i) {
            const double low = e_[i], below = d_[i + 1] - value, after = i + 2 < n_ ? e_[i + 1] : 0;
            if (std::fabs(diagonal) >= std::fabs(low)) {
                if (std::fabs(diagonal) < tiny) diagonal = tiny;
                const double f = low / diagonal;
                a[i] = diagonal, b[i] = next, c[i] = 0;
                x[i + 1] -= f * x[i];
                diagonal = below - f * next, next = after;
            } else {
                const double f = diagonal / low;
                a[i] = low, b[i] = below, c[i] = after;
                std::swap(x[i], x[i + 1]);
                x[i + 1] -= f * x[i];
                diagonal = next - f * below, next = -f * after;
            }
        }
        if (std::fabs(diagonal) < tiny) diagonal = tiny;
        a[n_ - 1] = diagonal, b[n_ - 1] = c[n_ - 1] = 0;
        for (int i = n_ - 1; i >= 0; --i) {
            double v = x[i];
            if (i + 1 < n_) v -= b[i] * x[i + 1];
            if (i + 2 < n_) v -= c[i] * x[i + 2];
            x[i] = v / a[i];
            if (std::fabs(x[i]) > 1e100)
                for (int k = 0; k < n_; ++k) x[k] *= 1e-100;
        }
    }
    double norm_ = 0;

    bool inverse(const std::vector<double>& values) {
        const int count = static_cast<int>(values.size());
        z_.assign(static_cast<std::size_t>(count) * n_, 0);
        double last = -std::numeric_limits<double>::infinity();
        unsigned seed = 1;
        for (int k = 0; k < count; ++k) {
            double* x = &z_[static_cast<std::size_t>(k) * n_];
            for (int i = 0; i < n_; ++i) seed = seed * 1664525u + 1013904223u, x[i] = 0.5 + seed / 4294967296.0;
            // Equal eigenvalues are moved apart a little, so that their vectors differ.
            const double value = std::max(values[k], last + 1e-15 * norm_);
            last = value;
            bool good = false;
            for (int turn = 0; turn < 5 && !good; ++turn) {
                solve(value, x);
                for (int again = 0; again < 2; ++again)
                    for (int q = 0; q < k; ++q) {
                        const double* other = &z_[static_cast<std::size_t>(q) * n_];
                        axpy(-dot(other, x, n_), other, x, n_);
                    }
                const double size = std::sqrt(dot(x, x, n_));
                if (!(size > 0) || !std::isfinite(size)) return false;
                for (int i = 0; i < n_; ++i) x[i] /= size;
                if (turn == 0) continue;
                double worst = 0;
                for (int i = 0; i < n_; ++i) {
                    double v = (d_[i] - values[k]) * x[i];
                    if (i) v += e_[i - 1] * x[i - 1];
                    if (i + 1 < n_) v += e_[i] * x[i + 1];
                    worst = std::max(worst, std::fabs(v));
                }
                good = worst <= 1e-12 * norm_;
            }
            if (!good) return false;
        }
        return true;
    }

public:
    std::vector<double> values;   // positive eigenvalues in rising order
    std::vector<double> vectors;  // their vectors, one per row

    // a: full symmetric matrix by rows, which is destroyed.
    void run(int n, std::vector<double>& a) {
        n_ = n;
        d_.assign(n, 0), e_.assign(n, 0), beta_.assign(n, 0), p_.assign(n, 0), work_.resize(3 * static_cast<std::size_t>(n));
        auto row = [&](int i) { return &a[static_cast<std::size_t>(i) * n]; };
        for (int k = 0; k + 2 < n; ++k) {
            double* v = row(k);
            d_[k] = v[k];
            const int from = k + 1, size = n - from;
            const double length = std::sqrt(dot(v + from, v + from, size));
            if (length == 0) {
                for (int j = from + 1; j < n; ++j) row(from)[j] = row(j)[from];
                continue;
            }
            const double head = v[from] > 0 ? -length : length;
            e_[k] = head;
            v[from] -= head;
            const double beta = 1 / (length * length - head * (v[from] + head));  // 2 / |v|^2
            beta_[k] = beta;
            // p = beta * A v over the lower triangle, then A -= v w' + w v'.
            std::fill(p_.begin() + from, p_.end(), 0.0);
            for (int i = from; i < n; ++i) {
                const double* r = row(i);
                p_[i] += dot(r + from, v + from, i - from) + r[i] * v[i];
                axpy(v[i], r + from, &p_[from], i - from);
            }
            for (int i = from; i < n; ++i) p_[i] *= beta;
            const double half = 0.5 * beta * dot(&p_[from], v + from, size);
            axpy(-half, v + from, &p_[from], size);
            for (int i = from; i < n; ++i) {
                double* r = row(i);
                const double vi = v[i], wi = p_[i];
                const double *pv = v, *pw = p_.data();
                for (int j = from; j <= i; ++j) r[j] -= vi * pw[j] + wi * pv[j];
            }
            for (int j = from + 1; j < n; ++j) row(from)[j] = row(j)[from];  // the next column, as a row
        }
        if (n > 1) d_[n - 2] = row(n - 2)[n - 2], e_[n - 2] = row(n - 1)[n - 2];
        d_[n - 1] = row(n - 1)[n - 1];
        norm_ = 0;
        for (int i = 0; i < n; ++i) norm_ = std::max(norm_, std::fabs(d_[i]) + 2 * std::fabs(e_[i]));
        norm_ = std::max(norm_, std::numeric_limits<double>::min());

        d2_ = d_, e2_ = e_;
        ql(d2_, e2_, nullptr);
        values.clear();
        for (double v : d2_) if (v > 1e-14 * norm_) values.push_back(v);
        std::sort(values.begin(), values.end());
        const int count = static_cast<int>(values.size());
        if (4 * count > 3 * n || !inverse(values)) {
            d2_ = d_, e2_ = e_;
            std::vector<double> all(static_cast<std::size_t>(n) * n, 0);
            for (int i = 0; i < n; ++i) all[static_cast<std::size_t>(i) * n + i] = 1;
            ql(d2_, e2_, all.data());
            std::vector<int> order;
            for (int i = 0; i < n; ++i) if (d2_[i] > 1e-14 * norm_) order.push_back(i);
            std::sort(order.begin(), order.end(), [&](int i, int j) { return d2_[i] < d2_[j]; });
            values.clear(), z_.clear();
            for (int i : order) {
                values.push_back(d2_[i]);
                z_.insert(z_.end(), all.begin() + static_cast<std::ptrdiff_t>(i) * n, all.begin() + static_cast<std::ptrdiff_t>(i + 1) * n);
            }
        }
        // Back from the tridiagonal matrix to the original one.
        vectors.swap(z_);
        for (int q = 0; q < static_cast<int>(values.size()); ++q) {
            double* x = &vectors[static_cast<std::size_t>(q) * n];
            for (int k = n - 3; k >= 0; --k) {
                if (beta_[k] == 0) continue;
                const double* v = row(k);
                axpy(-beta_[k] * dot(v + k + 1, x + k + 1, n - k - 1), v + k + 1, x + k + 1, n - k - 1);
            }
        }
    }
};
}  // namespace eiya
