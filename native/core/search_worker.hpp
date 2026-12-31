// One thread of the branch and cut: it owns a simplex tableau and dives into the tree.
#pragma once

#include "search.hpp"

namespace eiya {

struct Search::Worker {
    Search& s;
    int who;
    DualSimplex lp;
    Rigor rigor, probe;
    Propagator spread;
    Bounds now;
    std::vector<Node> stack;
    std::vector<int> fractional;
    std::vector<double> x;
    std::mt19937_64 random;
    long since = 0;

    Worker(Search& search, int number)
        : s(search), who(number), random(search.options.seed * 1000003 + number) {}

    void load() {
        lp.load(s.model);
        rigor.anchor = probe.anchor = s.anchor_.empty() ? nullptr : &s.anchor_;
        spread.start(s.model);
        now = s.root_;
    }

    void apply() {
        for (int j = 0; j < s.model.n; ++j) lp.set_bounds(j, now.lb[j], now.ub[j]);
    }

    // Bound of the current basis that holds despite rounding.
    double certified() {
        return rigor.objective(s.model, lp.prices(), now);
    }
    bool certainly_infeasible() { return rigor.excludes(s.model, lp.ray(), now, s.cutoff()); }

    // Values that a variable cannot take in any better plan, from its reduced cost.
    bool fix(double lower) {
        const double limit = s.cutoff();
        if (!std::isfinite(limit) || !std::isfinite(lower)) return true;
        const double room = limit - lower + 1e-9 * (1 + std::fabs(limit));
        const auto& d = rigor.reduced();
        bool any = false;
        for (int j = 0; j < s.model.n; ++j) {
            if (now.lb[j] == now.ub[j] || !s.model.integral[j]) continue;
            const double size = std::fabs(d[j]) - rigor.error(j);
            if (size <= 1e-9) continue;
            const double steps = std::floor(room / size + 1e-7);
            if (steps < 0) return false;
            if (d[j] > 0 && now.lb[j] + steps < now.ub[j] - 0.5) {
                now.ub[j] = now.lb[j] + steps;
                spread.touch(s.model, j);
                any = true;
            } else if (d[j] < 0 && now.ub[j] - steps > now.lb[j] + 0.5) {
                now.lb[j] = now.ub[j] - steps;
                spread.touch(s.model, j);
                any = true;
            }
        }
        return !any || spread.run(s.model, now, 20 * static_cast<int>(s.model.rows.index.size()));
    }

    // Whether tighter bounds have cut off the point of the last relaxation.
    bool outdated() const {
        for (int j = 0; j < s.model.n; ++j)
            if (lp.value(j) < now.lb[j] - 1e-6 || lp.value(j) > now.ub[j] + 1e-6) return true;
        return false;
    }

    void find_fractional() {
        fractional.clear();
        for (int j = 0; j < s.model.n; ++j)
            if (s.model.integral[j] && std::fabs(lp.value(j) - std::round(lp.value(j))) > 1e-6)
                fractional.push_back(j);
    }

    // Round the integers of the relaxation and check every row.
    bool try_point() {
        const Model& p = s.model;
        x.resize(p.n);
        for (int j = 0; j < p.n; ++j) {
            x[j] = p.integral[j] ? std::round(lp.value(j)) : lp.value(j);
            if (!p.integral[j]) x[j] = std::min(std::max(x[j], p.lb[j]), p.ub[j]);
            else if (x[j] < p.lb[j] - 0.5 || x[j] > p.ub[j] + 0.5) return false;
        }
        double value = 0;
        for (int j = 0; j < p.n; ++j) value += p.cost[j] * x[j];
        if (value >= s.best.load() - 1e-12 * std::fabs(value)) return true;
        // Cuts follow from the original rows, which are the ones that count.
        for (std::size_t i = 0; i < p.allowed.size(); ++i) {
            double a = 0;
            for (int k = p.rows.begin(i); k < p.rows.end(i); ++k)
                a += p.rows.value[k] * x[p.rows.index[k]];
            if (a > p.hi[i] + p.allowed[i] || a < p.lo[i] - p.allowed[i]) return false;
        }
        {
            std::lock_guard<std::mutex> lock(s.news_mutex);
            s.found.push_back({x, value});
        }
        s.offer(value);
        return true;
    }

    double gain(int j, bool up, double distance) const {
        const auto& score = s.scores_[j];
        const int count = score.count[up].load(std::memory_order_relaxed);
        return count ? distance * score.sum[up].load(std::memory_order_relaxed) / count : -1;
    }
    void learn(int j, bool up, double distance, double raise) {
        if (rigor.rounded) s.rounded = true;
        if (!(distance > 1e-6) || !std::isfinite(raise)) return;
        auto& score = s.scores_[j];
        const double unit_gain = std::max(0.0, raise) / distance;
        double seen = score.sum[up].load(std::memory_order_relaxed);
        while (!score.sum[up].compare_exchange_weak(seen, seen + unit_gain)) {}
        score.count[up].fetch_add(1, std::memory_order_relaxed);
    }

    // Bound of a child after a few pivots. It holds, whatever the simplex method made of it.
    double probe_bound(DualSimplex& trial, LpStatus status, int j, double low, double high) {
        std::swap(now.lb[j], low);
        std::swap(now.ub[j], high);
        double value = -inf;
        if (status == LpStatus::infeasible) {
            if (probe.excludes(s.model, trial.ray(), now, s.cutoff())) value = inf;
        } else if (status != LpStatus::trouble) {
            value = probe.objective(s.model, trial.prices(), now);
            if (s.hopeless(value)) value = inf;
        }
        now.lb[j] = low;
        now.ub[j] = high;
        return value;
    }

    enum class Choice { branch, tightened, dead };

    // Try both children of the most promising variables for a few pivots, until their history
    // is long enough to be trusted. A child that is ruled out on the way fixes its variable, and
    // the weaker child of any variable gives a bound for the node.
    Choice choose(int depth, double& lower, int& chosen) {
        double total[2] = {0, 0};
        int known[2] = {0, 0};
        for (int j : fractional)
            for (int up : {0, 1})
                if (const int c = s.scores_[j].count[up].load(std::memory_order_relaxed)) {
                    total[up] += s.scores_[j].sum[up].load(std::memory_order_relaxed) / c;
                    ++known[up];
                }
        const double usual[2] = {known[0] ? total[0] / known[0] : 1.0,
                                 known[1] ? total[1] / known[1] : 1.0};
        auto rate = [](double a, double b) {
            return std::max(a, 1e-6) * std::max(b, 1e-6);
        };
        std::vector<std::pair<double, int>> order;
        for (int j : fractional) {
            const double f = lp.value(j) - std::floor(lp.value(j));
            double down = gain(j, false, f), up = gain(j, true, 1 - f);
            if (down < 0) down = usual[0] * f;
            if (up < 0) up = usual[1] * (1 - f);
            order.push_back({-rate(down, up), j});
        }
        std::sort(order.begin(), order.end());
        int best = order.front().second, tried = 0;
        double most = -1;
        bool tightened = false;
        // Decisions near the root shape the whole tree. The effort stays a share of the total.
        const bool rich = s.probing_.load(std::memory_order_relaxed) <
                          8000 + s.pivots.load(std::memory_order_relaxed) / 2;
        const int most_tries = !rich ? 2 : depth < 2 ? 50 : depth < 6 ? 20 : 8, reliable = 4;
        const long pivots = depth < 6 ? 100 : 40;
        DualSimplex saved;
        for (auto [score, j] : order) {
            const auto& history = s.scores_[j];
            const int count = std::min(history.count[0].load(), history.count[1].load());
            double value = -score;
            if (count < reliable && tried < most_tries && !s.late()) {
                if (!tried) lp.freshen(), saved = lp;
                ++tried;
                const double at = lp.value(j), f = at - std::floor(at);
                double raise[2], sure[2];
                for (int up : {0, 1}) {
                    DualSimplex trial = saved;
                    if (up) trial.set_bounds(j, std::ceil(at), now.ub[j]);
                    else trial.set_bounds(j, now.lb[j], std::floor(at));
                    const LpStatus status = trial.solve(s.cutoff(), pivots, s.stop);
                    s.probing_ += trial.iterations - saved.iterations;
                    sure[up] = probe_bound(trial, status, j, up ? std::ceil(at) : now.lb[j],
                                           up ? now.ub[j] : std::floor(at));
                    raise[up] = status == LpStatus::infeasible || status == LpStatus::cutoff
                                    ? std::max(1.0, std::fabs(lower)) * 10
                                    : std::max(0.0, trial.objective() - lower);
                    if (status == LpStatus::optimal || status == LpStatus::limit)
                        learn(j, up, up ? 1 - f : f, raise[up]);
                }
                if (sure[0] == inf && sure[1] == inf) return Choice::dead;
                if (sure[0] == inf || sure[1] == inf) {
                    if (sure[0] == inf) now.lb[j] = std::ceil(at); else now.ub[j] = std::floor(at);
                    spread.touch(s.model, j);
                    tightened = true;
                    continue;
                }
                lower = std::max(lower, std::min(sure[0], sure[1]));
                if (s.hopeless(lower)) return Choice::dead;
                value = rate(raise[0], raise[1]);
            } else if (tried >= most_tries || most >= 0) {
                // The rest is ordered by estimates that are lower than what was found.
                if (value <= most) break;
            }
            if (value > most) most = value, best = j;
            if (count >= reliable && tried == 0) break;
        }
        if (probe.rounded) s.rounded = true;
        chosen = best;
        if (!tightened) return Choice::branch;
        return spread.run(s.model, now, 20 * static_cast<int>(s.model.rows.index.size()))
                   ? Choice::tightened : Choice::dead;
    }

    void work();
    void dive(Node node);
};

inline void Search::Worker::dive(Node node) {
    const Model& p = s.model;
    bool again = false;  // the last basis of a leaf was computed anew
    for (;;) {
        ++s.nodes;
        if (who == 0) s.focus.store(node.id, std::memory_order_relaxed);
        apply();
        LpStatus status = lp.solve(s.cutoff(), 5000 + 20L * p.m, s.stop);
        if (s.late()) {
            // Unfinished: give the node back so that the bound stays honest.
            stack.push_back(std::move(node));
            return;
        }
        double lower = node.bound;
        bool dead = false;
        if (status == LpStatus::infeasible) {
            dead = certainly_infeasible();
        } else {
            lower = std::max(lower, certified());
            dead = s.hopeless(lower);
            if (!dead && status == LpStatus::cutoff) {
                // The rounded value passed the limit, the certified one did not. Finish the job.
                status = lp.solve(inf, 5000 + 20L * p.m, s.stop);
                if (status == LpStatus::infeasible) {
                    dead = certainly_infeasible();
                } else {
                    lower = std::max(lower, certified());
                    dead = s.hopeless(lower);
                }
            }
        }
        if (node.var >= 0 && status == LpStatus::optimal)
            learn(node.var, node.up, node.fraction, lower - node.bound);
        node.bound = lower;
        if (!dead && status != LpStatus::infeasible) {
            find_fractional();
            if (fractional.empty() && status == LpStatus::optimal && try_point())
                dead = s.hopeless(lower);
        }
        if (!dead && status != LpStatus::infeasible && !fix(lower)) dead = true;
        if (dead) {
            s.draw(node, fractional.empty() && status == LpStatus::optimal ? solution_node : cut_node);
            fractional.clear();
            return;
        }
        if (status != LpStatus::infeasible && outdated()) {
            node.var = -1;  // solve the same node again within the new bounds
            continue;
        }
        int j = -1;
        double at = 0;
        fractional.erase(std::remove_if(fractional.begin(), fractional.end(),
                                        [&](int k) { return now.lb[k] == now.ub[k]; }),
                         fractional.end());
        if (!fractional.empty() && status == LpStatus::optimal) {
            const Choice choice = choose(node.depth, lower, j);
            node.bound = lower;
            if (choice == Choice::dead) {
                s.draw(node, cut_node);
                return;
            }
            if (choice == Choice::tightened) {
                node.var = -1;
                continue;
            }
            at = lp.value(j);
        } else {
            // Nothing to learn from the relaxation: split the widest integer that is left.
            double widest = 0;
            for (int k = 0; k < p.n; ++k)
                if (p.integral[k] && now.ub[k] - now.lb[k] > widest)
                    widest = now.ub[k] - now.lb[k], j = k;
            if (j >= 0) at = std::floor((now.lb[j] + now.ub[j]) / 2) + 0.5;
        }
        if (j < 0) {
            // All integers are fixed, and neither a plan nor a proof came out of it.
            if (status != LpStatus::optimal || lower < s.best.load() - 1e-6 * (1 + std::fabs(lower))) {
                if (!again) {
                    lp.renew();
                    again = true;
                    continue;
                }
                ++s.unproven;
            }
            s.draw(node, cut_node);
            return;
        }
        at = std::min(std::max(at, now.lb[j] + 1e-3), now.ub[j] - 1e-3);
        const double f = at - std::floor(at);
        // Follow the side with the smaller expected loss. It holds good plans more often.
        double down = gain(j, false, f), up = gain(j, true, 1 - f);
        bool first_up = down >= 0 && up >= 0 && std::fabs(down - up) > 1e-9 ? up < down : f > 0.5;
        Node other;
        other.id = ++s.ids_;
        other.parent = node.id;
        other.depth = node.depth + 1;
        other.bound = lower;
        other.var = j;
        other.up = !first_up;
        other.fraction = other.up ? 1 - f : f;
        other.path.reserve(node.path.size() + 8);
        // Keep the bounds that hold here, compared with the root.
        for (int k = 0; k < p.n; ++k)
            if (now.lb[k] != s.root_.lb[k] || now.ub[k] != s.root_.ub[k])
                other.path.push_back({k, now.lb[k], now.ub[k]});
        const double split = std::floor(at);
        Change change{j, other.up ? split + 1 : now.lb[j], other.up ? now.ub[j] : split};
        other.path.push_back(change);
        other.basis = std::make_shared<const std::vector<signed char>>(lp.status());
        s.draw(node, branched_node);
        Node next;
        next.id = ++s.ids_;
        next.parent = node.id;
        next.depth = node.depth + 1;
        next.bound = lower;
        next.var = j;
        next.up = first_up;
        next.fraction = first_up ? 1 - f : f;
        if (node.shown && s.budget_.fetch_sub(2, std::memory_order_relaxed) > 0)
            other.shown = next.shown = true;
        s.draw(other, open_node);
        s.draw(next, open_node);
        ++s.open_;
        stack.push_back(std::move(other));
        // Keep a few nodes on offer, so that nobody has to wait for work.
        if (s.offered_.load(std::memory_order_relaxed) < s.options.threads / 2 + s.hungry_.load(std::memory_order_relaxed) && stack.size() > 1) {
            s.give(std::move(stack.front()));
            stack.erase(stack.begin());
        }
        if (first_up) now.lb[j] = split + 1; else now.ub[j] = split;
        spread.touch(p, j);
        node = std::move(next);
        again = false;
        if (!spread.run(p, now, 10 * static_cast<int>(p.rows.index.size()) + 1000)) {
            ++s.nodes;
            s.draw(node, cut_node);
            return;
        }
        if (++since % 64 == 0) {
            double lowest = node.bound;
            for (const Node& n : stack) lowest = std::min(lowest, n.bound);
            s.settle(who, lowest);
        }
    }
}

inline void Search::Worker::work() {
    Node node;
    long turns = 0;
    while (!s.late()) {
        if (stack.empty()) {
            if (!s.take(who, node)) return;
        } else {
            // Mostly the newest node. Now and then the one that holds the bound down.
            std::size_t pick = stack.size() - 1;
            const bool lowest = ++turns % 4 == 0;
            if (lowest)
                for (std::size_t i = 0; i < stack.size(); ++i)
                    if (stack[i].bound < stack[pick].bound) pick = i;
            if (!lowest || !s.prefer(stack[pick].bound, node)) {
                node = std::move(stack[pick]);
                stack.erase(stack.begin() + static_cast<std::ptrdiff_t>(pick));
            }
            --s.open_;
        }
        if (s.hopeless(node.bound)) {
            s.draw(node, cut_node);
        } else {
            now = s.root_;
            for (const Change& c : node.path) {
                now.lb[c.var] = std::max(now.lb[c.var], c.lb);
                now.ub[c.var] = std::min(now.ub[c.var], c.ub);
            }
            bool good = true;
            for (const Change& c : node.path) good &= now.lb[c.var] <= now.ub[c.var];
            if (good && !node.path.empty()) {
                spread.touch(s.model, node.path.back().var);
                good = spread.run(s.model, now, 10 * static_cast<int>(s.model.rows.index.size()));
            }
            if (!good) {
                ++s.nodes;
                s.draw(node, cut_node);
            } else {
                if (node.basis) lp.install(*node.basis);
                const long before = lp.iterations;
                dive(std::move(node));
                s.pivots += lp.iterations - before;
            }
        }
        if (stack.empty() || ++since % 64 == 0) {
            double lowest = inf;
            for (const Node& n : stack) lowest = std::min(lowest, n.bound);
            s.settle(who, lowest);
        }
    }
    // Out of time: what is left counts for the bound.
    double lowest = inf;
    for (const Node& n : stack) lowest = std::min(lowest, n.bound);
    s.settle(who, lowest);
}

}  // namespace eiya
