// An upper limit for quadratic forms of signs: max <C, s s'> with s in {-1, 1}^m.
//
// Every s s' is a positive semidefinite matrix X with ones on the diagonal, and every three signs
// satisfy the triangle inequalities, such as Xij + Xik + Xjk >= -1. For any multipliers y of the
// diagonal and lam >= 0 of the triangles, and any alpha > 0,
//
//     |[C - Diag(y) - T'lam]+|^2 / (2 alpha) + sum(y) + sum(lam) + alpha m^2 / 2
//
// is an upper limit, because |s s'| = m (Malick and Roupin, 2013; Krislock, Malick and Roupin,
// 2014). It is smooth in y and lam, so that a quasi-Newton method gets close to the semidefinite
// bound while alpha shrinks. Stopping early never makes the limit wrong.
#pragma once

#include "spectral.hpp"

#include <cstdint>
#include <random>
#include <unordered_set>

namespace eiya {

// s1 Xij + s2 Xik + s3 Xjk >= -1 with s1 s2 s3 = 1, for i < j < k.
struct Triangle {
    std::int16_t i, j, k, kind;
    std::uint64_t key() const {
        return (static_cast<std::uint64_t>(i) << 42) | (static_cast<std::uint64_t>(j) << 22) | (static_cast<std::uint64_t>(k) << 2) |
               static_cast<std::uint64_t>(kind);
    }
    double a() const { return kind < 2 ? 1 : -1; }
    double b() const { return kind == 0 || kind == 2 ? 1 : -1; }
    double c() const { return kind == 0 || kind == 3 ? 1 : -1; }
    static int kind_of(int s1, int s2) { return s1 > 0 ? (s2 > 0 ? 0 : 1) : (s2 > 0 ? 2 : 3); }
};

class SpinBound {
public:
    int m = 0;
    std::vector<double> c;  // m x m, symmetric, zeros on the diagonal
    double constant = 0;
    std::vector<Triangle> cuts;
    std::vector<double> z;  // y, then lam
    double alpha = 0;
    std::vector<double> x;  // the matrix at the last point
    Spectral positive;
    long evaluations = 0;

    double at(int i, int j) const { return x[static_cast<std::size_t>(i) * m + j]; }

    double evaluate(const std::vector<double>& point, std::vector<double>& gradient) {
        ++evaluations;
        work_ = c;
        double sum = 0;
        for (int i = 0; i < m; ++i) work_[static_cast<std::size_t>(i) * m + i] = -point[i], sum += point[i];
        for (std::size_t q = 0; q < cuts.size(); ++q) {
            const double l = point[m + q];
            if (l == 0) continue;
            const Triangle& t = cuts[q];
            sum += l;
            add(t.i, t.j, 0.5 * l * t.a());
            add(t.i, t.k, 0.5 * l * t.b());
            add(t.j, t.k, 0.5 * l * t.c());
        }
        positive.run(m, work_);
        double square = 0;
        x.assign(static_cast<std::size_t>(m) * m, 0);
        for (std::size_t k = 0; k < positive.values.size(); ++k) {
            const double v = positive.values[k], f = v / alpha;
            square += v * v;
            const double* e = &positive.vectors[k * m];
            for (int i = 0; i < m; ++i) axpy(f * e[i], e, &x[static_cast<std::size_t>(i) * m], i + 1);
        }
        for (int i = 0; i < m; ++i)
            for (int j = 0; j < i; ++j) x[static_cast<std::size_t>(j) * m + i] = x[static_cast<std::size_t>(i) * m + j];
        gradient.resize(point.size());
        for (int i = 0; i < m; ++i) gradient[i] = 1 - at(i, i);
        for (std::size_t q = 0; q < cuts.size(); ++q) {
            const Triangle& t = cuts[q];
            gradient[m + q] = 1 + t.a() * at(t.i, t.j) + t.b() * at(t.i, t.k) + t.c() * at(t.j, t.k);
        }
        return square / (2 * alpha) + sum + 0.5 * alpha * m * m;
    }

    // Lower the limit by projected limited-memory BFGS. Ends early below `enough`.
    double minimize(int most, double tolerance, double enough) {
        const std::size_t n = z.size();
        std::vector<double> g, trial(n), gt, d(n);
        double f = evaluate(z, g);
        struct Pair { std::vector<double> s, y; double rho; };
        std::vector<Pair> pairs;
        for (int turn = 0; turn < most && f + constant >= enough; ++turn) {
            double norm = 0;
            free_.assign(n, 1);
            for (std::size_t i = 0; i < n; ++i) {
                if (i >= static_cast<std::size_t>(m) && z[i] <= 0 && g[i] >= 0) free_[i] = 0;
                d[i] = free_[i] ? -g[i] : 0;
                norm = std::max(norm, std::fabs(d[i]));
            }
            if (norm < tolerance) break;
            const int size = static_cast<int>(n);
            std::vector<double> share(pairs.size());
            for (std::size_t k = pairs.size(); k-- > 0;) {
                share[k] = pairs[k].rho * dot(pairs[k].s.data(), d.data(), size);
                axpy(-share[k], pairs[k].y.data(), d.data(), size);
            }
            if (!pairs.empty()) {
                const Pair& p = pairs.back();
                const double scale = 1 / (p.rho * dot(p.y.data(), p.y.data(), size));
                for (double& v : d) v *= scale;
            } else {
                for (double& v : d) v *= alpha / std::max(1.0, norm);
            }
            for (std::size_t k = 0; k < pairs.size(); ++k)
                axpy(share[k] - pairs[k].rho * dot(pairs[k].y.data(), d.data(), size), pairs[k].s.data(), d.data(), size);
            double slope = 0;
            for (std::size_t i = 0; i < n; ++i) {
                if (!free_[i]) d[i] = 0;
                slope += d[i] * g[i];
            }
            if (slope >= 0) {
                if (pairs.empty()) break;
                pairs.clear();
                continue;
            }
            double step = 1, ft = 0;
            bool good = false;
            for (int tries = 0; tries < 12; ++tries) {
                double gain = 0;
                for (std::size_t i = 0; i < n; ++i) {
                    trial[i] = z[i] + step * d[i];
                    if (i >= static_cast<std::size_t>(m) && trial[i] < 0) trial[i] = 0;
                    gain += g[i] * (trial[i] - z[i]);
                }
                ft = evaluate(trial, gt);
                if (ft <= f + 1e-4 * gain) { good = true; break; }
                const double curve = ft - f - gain;
                step *= curve > 0 ? std::clamp(-0.5 * gain / curve, 0.1, 0.5) : 0.5;
            }
            if (!good) {
                if (pairs.empty()) break;
                pairs.clear();
                continue;
            }
            Pair p{std::vector<double>(n), std::vector<double>(n), 0};
            for (std::size_t i = 0; i < n; ++i) p.s[i] = trial[i] - z[i], p.y[i] = gt[i] - g[i];
            const double sy = dot(p.s.data(), p.y.data(), size);
            if (sy > 1e-12 * dot(p.y.data(), p.y.data(), size)) {
                p.rho = 1 / sy;
                if (pairs.size() == 12) pairs.erase(pairs.begin());
                pairs.push_back(std::move(p));
            }
            const double gain = f - ft;
            z.swap(trial), g.swap(gt), f = ft;
            if (gain < 1e-7 * std::max(1.0, std::fabs(f + constant))) break;
        }
        return f + constant;
    }

    void drop_idle(double least) {
        std::size_t kept = 0;
        for (std::size_t q = 0; q < cuts.size(); ++q)
            if (z[m + q] > least) cuts[kept] = cuts[q], z[m + kept] = z[m + q], ++kept;
        cuts.resize(kept), z.resize(m + kept);
    }

    // The most violated triangles that are not known yet.
    int separate(std::size_t most, double violation) {
        std::unordered_set<std::uint64_t> known;
        for (const Triangle& t : cuts) known.insert(t.key());
        struct Found { double value; Triangle t; };
        std::vector<Found> found;
        const double limit = -1 - violation;
        std::vector<double> low(static_cast<std::size_t>(m));
        for (int i = 0; i < m; ++i) {
            const double* xi = &x[static_cast<std::size_t>(i) * m];
            for (int j = i + 1; j < m; ++j) {
                const double* xj = &x[static_cast<std::size_t>(j) * m];
                const double a = xi[j];
                // The least of the four sums: a + |b + c| with the sign turned, and -a - |b - c|.
                for (int k = j + 1; k < m; ++k) {
                    const double plus = std::fabs(xi[k] + xj[k]), minus = std::fabs(xi[k] - xj[k]);
                    low[k] = std::min(a - plus, -a - minus);
                }
                for (int k = j + 1; k < m; ++k) {
                    if (low[k] > limit) continue;
                    const double b = xi[k], e = xj[k];
                    Triangle t{static_cast<std::int16_t>(i), static_cast<std::int16_t>(j), static_cast<std::int16_t>(k), 0};
                    if (a - std::fabs(b + e) <= -a - std::fabs(b - e)) t.kind = b + e < 0 ? 0 : 1;
                    else t.kind = b - e < 0 ? 2 : 3;
                    if (!known.count(t.key())) found.push_back({low[k], t});
                }
            }
        }
        if (found.size() > most) {
            std::nth_element(found.begin(), found.begin() + static_cast<std::ptrdiff_t>(most), found.end(),
                             [](const Found& p, const Found& q) { return p.value < q.value; });
            found.resize(most);
        }
        for (const Found& f : found) cuts.push_back(f.t), z.push_back(0);
        return static_cast<int>(found.size());
    }

    // Signs by random planes through the vectors behind X, improved by single changes.
    double round(std::mt19937_64& random, int tries, std::vector<signed char>& best) {
        std::normal_distribution<double> normal;
        const std::size_t count = positive.values.size();
        std::vector<double> value(static_cast<std::size_t>(m)), field(static_cast<std::size_t>(m));
        std::vector<signed char> s(static_cast<std::size_t>(m));
        double top = -std::numeric_limits<double>::infinity();
        for (int t = 0; t < tries; ++t) {
            std::fill(value.begin(), value.end(), 0.0);
            for (std::size_t k = 0; k < count; ++k)
                axpy(std::sqrt(positive.values[k]) * normal(random), &positive.vectors[k * m], value.data(), m);
            for (int i = 0; i < m; ++i) s[i] = value[i] >= 0 ? 1 : -1;
            const double v = climb(s, field);
            if (v > top) top = v, best = s;
        }
        return top;
    }
    // All combinations of a few signs, where neighbours differ in one sign (Gray code).
    double enumerate(std::vector<signed char>& best) const {
        std::vector<signed char> s(static_cast<std::size_t>(m), 1);
        std::vector<double> field(static_cast<std::size_t>(m), 0);
        double value = constant;
        for (int i = 0; i < m; ++i) {
            for (int j = 0; j < m; ++j) field[i] += c[static_cast<std::size_t>(i) * m + j];
            value += field[i];
        }
        best = s;
        double top = value;
        for (std::uint32_t k = 1; k < (1u << (m - 1)); ++k) {  // the last sign stays: -s is the same as s
            int i = 0;
            while (!((k >> i) & 1)) ++i;
            value -= 4 * s[i] * field[i];
            s[i] = static_cast<signed char>(-s[i]);
            axpy(2.0 * s[i], &c[static_cast<std::size_t>(i) * m], field.data(), m);
            if (value > top + 1e-12) top = value, best = s;
        }
        return top;
    }
    double climb(std::vector<signed char>& s, std::vector<double>& field) const {
        for (int i = 0; i < m; ++i) {
            double v = 0;
            const double* r = &c[static_cast<std::size_t>(i) * m];
            for (int j = 0; j < m; ++j) v += r[j] * s[j];
            field[i] = v;
        }
        auto flip = [&](int i) {
            s[i] = static_cast<signed char>(-s[i]);
            axpy(2.0 * s[i], &c[static_cast<std::size_t>(i) * m], field.data(), m);
        };
        while (true) {
            int pick = -1, other = -1;
            double gain = 1e-9;
            for (int i = 0; i < m; ++i) if (-s[i] * field[i] > gain) gain = -s[i] * field[i], pick = i;
            if (pick < 0) {  // two signs at once, which exchanges the members of a group
                for (int i = 0; i < m; ++i) {
                    const double* r = &c[static_cast<std::size_t>(i) * m];
                    const double mine = -s[i] * field[i];
                    for (int j = 0; j < i; ++j) {
                        const double both = mine - s[j] * field[j] + 2 * r[j] * s[i] * s[j];
                        if (both > gain) gain = both, pick = i, other = j;
                    }
                }
            }
            if (pick < 0) break;
            flip(pick);
            if (other >= 0) flip(other);
        }
        double v = constant;
        for (int i = 0; i < m; ++i) v += s[i] * field[i];
        return v;
    }

private:
    std::vector<double> work_;
    std::vector<char> free_;
    void add(int i, int j, double v) {
        work_[static_cast<std::size_t>(i) * m + j] += v;
        work_[static_cast<std::size_t>(j) * m + i] += v;
    }
};
}  // namespace eiya
