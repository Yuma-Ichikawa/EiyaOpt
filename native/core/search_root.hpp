// What happens before the first division: a bounded box, a basis to start from, and cuts.
#pragma once

#include "search_worker.hpp"

namespace eiya {

// Bounds, the first relaxation and rounds of cuts. False if nothing is left to search.
inline bool Search::prepare(Worker& w) {
    Model& p = model;
    root_.lb = p.lb;
    root_.ub = p.ub;
    for (int j = 0; j < p.n; ++j)
        if (p.integral[j]) root_.lb[j] = std::ceil(p.lb[j]), root_.ub[j] = std::floor(p.ub[j]);
    w.spread.start(p);
    w.spread.touch_all(p);
    if (!w.spread.run(p, root_, 200 * static_cast<int>(p.rows.index.size()) + 100000)) return false;
    p.lb = root_.lb;
    p.ub = root_.ub;
    find_anchor();
    w.load();
    if (!w.lp.dual_feasible() && !enter(w)) {
        unsuitable = true;
        return false;
    }
    separate(w);
    return !hopeless(bound.load());
}

// Without a bound in the direction of its cost, a variable has no place to rest. Put it into a
// large box for the first relaxation. If the optimum lies inside, the box was never needed.
inline bool Search::enter(Worker& w) {
    const Model& p = model;
    for (double box : {1e4, 1e7}) {
        for (int j = 0; j < p.n; ++j) {
            const double low = std::isfinite(root_.lb[j]) ? root_.lb[j] : -box;
            const double high = std::isfinite(root_.ub[j]) ? root_.ub[j] : box;
            w.lp.set_bounds(j, std::min(low, high), std::max(low, high));
        }
        w.lp.slack_basis();
        if (w.lp.solve(inf, 200000, stop) != LpStatus::optimal) return false;
        bool inside = true;
        for (int j = 0; j < p.n; ++j) {
            inside &= std::isfinite(root_.lb[j]) || w.lp.value(j) > -0.99 * box;
            inside &= std::isfinite(root_.ub[j]) || w.lp.value(j) < 0.99 * box;
        }
        if (inside) return true;
    }
    return false;
}

// Row prices whose reduced costs are as far from zero as possible for unbounded variables:
// maximize t, subject to cost_j - y A_j >= t (or <= -t) and the signs that open rows demand.
inline void Search::find_anchor() {
    const Model& p = model;
    std::vector<int> open;
    for (int j = 0; j < p.n; ++j)
        if (!std::isfinite(p.lb[j]) || !std::isfinite(p.ub[j])) open.push_back(j);
    if (open.empty() || open.size() > 1200) return;
    Model q;
    q.n = p.m + 1;
    q.cost.assign(q.n, 0.0);
    q.cost[p.m] = -1;
    double reach = 1;
    for (double c : p.cost) reach = std::max(reach, std::fabs(c));
    for (int i = 0; i < p.m; ++i) {
        q.lb.push_back(std::isfinite(p.hi[i]) ? -reach : 0.0);
        q.ub.push_back(std::isfinite(p.lo[i]) ? reach : 0.0);
    }
    q.lb.push_back(0.0);
    q.ub.push_back(1.0);
    q.integral.assign(q.n, 0);
    std::vector<int> at;
    std::vector<double> what;
    for (int j : open) {
        if (!std::isfinite(p.lb[j]) && !std::isfinite(p.ub[j])) return;  // free on both sides
        at.assign(p.cols.index.begin() + p.cols.begin(j), p.cols.index.begin() + p.cols.end(j));
        what.assign(p.cols.value.begin() + p.cols.begin(j), p.cols.value.begin() + p.cols.end(j));
        at.push_back(p.m);
        const bool above = !std::isfinite(p.ub[j]);
        what.push_back(above ? 1.0 : -1.0);
        if (above) q.add_row(at, what, -inf, p.cost[j]);
        else q.add_row(at, what, p.cost[j], inf);
    }
    q.finish();
    DualSimplex lp;
    lp.load(q);
    if (lp.solve(inf, 20000, stop) != LpStatus::optimal || lp.value(p.m) < 1e-7) return;
    anchor_.resize(p.m);
    for (int i = 0; i < p.m; ++i) anchor_[i] = lp.value(i);
}

// The deepest cuts that point in different directions. Cuts must be sorted by depth.
inline std::vector<const Cut*> varied(const std::vector<Cut>& cuts, std::size_t most, int n) {
    std::vector<const Cut*> chosen;
    std::vector<double> size, product;
    std::vector<std::vector<std::pair<int, double>>> holders(n);  // chosen cuts by variable
    std::vector<int> met;
    for (const Cut& c : cuts) {
        if (chosen.size() >= most) break;
        double own = 0;
        met.clear();
        for (std::size_t k = 0; k < c.index.size(); ++k) {
            own += c.value[k] * c.value[k];
            for (auto [other, v] : holders[c.index[k]]) {
                if (product[other] == 0) met.push_back(other);
                product[other] += v * c.value[k];
            }
        }
        bool similar = false;
        for (int other : met) {
            similar |= product[other] > 0.9 * std::sqrt(own * size[other]);
            product[other] = 0;
        }
        if (similar) continue;
        const int me = static_cast<int>(chosen.size());
        for (std::size_t k = 0; k < c.index.size(); ++k) holders[c.index[k]].push_back({me, c.value[k]});
        chosen.push_back(&c);
        size.push_back(own);
        product.push_back(0);
    }
    return chosen;
}

inline void Search::separate(Worker& w) {
    Model& p = model;
    const int original = p.m;
    // Small models keep a dense inverse, so their number of rows is limited. Larger ones need many
    // cuts at a time. Cuts that are not in use leave.
    const bool wide = original > DualSimplex::dense_rows;
    const int most = original + (wide ? 2 * original : std::max(100, original));
    Separator separator;
    separator.prepare(p);
    std::vector<double> x(p.n), activity;
    std::vector<int> unused;  // per cut: rounds in which it was slack
    double last = -inf, first = -inf;
    int stalled = 0;
    for (int round = 0; round < 200 && !late(); ++round) {
        w.now = root_;
        w.apply();
        const LpStatus status = w.lp.solve(inf, 200000, stop);
        if (status == LpStatus::infeasible) {
            if (w.certainly_infeasible()) bound = inf;
            return;
        }
        if (status != LpStatus::optimal) return;
        const double lower = w.certified();
        if (lower > bound.load()) bound = std::min(lower, best.load());
        ++rounds;
        w.find_fractional();
        if (w.fractional.empty()) {
            w.try_point();
            return;
        }
        if (hopeless(lower)) return;
        if (w.fix(lower)) root_ = w.now;
        if (round == 0) first = lower;
        // Go on while a round closes a visible part of what all rounds have gained so far.
        const double progress = std::max(1e-6 * (1 + std::fabs(lower)), 0.002 * (lower - first));
        stalled = lower > last + progress ? 0 : stalled + 1;
        last = std::max(last, lower);
        const bool finish = stalled > 6 || seconds_since(began_) > 0.15 * options.seconds;

        for (int j = 0; j < p.n; ++j) x[j] = w.lp.value(j);
        activity.assign(p.m, 0.0);
        for (int i = 0; i < p.m; ++i)
            for (int k = p.rows.begin(i); k < p.rows.end(i); ++k)
                activity[i] += p.rows.value[k] * x[p.rows.index[k]];
        std::vector<Cut> all;
        for (Cut& c : p.pool) {
            double value = 0, norm = 0;
            for (std::size_t k = 0; k < c.index.size(); ++k)
                value += c.value[k] * x[c.index[k]], norm += c.value[k] * c.value[k];
            c.violation = (value - c.hi) / std::sqrt(norm);
            if (c.violation > 1e-6) all.push_back(c);
        }
        const bool given = all.size() > 5;
        if (!finish && !given) {
            std::vector<int> which;
            std::vector<double> weight(1, 1.0);
            for (int i = 0; i < original && !late(); ++i) {
                // Rows with slack rarely give a violated cut.
                if (std::min(p.hi[i] - activity[i], activity[i] - p.lo[i]) > 1e-6) continue;
                which.assign(1, i);
                separator.combine(p, root_, x, activity, which, weight, 5, all);
            }
            for (int r = 0; r < p.m && !late(); ++r) {
                const int j = w.lp.head(r);
                if (j >= p.n || !p.integral[j]) continue;
                const double f = x[j] - std::floor(x[j]);
                if (f < 0.01 || f > 0.99) continue;
                const double* row = w.lp.inverse_row(r);
                which.clear();
                weight.clear();
                for (int i = 0; i < p.m; ++i)
                    if (std::fabs(row[i]) > 1e-9) which.push_back(i), weight.push_back(row[i]);
                separator.combine(p, root_, x, activity, which, weight, 0, all);
            }
        }
        std::sort(all.begin(), all.end(),
                  [](const Cut& a, const Cut& b) { return a.violation > b.violation; });
        // Take deep cuts that point in different directions.
        const std::size_t batch = given ? 200 : wide ? 80 : std::max(20, original / 3);
        const std::vector<const Cut*> chosen = varied(all, batch, p.n);
        const bool last_round = finish || chosen.empty();
        // Rebuild the model: the original rows, the cuts in use, and the new ones.
        std::vector<signed char> basis = w.lp.status();
        std::vector<signed char> kept(basis.begin(), basis.begin() + p.n + original);
        Sparse rows;
        std::vector<double> lo(p.lo.begin(), p.lo.begin() + original);
        std::vector<double> hi(p.hi.begin(), p.hi.begin() + original);
        rows.start.assign(p.rows.start.begin(), p.rows.start.begin() + original + 1);
        rows.index.assign(p.rows.index.begin(), p.rows.index.begin() + rows.start.back());
        rows.value.assign(p.rows.value.begin(), p.rows.value.begin() + rows.start.back());
        std::vector<int> ages;
        for (int i = original; i < p.m; ++i) {
            const bool idle = basis[p.n + i] == eiya::basic;
            const int age = idle ? unused[i - original] + 1 : 0;
            if (idle && (last_round || age > 2 || p.m > most)) continue;
            const int from = p.rows.begin(i), to = p.rows.end(i);
            rows.append({p.rows.index.begin() + from, p.rows.index.begin() + to},
                        {p.rows.value.begin() + from, p.rows.value.begin() + to});
            lo.push_back(p.lo[i]);
            hi.push_back(p.hi[i]);
            kept.push_back(basis[p.n + i]);
            ages.push_back(age);
        }
        p.rows = std::move(rows);
        p.lo = std::move(lo);
        p.hi = std::move(hi);
        p.m = p.rows.size();
        if (!last_round)
            for (const Cut* c : chosen) {
                if (p.m >= most + static_cast<int>(batch)) break;
                p.add_row(c->index, c->value, -inf, c->hi);
                ages.push_back(0);
                ++cuts;
            }
        unused = std::move(ages);
        p.finish();
        w.lp.load(p);
        w.spread.start(p);
        w.lp.install(kept);
        if (last_round) return;
    }
}

}  // namespace eiya
