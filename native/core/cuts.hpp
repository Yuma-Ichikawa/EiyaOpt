// Cutting planes that stay valid in floating point arithmetic.
//
// A row of the simplex tableau only suggests multipliers y. The cut is derived from the original
// rows with these multipliers. Every number that is not known exactly is moved in the direction
// that weakens the cut. The derivation is mixed-integer rounding (Marchand and Wolsey, 2001):
//
//     sum_i y_i (A_i x + t_i) = sum_i y_i side_i,   t_i >= 0 the distance to the active side,
//
// then variables are measured from their nearer bound and the coefficients are rounded.
#pragma once

#include "model.hpp"

namespace eiya {

struct Cut {
    std::vector<int> index;
    std::vector<double> value;
    double hi = 0, violation = 0;  // value x <= hi
};

class Separator {
    struct Slack { int row; double y; bool high; };
    std::vector<double> row_, size_, out_, blur_;
    std::vector<int> used_, touched_;
    std::vector<char> seen_, marked_;
    std::vector<Slack> slacks_;

    void add(int j, double v, double size) {
        if (!marked_[j]) marked_[j] = 1, touched_.push_back(j), out_[j] = blur_[j] = 0;
        out_[j] += v;
        blur_[j] += size;
    }

    bool round(const Model& p, const Bounds& b, const std::vector<double>& x, double rhs,
               double rhs_size, double scale, Cut& cut) {
        for (int j : touched_) marked_[j] = 0;
        touched_.clear();
        double right = rhs * scale, size = rhs_size * scale;
        auto reach = [&](int j) { return std::max(std::fabs(b.lb[j]), std::fabs(b.ub[j])); };
        // First pass: the right-hand side after measuring from the bounds.
        for (int j : used_) {
            const double a = row_[j] * scale, wrong = 64 * unit * size_[j] * scale;
            if (a == 0 && wrong == 0) continue;
            if (!std::isfinite(reach(j)) && (wrong > 0 || std::fabs(a) < 1e-9)) {
                if (!std::isfinite(b.lb[j]) && !std::isfinite(b.ub[j])) return false;
                if (wrong > 1e-12 || std::fabs(a) < 1e-9) return false;
            }
            const double range = std::isfinite(reach(j)) ? reach(j) : 1e9;
            right += wrong * range;
            if (std::fabs(a) < 1e-9) { right += std::fabs(a) * range; continue; }
            const double at = near_upper(b, x, j) ? b.ub[j] : b.lb[j];
            right -= a * at;
            size += std::fabs(a * at);
        }
        right += 64 * unit * size;
        const double whole = std::floor(right), f0 = right - whole;
        if (f0 < 0.02 || f0 > 0.98) return false;
        const double over = 1 / (1 - f0);
        double hi = whole, hi_size = std::fabs(whole);
        for (int j : used_) {
            const double a = row_[j] * scale;
            if (std::fabs(a) < 1e-9) continue;
            const bool upper = near_upper(b, x, j);
            const double z = upper ? -a : a;  // coefficient of the distance to the bound
            double c;
            if (p.integral[j]) {
                const double down = std::floor(z), f = z - down;
                c = down + std::max(0.0, f - f0) * over;
            } else {
                c = std::min(0.0, z) * over;
            }
            if (c == 0) continue;
            c -= 1e-13 * std::fabs(c);  // smaller coefficients of z >= 0 are weaker
            const double at = upper ? b.ub[j] : b.lb[j];
            const double v = upper ? -c : c;
            add(j, v, std::fabs(v));
            hi += v * at;
            hi_size += std::fabs(v * at);
        }
        for (const Slack& s : slacks_) {
            // Continuous distances count only with a negative coefficient. Put rows back in.
            const double e = (s.high ? s.y : -s.y) * scale;
            if (e >= 0) continue;
            const double g = e * over * (1 + 1e-13);
            const double side = s.high ? p.hi[s.row] : p.lo[s.row];
            const double sign = s.high ? -g : g;
            for (int k = p.rows.begin(s.row); k < p.rows.end(s.row); ++k) {
                const double v = sign * p.rows.value[k];
                add(p.rows.index[k], v, std::fabs(v));
            }
            hi += sign * side;
            hi_size += std::fabs(sign * side);
        }
        cut.index.clear();
        cut.value.clear();
        double activity = 0, norm = 0, largest = 0;
        for (int j : touched_) largest = std::max(largest, std::fabs(out_[j]));
        if (largest == 0 || largest > 1e7) return false;
        for (int j : touched_) {
            const double range = reach(j), v = out_[j];
            const bool tiny = std::fabs(v) < 1e-7 * largest;
            const double lost = 64 * unit * blur_[j] + (tiny ? std::fabs(v) : 0.0);
            if (lost > 0) {
                if (!std::isfinite(range)) return false;
                hi += lost * range;
                hi_size += lost * range;
            }
            if (tiny) continue;
            cut.index.push_back(j);
            cut.value.push_back(v);
            activity += v * x[j];
            norm += v * v;
        }
        if (cut.index.empty()) return false;
        cut.hi = hi + 64 * unit * hi_size;
        cut.violation = (activity - cut.hi) / std::sqrt(norm);
        return true;
    }

    static bool near_upper(const Bounds& b, const std::vector<double>& x, int j) {
        return std::isfinite(b.ub[j]) &&
               (!std::isfinite(b.lb[j]) || b.ub[j] - x[j] < x[j] - b.lb[j]);
    }

public:
    // Cuts from one combination of rows. x is the point to cut off, activity its row values.
    void combine(const Model& p, const Bounds& b, const std::vector<double>& x,
                 const std::vector<double>& activity, const std::vector<int>& which,
                 const std::vector<double>& weight, std::vector<Cut>& out) {
        row_.resize(p.n);
        size_.resize(p.n);
        out_.resize(p.n);
        blur_.resize(p.n);
        seen_.resize(p.n, 0);
        marked_.resize(p.n, 0);
        for (double sign : {1.0, -1.0}) {
            double rhs = 0, size = 0;
            used_.clear();
            slacks_.clear();
            for (std::size_t k = 0; k < which.size(); ++k) {
                const int i = which[k];
                const double y = sign * weight[k];
                const bool high = std::isfinite(p.hi[i]) &&
                                  (!std::isfinite(p.lo[i]) ||
                                   p.hi[i] - activity[i] <= activity[i] - p.lo[i]);
                const double side = high ? p.hi[i] : p.lo[i];
                rhs += y * side;
                size += std::fabs(y * side);
                if (p.lo[i] != p.hi[i]) slacks_.push_back({i, y, high});
                for (int e = p.rows.begin(i); e < p.rows.end(i); ++e) {
                    const int j = p.rows.index[e];
                    if (!seen_[j]) seen_[j] = 1, used_.push_back(j), row_[j] = size_[j] = 0;
                    const double t = y * p.rows.value[e];
                    row_[j] += t;
                    size_[j] += std::fabs(t);
                }
            }
            Cut best, trial;
            for (double scale : {1.0, 2.0, 3.0, 0.5, 5.0, 7.0})
                if (round(p, b, x, rhs, size, scale, trial) && trial.violation > best.violation)
                    best = trial;
            if (best.violation > 1e-4) out.push_back(best);
            for (int j : used_) seen_[j] = 0;
        }
    }
};

}  // namespace eiya
