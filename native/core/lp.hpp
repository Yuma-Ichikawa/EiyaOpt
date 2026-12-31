// Bounded dual simplex method with an explicit inverse of the basis.
//
// Rows are A x + s = 0 with one logical variable s per row, so the first basis is the identity.
// The search tree changes bounds only, which keeps every basis dual feasible: a child starts from
// the last basis of its parent and usually needs a handful of pivots. For the few hundred rows
// this solver aims at, updating a dense inverse is faster than keeping a factorization, and it
// gives exact steepest edge weights at no extra cost.
#pragma once

#include <random>

#include "model.hpp"

namespace eiya {

enum class LpStatus { optimal, infeasible, cutoff, limit, trouble };
enum : signed char { at_lower = 0, at_upper = 1, basic = 2, at_zero = 3 };

class DualSimplex {
    const Model* p_ = nullptr;
    int n_ = 0, m_ = 0;
    std::vector<double> inverse_;  // m x m by columns
    std::vector<double> cost_, reduced_, x_, lower_, upper_, weight_;
    std::vector<int> head_, where_;
    std::vector<signed char> status_;
    std::vector<double> alpha_, column_, row_, tau_, change_, prices_, ray_;
    std::vector<int> touched_, candidates_;
    std::vector<char> marked_;
    std::mt19937_64 random_{1};
    int updates_ = 0;
    bool perturbed_ = false;

    double* column(int k) { return inverse_.data() + static_cast<std::size_t>(k) * m_; }
    const double* column(int k) const {
        return inverse_.data() + static_cast<std::size_t>(k) * m_;
    }
    // y += a x
    void add(double a, const double* x, double* y) const {
        for (int i = 0; i < m_; ++i) y[i] += a * x[i];
    }

public:
    static constexpr double primal_tolerance = 1e-9, dual_tolerance = 1e-9;
    long iterations = 0;

    int rows() const { return m_; }
    double value(int j) const { return x_[j]; }
    double lower(int j) const { return lower_[j]; }
    double upper(int j) const { return upper_[j]; }
    double reduced(int j) const { return reduced_[j]; }
    bool is_basic(int j) const { return status_[j] == basic; }
    int head(int r) const { return head_[r]; }
    // Row r of the inverse. The pointer is valid until the next call.
    const double* inverse_row(int r) {
        for (int k = 0; k < m_; ++k) row_[k] = column(k)[r];
        return row_.data();
    }
    const std::vector<signed char>& status() const { return status_; }
    const std::vector<double>& ray() const { return ray_; }

    void load(const Model& p) {
        p_ = &p;
        n_ = p.n;
        m_ = p.m;
        const int all = n_ + m_;
        cost_.assign(all, 0.0);
        std::copy(p.cost.begin(), p.cost.end(), cost_.begin());
        reduced_ = cost_;
        lower_.resize(all);
        upper_.resize(all);
        for (int j = 0; j < n_; ++j) lower_[j] = p.lb[j], upper_[j] = p.ub[j];
        for (int i = 0; i < m_; ++i) lower_[n_ + i] = -p.hi[i], upper_[n_ + i] = -p.lo[i];
        x_.assign(all, 0.0);
        alpha_.assign(all, 0.0);
        marked_.assign(all, 0);
        column_.assign(m_, 0.0);
        row_.assign(m_, 0.0);
        tau_.assign(m_, 0.0);
        change_.assign(m_, 0.0);
        prices_.assign(m_, 0.0);
        ray_.assign(m_, 0.0);
        weight_.assign(m_, 1.0);
        slack_basis();
    }

    void slack_basis() {
        inverse_.assign(static_cast<std::size_t>(m_) * m_, 0.0);
        head_.resize(m_);
        where_.assign(n_ + m_, -1);
        status_.assign(n_ + m_, at_lower);
        for (int i = 0; i < m_; ++i) {
            column(i)[i] = 1.0;
            weight_[i] = 1.0;
            head_[i] = n_ + i;
            where_[n_ + i] = i;
            status_[n_ + i] = basic;
        }
        restore_costs();
        updates_ = 0;
    }

    // Take over a basis from another node. False if its columns are dependent.
    bool install(const std::vector<signed char>& status) {
        if (exchange(status)) return true;
        status_ = status;
        status_.resize(n_ + m_, basic);  // rows that were added later
        return refactor();
    }

    // Build the inverse again, for a second opinion.
    bool renew() { return refactor(); }

    void set_bounds(int j, double low, double high) { lower_[j] = low, upper_[j] = high; }

    // Whether every reduced cost has a finite bound to rest on. Needed once, at the root.
    bool dual_feasible() const {
        for (int j = 0; j < n_ + m_; ++j) {
            if (status_[j] == basic) continue;
            if (reduced_[j] > dual_tolerance && !std::isfinite(lower_[j])) return false;
            if (reduced_[j] < -dual_tolerance && !std::isfinite(upper_[j])) return false;
        }
        return true;
    }

    double objective() const {
        double v = 0;
        for (int j = 0; j < n_; ++j) v += p_->cost[j] * x_[j];
        return v;
    }

    // Row prices for the true costs, in the sign convention of Rigor.
    const std::vector<double>& prices() {
        if (perturbed_) {
            multiply_costs(p_->cost, prices_);
        } else {
            // The reduced cost of the logical variable of a row is minus the price of the row.
            for (int i = 0; i < m_; ++i) prices_[i] = -reduced_[n_ + i];
        }
        return prices_;
    }

    LpStatus solve(double cutoff, long most, const std::atomic<bool>& stop) {
        if (perturbed_) restore_costs();
        place_nonbasic();
        compute_primal();
        int stalled = 0, repairs = 0;
        bool polished = false;
        for (long step = 0;; ++step) {
            if (step >= most || (step % 64 == 63 && stop.load(std::memory_order_relaxed)))
                return LpStatus::limit;
            if (updates_ >= limit() && !repair(repairs)) return LpStatus::trouble;
            const int r = leaving();
            if (r < 0) {
                if (polished) return LpStatus::optimal;
                // Correct the basic variables by what is left of the rows. This brings the
                // point to the accuracy of double precision, whatever the inverse has lost.
                const double before = refine();
                if (before > 1e-6 && updates_) {
                    if (!repair(repairs)) return LpStatus::trouble;
                    continue;
                }
                polished = true;
                continue;
            }
            polished = false;
            const int out = head_[r];
            const bool above = x_[out] > upper_[out];
            const double excess = above ? x_[out] - upper_[out] : lower_[out] - x_[out];
            const double sign = above ? 1.0 : -1.0;
            price_row(r);
            const int in = entering(sign, excess);
            if (in < 0) {
                // No column can repair this row: its multipliers prove infeasibility.
                for (int i = 0; i < m_; ++i) ray_[i] = sign * row_[i];
                clear_row();
                return LpStatus::infeasible;
            }
            ftran(in);
            const double pivot = column_[r];
            if (std::fabs(pivot - alpha_[in]) > 1e-7 * (1 + std::fabs(pivot)) ||
                std::fabs(pivot) < 1e-9) {
                clear_row();
                if (!updates_ && ++repairs > 3) return LpStatus::trouble;
                if (!repair(repairs)) return LpStatus::trouble;
                continue;
            }
            const double dual = reduced_[in] / alpha_[in];
            flip();
            for (int j : touched_)
                if (status_[j] != basic) reduced_[j] -= dual * alpha_[j];
            reduced_[out] = -dual;
            reduced_[in] = 0;
            const double bound = above ? upper_[out] : lower_[out];
            const double move = (x_[out] - bound) / pivot;
            for (int i = 0; i < m_; ++i)
                if (column_[i] != 0) x_[head_[i]] -= move * column_[i];
            x_[in] += move;
            x_[out] = bound;
            status_[out] = above ? at_upper : at_lower;
            status_[in] = basic;
            head_[r] = in;
            where_[in] = r;
            where_[out] = -1;
            clear_row();
            update(r, pivot);
            ++iterations;
            if (std::fabs(dual) < 1e-12) {
                if (++stalled > 60 && !perturbed_) perturb(), stalled = 0;
            } else {
                stalled = 0;
            }
            if (std::isfinite(cutoff) && step % 8 == 7 && !perturbed_ && objective() > cutoff)
                return LpStatus::cutoff;
        }
    }

    // Coefficients of the nonbasic variables in the row of a basic one: x_B + sum a_j x_j = 0.
    // The result is sparse. Call forget() when done.
    const std::vector<int>& tableau(int r, const double** values) {
        price_row(r);
        *values = alpha_.data();
        return touched_;
    }
    void forget() { clear_row(); }

    void restore_costs() {
        std::fill(cost_.begin(), cost_.end(), 0.0);
        std::copy(p_->cost.begin(), p_->cost.end(), cost_.begin());
        perturbed_ = false;
        compute_reduced();
    }

private:
    // Reach a similar basis by a few exchanges instead of building its inverse again.
    bool exchange(const std::vector<signed char>& status) {
        if (static_cast<int>(status.size()) != n_ + m_) return false;
        std::vector<int> enter;
        int structural = 0;
        for (int j = 0; j < n_ + m_; ++j) {
            if (status[j] != basic) continue;
            structural += j < n_;
            if (where_[j] < 0) enter.push_back(j);
        }
        if (updates_ + static_cast<int>(enter.size()) >= limit() ||
            3 * static_cast<int>(enter.size()) > structural)
            return false;
        std::vector<char> leaves(m_);
        for (int r = 0; r < m_; ++r) leaves[r] = status[head_[r]] != basic;
        for (int j : enter) {
            ftran(j);
            int r = -1;
            for (int i = 0; i < m_; ++i)
                if (leaves[i] && (r < 0 || std::fabs(column_[i]) > std::fabs(column_[r]))) r = i;
            if (r < 0 || std::fabs(column_[r]) < 1e-5) return false;
            leaves[r] = 0;
            where_[head_[r]] = -1;
            head_[r] = j;
            where_[j] = r;
            inverse_row(r);
            update(r, column_[r]);
        }
        status_ = status;
        compute_reduced();
        return true;
    }

    // Pivots between two factorizations. Large bases take longer to rebuild.
    int limit() const { return std::max(120, m_ / 2); }

    bool repair(int& repairs) {
        if (++repairs > 40 || !refactor()) return false;
        place_nonbasic();
        compute_primal();
        return true;
    }

    void place_nonbasic() {
        for (int j = 0; j < n_ + m_; ++j) {
            if (status_[j] == basic) continue;
            const bool low = std::isfinite(lower_[j]), high = std::isfinite(upper_[j]);
            if (reduced_[j] > dual_tolerance && low) status_[j] = at_lower;
            else if (reduced_[j] < -dual_tolerance && high) status_[j] = at_upper;
            else if (status_[j] == at_lower && !low) status_[j] = high ? at_upper : at_zero;
            else if (status_[j] == at_upper && !high) status_[j] = low ? at_lower : at_zero;
            else if (status_[j] == at_zero && (low || high)) status_[j] = low ? at_lower : at_upper;
            x_[j] = status_[j] == at_lower ? lower_[j] : status_[j] == at_upper ? upper_[j] : 0.0;
        }
    }

    void compute_primal() {
        std::fill(change_.begin(), change_.end(), 0.0);
        for (int j = 0; j < n_; ++j)
            if (status_[j] != basic && x_[j] != 0)
                for (int k = p_->cols.begin(j); k < p_->cols.end(j); ++k)
                    change_[p_->cols.index[k]] += p_->cols.value[k] * x_[j];
        for (int i = 0; i < m_; ++i)
            if (status_[n_ + i] != basic) change_[i] += x_[n_ + i];
        solve_change();
        for (int r = 0; r < m_; ++r) x_[head_[r]] = -tau_[r];
    }

    // tau = inverse * change, and change is cleared.
    void solve_change() {
        std::fill(tau_.begin(), tau_.end(), 0.0);
        for (int k = 0; k < m_; ++k)
            if (change_[k] != 0) add(change_[k], column(k), tau_.data()), change_[k] = 0;
    }

    // Prices y with y A_B = cost_B.
    void multiply_costs(const std::vector<double>& cost, std::vector<double>& y) {
        std::vector<int> at;
        for (int r = 0; r < m_; ++r)
            if (head_[r] < n_ && cost[head_[r]] != 0) at.push_back(r);
        for (int k = 0; k < m_; ++k) {
            const double* c = column(k);
            double v = 0;
            for (int r : at) v += cost[head_[r]] * c[r];
            y[k] = v;
        }
    }

    void compute_reduced() {
        std::vector<double> y(m_, 0.0);
        multiply_costs(cost_, y);
        for (int j = 0; j < n_; ++j) {
            double d = cost_[j];
            for (int k = p_->cols.begin(j); k < p_->cols.end(j); ++k)
                d -= y[p_->cols.index[k]] * p_->cols.value[k];
            reduced_[j] = status_[j] == basic ? 0.0 : d;
        }
        for (int i = 0; i < m_; ++i)
            reduced_[n_ + i] = status_[n_ + i] == basic ? 0.0 : cost_[n_ + i] - y[i];
    }

    // One step of iterative refinement. Returns the largest relative error it found.
    double refine() {
        double worst = 0;
        for (int i = 0; i < m_; ++i) {
            double s = x_[n_ + i], size = std::fabs(s);
            for (int k = p_->rows.begin(i); k < p_->rows.end(i); ++k) {
                const double t = p_->rows.value[k] * x_[p_->rows.index[k]];
                s += t;
                size = std::max(size, std::fabs(t));
            }
            change_[i] = s;
            worst = std::max(worst, std::fabs(s) / (1 + size));
        }
        solve_change();
        for (int r = 0; r < m_; ++r) x_[head_[r]] -= tau_[r];
        return worst;
    }

    int leaving() const {
        int best = -1;
        double most = 0;
        for (int r = 0; r < m_; ++r) {
            const int j = head_[r];
            const double v = x_[j];
            const double gap = std::max(lower_[j] - v, v - upper_[j]);
            if (gap <= 1e-12) continue;
            // A fixed integer must leave the basis: an error of 1e-9 in a switch counts a
            // thousandfold in a row that multiplies it by a capacity.
            const bool fixed = j < n_ && lower_[j] == upper_[j] && p_->integral[j];
            if (!fixed && gap <= primal_tolerance * (1 + 1e-3 * std::fabs(v))) continue;
            const double score = gap * gap / weight_[r];
            if (score > most) most = score, best = r;
        }
        return best;
    }

    void price_row(int r) {
        const double* rho = inverse_row(r);
        touched_.clear();
        const Sparse& rows = p_->rows;
        long work = 0;
        for (int i = 0; i < m_; ++i)
            if (std::fabs(rho[i]) >= 1e-14) work += rows.end(i) - rows.begin(i);
        if (work > 2 * n_) {
            // Most columns are hit anyway: add without asking, then collect.
            const int* const at = rows.index.data();
            const double* const what = rows.value.data();
            double* const alpha = alpha_.data();
            for (int i = 0; i < m_; ++i) {
                const double y = rho[i];
                if (std::fabs(y) < 1e-14) continue;
                alpha[n_ + i] = y;
                for (int k = rows.begin(i), end = rows.end(i); k < end; ++k) alpha[at[k]] += y * what[k];
            }
            for (int j = 0; j < n_ + m_; ++j) {
                if (alpha[j] == 0) continue;
                if (status_[j] == basic) alpha[j] = 0;
                else marked_[j] = 1, touched_.push_back(j);
            }
            return;
        }
        for (int i = 0; i < m_; ++i) {
            const double y = rho[i];
            if (std::fabs(y) < 1e-14) continue;
            if (status_[n_ + i] != basic) {
                alpha_[n_ + i] = y;
                marked_[n_ + i] = 1;
                touched_.push_back(n_ + i);
            }
            for (int k = p_->rows.begin(i); k < p_->rows.end(i); ++k) {
                const int j = p_->rows.index[k];
                if (status_[j] == basic) continue;
                if (!marked_[j]) marked_[j] = 1, touched_.push_back(j);
                alpha_[j] += y * p_->rows.value[k];
            }
        }
    }
    void clear_row() {
        for (int j : touched_) alpha_[j] = 0, marked_[j] = 0;
        touched_.clear();
    }

    // Long-step ratio test. A boxed variable whose reduced cost changes sign may jump to its
    // other bound, as long as the row stays infeasible. The jumps end up in flips_.
    std::vector<int> flips_;
    int entering(double sign, double excess) {
        flips_.clear();
        candidates_.clear();
        for (int j : touched_) {
            if (lower_[j] == upper_[j]) continue;
            const double a = sign * alpha_[j];
            const bool good = status_[j] == at_zero ? std::fabs(a) > 1e-9
                              : status_[j] == at_lower ? a > 1e-9
                                                       : a < -1e-9;
            if (good) candidates_.push_back(j);
        }
        double slope = excess;
        while (!candidates_.empty()) {
            double farthest = inf;
            for (int j : candidates_) {
                const double a = std::fabs(alpha_[j]);
                farthest = std::min(farthest, (std::fabs(reduced_[j]) + dual_tolerance) / a);
            }
            int best = -1;
            double size = 0, drop = 0;
            std::size_t kept = 0;
            const std::size_t before = flips_.size();
            for (int j : candidates_) {
                const double a = std::fabs(alpha_[j]);
                if (std::fabs(reduced_[j]) / a <= farthest) {
                    drop += a * (upper_[j] - lower_[j]);
                    if (a > size) size = a, best = j;
                    flips_.push_back(j);
                } else {
                    candidates_[kept++] = j;
                }
            }
            if (kept == 0 && slope - drop > 1e-9 * (1 + excess)) {
                flips_.clear();  // even with every variable at its better bound the row fails
                return -1;
            }
            if (kept == 0 || !(slope - drop > 0)) {
                flips_.resize(before);
                if (size < 1e-7 && before > 0) {
                    // A tiny pivot is dangerous. Step back to the last jump instead.
                    const int j = flips_.back();
                    flips_.pop_back();
                    return j;
                }
                return best;
            }
            slope -= drop;
            candidates_.resize(kept);
        }
        return -1;
    }

    void flip() {
        if (flips_.empty()) return;
        for (int j : flips_) {
            const double to = status_[j] == at_lower ? upper_[j] : lower_[j];
            const double move = to - x_[j];
            status_[j] = status_[j] == at_lower ? at_upper : at_lower;
            x_[j] = to;
            if (j >= n_) {
                change_[j - n_] += move;
            } else {
                for (int k = p_->cols.begin(j); k < p_->cols.end(j); ++k)
                    change_[p_->cols.index[k]] += p_->cols.value[k] * move;
            }
        }
        solve_change();
        for (int r = 0; r < m_; ++r) x_[head_[r]] -= tau_[r];
        flips_.clear();
    }

    void ftran(int j) {
        if (j >= n_) {
            std::copy(column(j - n_), column(j - n_) + m_, column_.begin());
            return;
        }
        std::fill(column_.begin(), column_.end(), 0.0);
        for (int k = p_->cols.begin(j); k < p_->cols.end(j); ++k)
            add(p_->cols.value[k], column(p_->cols.index[k]), column_.data());
        for (int i = 0; i < m_; ++i)
            if (std::fabs(column_[i]) < 1e-14) column_[i] = 0;
    }

    // Replace the basic variable of row r. row_ holds that row of the inverse, column_ the
    // entering column.
    void update(int r, double pivot, bool weights = true) {
        const double scale = 1 / pivot;
        double size = 0;
        if (weights) std::fill(tau_.begin(), tau_.end(), 0.0);
        double* const tau = tau_.data();
        const double* const enter = column_.data();
        for (int k = 0; k < m_; ++k) {
            const double y = row_[k], f = y * scale;
            if (y == 0) continue;
            double* const c = column(k);
            if (weights) {
                // One pass over the inverse serves the weights and the pivot itself.
                size += y * y;
                for (int i = 0; i < m_; ++i) {
                    tau[i] += y * c[i];
                    c[i] -= f * enter[i];
                }
            } else {
                add(-f, enter, c);
            }
            c[r] = f;
        }
        if (weights) {
            // Exact steepest edge weights (Forrest and Goldfarb, 1992).
            for (int i = 0; i < m_; ++i) {
                const double f = enter[i] * scale;
                weight_[i] = std::max(weight_[i] - f * (2 * tau[i] - f * size), 1e-4 + f * f * size * 1e-3);
            }
            weight_[r] = std::max(1e-6, size * scale * scale);
        }
        ++updates_;
    }

    bool refactor() {
        std::vector<int> wanted;
        for (int j = 0; j < n_; ++j)
            if (status_[j] == basic) wanted.push_back(j);
        std::sort(wanted.begin(), wanted.end(), [&](int a, int b) {
            return p_->cols.end(a) - p_->cols.begin(a) < p_->cols.end(b) - p_->cols.begin(b);
        });
        std::fill(inverse_.begin(), inverse_.end(), 0.0);
        std::fill(where_.begin(), where_.end(), -1);
        std::vector<char> open(m_, 0);
        for (int i = 0; i < m_; ++i) {
            column(i)[i] = 1.0;
            head_[i] = n_ + i;
            open[i] = status_[n_ + i] != basic;
        }
        for (int j : wanted) {
            ftran(j);
            int r = -1;
            for (int i = 0; i < m_; ++i)
                if (open[i] && (r < 0 || std::fabs(column_[i]) > std::fabs(column_[r]))) r = i;
            if (r < 0 || std::fabs(column_[r]) < 1e-8) {
                status_[j] = std::isfinite(lower_[j]) ? at_lower
                             : std::isfinite(upper_[j]) ? at_upper : at_zero;
                continue;
            }
            open[r] = 0;
            head_[r] = j;
            inverse_row(r);
            update(r, column_[r], false);
        }
        for (int i = 0; i < m_; ++i) {
            if (open[i]) status_[n_ + i] = basic;  // a dependent column was replaced
            where_[head_[i]] = i;
        }
        std::fill(weight_.begin(), weight_.end(), 0.0);
        for (int k = 0; k < m_; ++k) {
            const double* c = column(k);
            for (int i = 0; i < m_; ++i) weight_[i] += c[i] * c[i];
        }
        updates_ = 0;
        compute_reduced();
        return true;
    }

    // Small random costs break ties when many pivots make no progress. Bounds stay valid, since
    // Rigor uses the true costs.
    void perturb() {
        perturbed_ = true;
        std::uniform_real_distribution<double> draw(0.5, 1.0);
        for (int j = 0; j < n_; ++j) {
            if (status_[j] == basic || lower_[j] == upper_[j]) continue;
            const double size = draw(random_) * 1e-6 * (1 + std::fabs(cost_[j]));
            const double shift = status_[j] == at_upper ? -size : size;
            cost_[j] += shift;
            reduced_[j] += shift;
        }
    }
};

}  // namespace eiya
