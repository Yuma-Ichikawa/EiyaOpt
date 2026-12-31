// Tighten variable bounds with single rows. Margins cover the rounding of the activities, so a
// value is excluded only if it is infeasible beyond doubt.
#pragma once

#include "model.hpp"

namespace eiya {

struct Change {
    int var;
    double lb, ub;
};

class Propagator {
    std::vector<int> queue_;
    std::vector<char> waiting_;

    void enqueue(const Model& p, int j) {
        for (int k = p.cols.begin(j); k < p.cols.end(j); ++k) {
            const int i = p.cols.index[k];
            if (!waiting_[i]) waiting_[i] = 1, queue_.push_back(i);
        }
    }

public:
    std::vector<int> changed;  // variables tightened by the last call, possibly repeated

    void start(const Model& p) {
        waiting_.assign(p.m, 0);
        queue_.clear();
    }
    void touch(const Model& p, int j) { enqueue(p, j); }
    void touch_all(const Model& p) {
        for (int i = 0; i < p.m; ++i)
            if (!waiting_[i]) waiting_[i] = 1, queue_.push_back(i);
    }

    // False if some row cannot be satisfied within the bounds.
    bool run(const Model& p, Bounds& b, int budget) {
        changed.clear();
        bool good = true;
        std::size_t head = 0;
        for (; head < queue_.size(); ++head) {
            const int i = queue_[head];
            waiting_[i] = 0;
            if (!good || budget <= 0) continue;
            budget -= p.rows.end(i) - p.rows.begin(i);
            good = row(p, i, b);
        }
        queue_.clear();
        return good;
    }

private:
    bool row(const Model& p, int i, Bounds& b) {
        const int from = p.rows.begin(i), to = p.rows.end(i);
        double low = 0, high = 0, size = 0, widest = 0;
        int low_open = 0, high_open = 0;
        const int* const at = p.rows.index.data();
        const double *const what = p.rows.value.data(), *const lb = b.lb.data(), *const ub = b.ub.data();
        for (int k = from; k < to; ++k) {
            const double a = what[k], u = a * lb[at[k]], v = a * ub[at[k]];
            const double x = std::min(u, v), y = std::max(u, v);
            low += x;
            high += y;
            size += std::fabs(x) + std::fabs(y);
            widest = std::max(widest, y - x);
        }
        if (!std::isfinite(size)) {
            low = high = size = 0;
            for (int k = from; k < to; ++k) {
                const int j = at[k];
                const double a = what[k];
                const double x = a > 0 ? lb[j] : ub[j], y = a > 0 ? ub[j] : lb[j];
                if (std::isfinite(x)) low += a * x, size += std::fabs(a * x); else ++low_open;
                if (std::isfinite(y)) high += a * y, size += std::fabs(a * y); else ++high_open;
            }
        } else if (low + widest <= p.hi[i] && high - widest >= p.lo[i]) {
            return true;  // every variable can still use its whole range
        }
        const double margin = 1e-9 * (1 + size);
        if (low_open == 0 && low > p.hi[i] + margin + 1e-9 * std::fabs(p.hi[i])) return false;
        if (high_open == 0 && high < p.lo[i] - margin - 1e-9 * std::fabs(p.lo[i])) return false;
        const bool use_high = std::isfinite(p.hi[i]) && low_open <= 1;
        const bool use_low = std::isfinite(p.lo[i]) && high_open <= 1;
        if (!use_high && !use_low) return true;
        for (int k = from; k < to; ++k) {
            const int j = p.rows.index[k];
            const double a = p.rows.value[k];
            if (b.lb[j] == b.ub[j]) continue;
            for (int side = 0; side < 2; ++side) {
                if (side ? !use_low : !use_high) continue;
                // side 0: a x <= hi - (least activity of the rest), side 1: the mirror image
                const double own = (a > 0) == (side == 0) ? b.lb[j] : b.ub[j];
                const int open = side ? high_open : low_open;
                double rest = side ? high : low;
                if (std::isfinite(own)) {
                    if (open) continue;
                    rest -= a * own;
                }
                const double limit = ((side ? p.lo[i] : p.hi[i]) - rest) / a;
                const double slack = (margin + 1e-12 * std::fabs(limit)) / std::fabs(a);
                if ((a > 0) == (side == 0)) {
                    double u = limit + slack;
                    if (p.integral[j]) u = std::floor(u + 1e-7);
                    const double least = p.integral[j] ? 0.5 : 1e-3 * std::max(1.0, std::fabs(u));
                    if (u < b.ub[j] - least || (!std::isfinite(b.ub[j]) && std::fabs(u) < 1e8)) {
                        if (u < b.lb[j] - 1e-7 * (1 + std::fabs(u))) return false;
                        b.ub[j] = std::max(u, b.lb[j]);
                        changed.push_back(j);
                        enqueue(p, j);
                    }
                } else {
                    double l = limit - slack;
                    if (p.integral[j]) l = std::ceil(l - 1e-7);
                    const double least = p.integral[j] ? 0.5 : 1e-3 * std::max(1.0, std::fabs(l));
                    if (l > b.lb[j] + least || (!std::isfinite(b.lb[j]) && std::fabs(l) < 1e8)) {
                        if (l > b.ub[j] + 1e-7 * (1 + std::fabs(l))) return false;
                        b.lb[j] = std::min(l, b.ub[j]);
                        changed.push_back(j);
                        enqueue(p, j);
                    }
                }
            }
        }
        return true;
    }
};

}  // namespace eiya
