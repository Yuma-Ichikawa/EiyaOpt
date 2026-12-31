// Lower bounds that hold in spite of rounding.
//
// For any row prices y and any x within its bounds,
//
//     cost x  =  y (A x) + (cost - y A) x  >=  sum_i min(y_i lo_i, y_i hi_i)
//                                             + sum_j min(d_j lb_j, d_j ub_j),   d = cost - y A.
//
// So the prices may come from an inexact simplex method. Only this evaluation has to be careful:
// it tracks the largest possible rounding error and subtracts it (Neumaier and Shcherbina, 2004).
// With cost = 0, a positive value proves that no x satisfies the rows.
//
// A variable without a bound allows no error at all: its d_j must not be negative. An anchor y0,
// whose reduced costs are strictly positive for these variables, repairs this. Prices are mixed
// with a tiny share of it (the idea of the interior point methods for exact integer programming
// of Steffy and Wolter, 2013). A ray r becomes y0 + K r, which exceeds any known objective.
#pragma once

#include "model.hpp"

namespace eiya {

class Rigor {
    std::vector<double> reduced_, size_, mixed_;
    std::vector<int> terms_;

public:
    const std::vector<double>* anchor = nullptr;
    bool rounded = false;  // some bound relied on a tolerance after all

    // A bound on the cost from prices of the simplex method.
    double objective(const Model& p, const std::vector<double>& price, const Bounds& b) {
        double best = bound(p, p.cost.data(), price.data(), b.lb.data(), b.ub.data());
        if (anchor == nullptr || std::isfinite(best)) return best;
        for (double share : {1e-10, 1e-8, 1e-6, 1e-4}) {
            blend(price, 1 - share, share);
            best = bound(p, p.cost.data(), mixed_.data(), b.lb.data(), b.ub.data());
            if (std::isfinite(best)) break;
        }
        return best;
    }

    // Whether a ray proves that no plan within the bounds costs less than the limit.
    bool excludes(const Model& p, const std::vector<double>& ray, const Bounds& b, double limit) {
        if (bound(p, nullptr, ray.data(), b.lb.data(), b.ub.data()) > 0) return true;
        if (anchor == nullptr || !std::isfinite(limit)) return false;
        double size = 0;
        for (double v : ray) size = std::max(size, std::fabs(v));
        if (size == 0) return false;
        for (double factor : {1e2, 1e4, 1e6, 1e8}) {
            blend(ray, factor / size, 1);
            if (bound(p, p.cost.data(), mixed_.data(), b.lb.data(), b.ub.data()) > limit) return true;
        }
        return false;
    }

    // Reduced costs of the last call and their error, for fixing variables.
    const std::vector<double>& reduced() const { return reduced_; }
    double error(int j) const { return (terms_[j] + 3) * unit * 1.01 * size_[j]; }

    double bound(const Model& p, const double* cost, const double* price, const double* lb,
                 const double* ub) {
        const int n = p.n;
        reduced_.resize(n);
        size_.resize(n);
        terms_.assign(n, 0);
        for (int j = 0; j < n; ++j) {
            reduced_[j] = cost ? cost[j] : 0.0;
            size_[j] = std::fabs(reduced_[j]);
        }
        double total = 0, magnitude = 0;
        long count = 0;
        auto add = [&](double term) {
            total += term;
            magnitude += std::fabs(term);
            ++count;
        };
        for (int i = 0; i < p.m; ++i) {
            const double y = price[i];
            if (y == 0) continue;
            const double side = y > 0 ? p.lo[i] : p.hi[i];
            if (!std::isfinite(side)) continue;  // the price has the wrong sign: use zero
            add(y * side);
            for (int k = p.rows.begin(i); k < p.rows.end(i); ++k) {
                const int j = p.rows.index[k];
                const double t = y * p.rows.value[k];
                reduced_[j] -= t;
                size_[j] += std::fabs(t);
                ++terms_[j];
            }
        }
        double slack = 0;
        for (int j = 0; j < n; ++j) {
            const double d = reduced_[j];
            const double wrong = terms_[j] ? error(j) : 0.0;
            if (d == 0 && wrong == 0) continue;
            const double side = d > 0 ? lb[j] : ub[j];
            // If the sign of d is certain, only one bound matters.
            const double range = std::fabs(d) >= wrong
                                     ? std::fabs(side)
                                     : std::max(std::fabs(lb[j]), std::fabs(ub[j]));
            if (!std::isfinite(range)) {
                if (!std::isfinite(lb[j]) && !std::isfinite(ub[j]) &&
                    std::fabs(d) <= 1e-9 * (1 + size_[j])) {
                    rounded = true;  // a free variable needs d = 0 exactly
                    continue;
                }
                return -inf;
            }
            slack += wrong * range;
            add(d * side);
        }
        const double lost = (count + 4) * unit * 1.01 * magnitude + slack * 1.000001;
        return total - lost - 1e-300;
    }

private:
    void blend(const std::vector<double>& price, double a, double b) {
        mixed_.resize(price.size());
        for (std::size_t i = 0; i < price.size(); ++i)
            mixed_[i] = a * price[i] + (i < anchor->size() ? b * (*anchor)[i] : 0.0);
    }
};

}  // namespace eiya
