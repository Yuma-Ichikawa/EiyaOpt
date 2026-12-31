// Cutting planes that stay valid in floating point arithmetic.
//
// Rows are combined with multipliers y, which may come from anywhere. The cut is derived from
// the original rows with these multipliers, and every number that is not known exactly is moved
// in the direction that weakens the cut. The derivation is mixed-integer rounding (Marchand and
// Wolsey, 2001):
//
//     sum_i y_i (A_i x + t_i) = sum_i y_i side_i,   t_i >= 0 the distance to the active side,
//
// then variables are measured from their nearer bound and the coefficients are rounded.
//
// Combinations come from the simplex tableau, which gives Gomory cuts, and from paths of rows
// that eliminate continuous variables one after the other. If a continuous x is limited by a
// row x <= u y with a switch y, adding this row replaces x by u y and its distance. Rounding the
// result gives flow cover cuts, which matter whenever using something has a fixed cost.
#pragma once

#include "model.hpp"

namespace eiya {

class Separator {
    struct Slack { int row; double y; bool high; };
    struct Entry { int row; double y; };
    std::vector<double> row_, size_, out_, blur_;
    std::vector<int> used_, touched_;
    std::vector<char> seen_, marked_, taken_;
    std::vector<Slack> slacks_;
    int original_ = 0;
    std::vector<int> limiter_;  // per continuous variable: the row that ties it to a switch

    void add(int j, double v, double size) {
        if (!marked_[j]) marked_[j] = 1, touched_.push_back(j), out_[j] = blur_[j] = 0;
        out_[j] += v;
        blur_[j] += size;
    }

    static bool near_upper(const Bounds& b, const std::vector<double>& x, int j) {
        return std::isfinite(b.ub[j]) &&
               (!std::isfinite(b.lb[j]) || b.ub[j] - x[j] < x[j] - b.lb[j]);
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
            const bool tiny = std::fabs(a) < 1e-9 || std::fabs(a) <= 4 * wrong;
            if (!std::isfinite(reach(j)) && (wrong > 1e-12 || tiny)) return false;
            const double range = std::isfinite(reach(j)) ? reach(j) : 1e9;
            right += wrong * range;
            if (tiny) { right += std::fabs(a) * range; continue; }
            const double at = near_upper(b, x, j) ? b.ub[j] : b.lb[j];
            if (!std::isfinite(at)) return false;
            right -= a * at;
            size += std::fabs(a * at);
        }
        right += 64 * unit * size;
        const double whole = std::floor(right), f0 = right - whole;
        if (f0 < 0.005 || f0 > 1 - 1e-4) return false;
        const double over = 1 / (1 - f0);
        double hi = whole, hi_size = std::fabs(whole);
        for (int j : used_) {
            const double a = row_[j] * scale;
            if (std::fabs(a) < 1e-9 || std::fabs(a) <= 256 * unit * size_[j] * scale) continue;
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

    // Add y times a row to the combination.
    void collect(const Model& p, const std::vector<double>& activity, int i, double y, double& rhs,
                 double& size) {
        const bool high =
            std::isfinite(p.hi[i]) &&
            (!std::isfinite(p.lo[i]) || p.hi[i] - activity[i] <= activity[i] - p.lo[i]);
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

    // Position of a tight original row that contains x_j and is not part of the path.
    int partner(const Model& p, const std::vector<double>& activity, int j) const {
        int best = -1, length = 400;
        for (int k = p.cols.begin(j); k < p.cols.end(j); ++k) {
            const int i = p.cols.index[k];
            if (i >= original_ || taken_[i] || i == limiter_[j]) continue;
            if (std::min(p.hi[i] - activity[i], activity[i] - p.lo[i]) > 1e-6) continue;
            const int size = p.rows.end(i) - p.rows.begin(i);
            if (size < length) length = size, best = k;
        }
        return best;
    }

    bool gone(int j) const { return std::fabs(row_[j]) <= 1e-11 * size_[j]; }

    // Whether x_j stays closer to the limit set by its switch than to its own bounds.
    bool tied(const Model& p, const Bounds& b, const std::vector<double>& x,
              const std::vector<double>& activity, int j) const {
        const int i = limiter_[j];
        if (i < 0) return false;
        double a = 0;
        for (int e = p.rows.begin(i); e < p.rows.end(i); ++e)
            if (p.rows.index[e] == j) a = std::fabs(p.rows.value[e]);
        const double free = (std::isfinite(p.hi[i]) ? p.hi[i] - activity[i] : activity[i] - p.lo[i]) / a;
        return free < std::min(x[j] - b.lb[j], b.ub[j] - x[j]) + 1e-9;
    }

public:
    void prepare(const Model& p) {
        original_ = p.m;
        row_.resize(p.n);
        size_.resize(p.n);
        out_.resize(p.n);
        blur_.resize(p.n);
        seen_.assign(p.n, 0);
        marked_.assign(p.n, 0);
        limiter_.assign(p.n, -1);
        for (int i = 0; i < p.m; ++i) {
            const int from = p.rows.begin(i);
            if (p.rows.end(i) - from != 2 || p.lo[i] == p.hi[i]) continue;
            for (int side : {0, 1}) {
                const int j = p.rows.index[from + side], y = p.rows.index[from + 1 - side];
                if (!p.integral[j] && p.integral[y] && limiter_[j] < 0) limiter_[j] = i;
            }
        }
    }

    // Try to cut off x with one combination of rows, and with paths that continue it.
    void combine(const Model& p, const Bounds& b, const std::vector<double>& x,
                 const std::vector<double>& activity, const std::vector<int>& which,
                 const std::vector<double>& weight, int depth, std::vector<Cut>& out) {
        taken_.resize(p.m, 0);
        std::vector<Entry> path;
        for (double sign : {1.0, -1.0}) {
            double rhs = 0, size = 0;
            path.clear();
            used_.clear();
            slacks_.clear();
            for (std::size_t k = 0; k < which.size(); ++k) {
                collect(p, activity, which[k], sign * weight[k], rhs, size);
                path.push_back({which[k], 0});
                taken_[which[k]] = 1;
            }
            for (int step = 0; step <= depth; ++step) {
                Cut best;
                attempt(p, b, x, activity, rhs, size, best);
                if (best.violation > 1e-4) {
                    out.push_back(best);
                    break;
                }
                if (step == depth) break;
                // Continue with a row that removes the continuous variable farthest from its
                // bounds. Nothing can be rounded as long as it is there.
                int leave = -1;
                double most = 1e-6;
                for (int j : used_) {
                    if (p.integral[j] || gone(j)) continue;
                    double room = std::min(x[j] - b.lb[j], b.ub[j] - x[j]);
                    if (limiter_[j] >= 0 && tied(p, b, x, activity, j)) room *= 1e-3;
                    if (room > most && partner(p, activity, j) >= 0) most = room, leave = j;
                }
                if (leave < 0) break;
                const int k = partner(p, activity, leave), next = p.cols.index[k];
                const double pivot = p.cols.value[k];
                collect(p, activity, next, -row_[leave] / pivot, rhs, size);
                row_[leave] = 0;  // the remainder is covered by size_
                path.push_back({next, 0});
                taken_[next] = 1;
            }
            for (const Entry& e : path) taken_[e.row] = 0;
            for (int j : used_) seen_[j] = 0;
        }
    }

private:
    void attempt(const Model& p, const Bounds& b, const std::vector<double>& x,
                 const std::vector<double>& activity, double rhs, double size, Cut& best) {
        // Replace continuous variables that rest on the limit of their switch.
        const std::size_t plain_slacks = slacks_.size(), plain_used = used_.size();
        std::vector<std::pair<double, double>> saved;
        std::vector<Entry> ties;
        for (std::size_t k = 0; k < plain_used; ++k) {
            const int j = used_[k];
            if (!p.integral[j] && !gone(j) && limiter_[j] >= 0 && !taken_[limiter_[j]] &&
                x[j] > b.lb[j] + 1e-9 && tied(p, b, x, activity, j))
                ties.push_back({limiter_[j], static_cast<double>(j)});
        }
        if (!ties.empty()) {
            for (std::size_t k = 0; k < plain_used; ++k)
                saved.push_back({row_[used_[k]], size_[used_[k]]});
            double r = rhs, s = size;
            for (const Entry& t : ties) {
                const int j = static_cast<int>(t.y);
                double a = 0;
                for (int e = p.rows.begin(t.row); e < p.rows.end(t.row); ++e)
                    if (p.rows.index[e] == j) a = p.rows.value[e];
                collect(p, activity, t.row, -row_[j] / a, r, s);
                row_[j] = 0;
            }
            scales(p, b, x, r, s, best);
            for (std::size_t k = plain_used; k < used_.size(); ++k) seen_[used_[k]] = 0;
            used_.resize(plain_used);
            slacks_.resize(plain_slacks);
            for (std::size_t k = 0; k < plain_used; ++k)
                row_[used_[k]] = saved[k].first, size_[used_[k]] = saved[k].second;
        }
        scales(p, b, x, rhs, size, best);
    }

    // Divide by different coefficients. The best divisor is usually one of a fractional variable.
    void scales(const Model& p, const Bounds& b, const std::vector<double>& x, double rhs,
                double size, Cut& best) {
        Cut trial;
        double tried[10];
        int count = 0;
        auto attempt_scale = [&](double scale) {
            for (int k = 0; k < count; ++k)
                if (std::fabs(tried[k] - scale) <= 1e-9 * scale) return;
            if (count < 10) tried[count++] = scale;
            if (round(p, b, x, rhs, size, scale, trial) && trial.violation > best.violation)
                best = trial;
        };
        attempt_scale(1.0);
        std::vector<std::pair<double, double>> order;
        for (int j : used_) {
            if (!p.integral[j] || std::fabs(row_[j]) < 1e-7) continue;
            const double inside = std::min(x[j] - b.lb[j], b.ub[j] - x[j]);
            if (inside > 1e-5) order.push_back({-inside * std::fabs(row_[j]), std::fabs(row_[j])});
        }
        std::sort(order.begin(), order.end());
        for (std::size_t k = 0; k < order.size() && count < 8; ++k) attempt_scale(1 / order[k].second);
        if (count == 1) attempt_scale(0.5), attempt_scale(3.0);
        if (best.violation > 1e-4)
            for (double factor : {0.5, 0.25}) attempt_scale(tried[0] * factor);
    }
};

}  // namespace eiya
