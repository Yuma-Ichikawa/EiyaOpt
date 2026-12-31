// Parallel branch and cut.
//
// Every worker owns a simplex tableau and dives: it follows one child and keeps the other for
// later. Its own open nodes form a stack, so going back usually needs few pivots. A worker
// without work takes the oldest open node of another one, which tends to root a large subtree.
//
// A node is cut off only on the word of Rigor. If a relaxation looks infeasible but the proof
// does not survive rounding, the node is branched on instead, or counted as unproven.
#pragma once
#ifndef EVERY
#define EVERY 32
#endif

#include <condition_variable>
#include <deque>
#include <memory>
#include <mutex>
#include <random>
#include <thread>

#include "cuts.hpp"
#include "lp.hpp"
#include "propagate.hpp"
#include "rigor.hpp"

namespace eiya {

struct Node {
    std::int64_t id = 0, parent = 0;
    int depth = 0;
    double bound = -inf;
    int var = -1;           // the branching that led here, for pseudocosts
    double fraction = 0;    // distance that the branching moved the variable
    bool up = false, shown = false;
    std::vector<Change> path;
    std::shared_ptr<const std::vector<signed char>> basis;
};

struct NodeReport { std::int64_t id, parent; int depth, state; double bound; };
enum { open_node = 0, branched_node = 1, cut_node = 2, solution_node = 3 };

struct Options {
    int threads = 1;
    std::uint64_t seed = 0;
    double seconds = 1e9;
    bool draw = false;  // collect nodes for a picture of the tree
};

struct Found { std::vector<double> x; double value; };

class Search {
public:
    Model model;
    Options options;
    std::atomic<bool> stop{false};

    // Results and progress, guarded by news_mutex.
    std::mutex news_mutex;
    std::deque<Found> found;
    std::deque<NodeReport> drawn;
    std::atomic<std::int64_t> nodes{0}, pivots{0}, unproven{0}, cuts{0}, focus{0};
    std::atomic<double> best{inf};
    std::atomic<double> bound{-inf};
    std::atomic<bool> finished{false}, exhausted{false}, unsuitable{false}, rounded{false};
    std::atomic<int> rounds{0};

    Search(Model m, Options o) : model(std::move(m)), options(o) {}
    ~Search() { halt(); }

    void start() { main_ = std::thread([this] { run(); }); }
    void halt() {
        stop = true;
        wake_.notify_all();
        if (main_.joinable()) main_.join();
    }

    // A solution from outside, already known to be feasible.
    void offer(double value) {
        double seen = best.load();
        while (value < seen && !best.compare_exchange_weak(seen, value)) {}
    }

    std::int64_t open() const { return open_.load(); }

private:
    std::thread main_;
    std::mutex pool_mutex_;
    std::condition_variable wake_;
    std::deque<Node> pool_;
    std::vector<double> floor_;  // per worker: lower bound of everything it still holds
    std::vector<char> busy_;
    int idle_ = 0;
    std::atomic<int> hungry_{0}, offered_{0};
    std::atomic<std::int64_t> ids_{1}, open_{0}, probing_{0};
    std::atomic<int> budget_{0};
    Clock::time_point began_;
    Bounds root_;
    std::vector<double> anchor_;  // see Rigor

    // Average gain of the bound per unit of change, learned while branching.
    struct Score { std::atomic<double> sum[2]{}; std::atomic<int> count[2]{}; };
    std::vector<Score> scores_;

    double cutoff() const {
        const double value = best.load(std::memory_order_relaxed);
        if (!std::isfinite(value)) return inf;
        // Better plans are at least one step away. Without a step, stop at rounding size.
        if (model.step > 0) return std::nextafter(value - model.step, inf);
        return value - 1e-9 * std::max(1.0, std::fabs(value));
    }
    bool hopeless(double lower) const {
        const double limit = cutoff();
        return model.step > 0 ? lower > limit : lower >= limit;
    }
    bool late() const { return stop || seconds_since(began_) > options.seconds; }

    void draw(const Node& node, int state) {
        if (!node.shown) return;
        std::lock_guard<std::mutex> lock(news_mutex);
        if (drawn.size() < 4000)
            drawn.push_back({node.id, node.parent, node.depth, state, node.bound});
    }

    struct Worker;
    void run();
    bool prepare(Worker& w);
    bool enter(Worker& w);
    void find_anchor();
    void separate(Worker& w);
    bool take(int who, Node& node);
    void give(int who, Node&& node);
    void settle(int who, double lowest);
};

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
                          20000 + s.pivots.load(std::memory_order_relaxed) / 2;
        const int most_tries = !rich ? 2 : depth < 2 ? 50 : depth < 6 ? 20 : 8, reliable = 4;
        const long pivots = depth < 6 ? 100 : 40;
        DualSimplex saved;
        for (auto [score, j] : order) {
            const auto& history = s.scores_[j];
            const int count = std::min(history.count[0].load(), history.count[1].load());
            double value = -score;
            if (count < reliable && tried < most_tries && !s.late()) {
                if (!tried) saved = lp;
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
                if (!again && lp.renew()) {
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
            s.give(who, std::move(stack.front()));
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
            if (++turns % EVERY == 0)
                for (std::size_t i = 0; i < stack.size(); ++i)
                    if (stack[i].bound < stack[pick].bound) pick = i;
            node = std::move(stack[pick]);
            stack.erase(stack.begin() + static_cast<std::ptrdiff_t>(pick));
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

inline void Search::settle(int who, double lowest) {
    std::lock_guard<std::mutex> lock(pool_mutex_);
    floor_[who] = lowest;
    double low = inf;
    for (double v : floor_) low = std::min(low, v);
    for (const Node& n : pool_) low = std::min(low, n.bound);
    if (std::isfinite(low) && low > bound.load()) bound = std::min(low, best.load());
}

inline void Search::give(int, Node&& node) {
    {
        std::lock_guard<std::mutex> lock(pool_mutex_);
        pool_.push_back(std::move(node));
        offered_ = static_cast<int>(pool_.size());
    }
    wake_.notify_one();
}

inline bool Search::take(int who, Node& node) {
    std::unique_lock<std::mutex> lock(pool_mutex_);
    floor_[who] = inf;
    ++idle_;
    ++hungry_;
    while (pool_.empty()) {
        if (idle_ == options.threads || late()) {
            exhausted = exhausted || (idle_ == options.threads && !late());
            --hungry_;
            wake_.notify_all();
            return false;
        }
        wake_.wait_for(lock, std::chrono::milliseconds(20));
    }
    auto pick = pool_.begin();
    for (auto it = pool_.begin(); it != pool_.end(); ++it)
        if (it->bound < pick->bound) pick = it;
    node = std::move(*pick);
    pool_.erase(pick);
    offered_ = static_cast<int>(pool_.size());
    floor_[who] = node.bound;
    --open_;
    --idle_;
    --hungry_;
    return true;
}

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

inline void Search::separate(Worker& w) {
    Model& p = model;
    const int original = p.m;
    // The inverse is dense, so the number of rows is limited. Cuts that are not in use leave.
    const int most = original + std::max(100, std::min(original, 500));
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
        const std::size_t batch = given ? 200 : std::max(20, std::min(100, original / 3));
        std::vector<const Cut*> chosen;
        std::vector<double> dense(p.n, 0.0);
        for (const Cut& c : all) {
            if (chosen.size() >= batch) break;
            double own = 0;
            for (std::size_t k = 0; k < c.index.size(); ++k)
                dense[c.index[k]] = c.value[k], own += c.value[k] * c.value[k];
            bool similar = false;
            for (const Cut* o : chosen) {
                double product = 0, size = 0;
                for (std::size_t k = 0; k < o->index.size(); ++k)
                    product += o->value[k] * dense[o->index[k]], size += o->value[k] * o->value[k];
                if (product > 0.9 * std::sqrt(own * size)) { similar = true; break; }
            }
            for (int j : c.index) dense[j] = 0;
            if (!similar) chosen.push_back(&c);
        }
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
                if (p.m >= most + 100) break;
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

inline void Search::run() {
    began_ = Clock::now();
    scores_ = std::vector<Score>(model.n);
    options.threads = std::max(1, options.threads);
    floor_.assign(options.threads, inf);
    model.finish();
    Worker first(*this, 0);
    if (!prepare(first)) {
        if (!unsuitable && !late()) exhausted = true;
        finished = true;
        return;
    }
    Node root;
    root.id = 1;
    root.bound = bound.load();
    root.shown = options.draw;
    budget_ = options.draw ? 1 << 30 : 0;
    root.basis = std::make_shared<const std::vector<signed char>>(first.lp.status());
    pool_.push_back(root);
    open_ = 1;
    draw(root, open_node);
    std::vector<std::unique_ptr<Worker>> workers;
    for (int i = 0; i < options.threads; ++i) {
        workers.push_back(std::make_unique<Worker>(*this, i));
        workers.back()->load();
    }
    std::vector<std::thread> threads;
    for (auto& w : workers) threads.emplace_back([&w] { w->work(); });
    for (auto& t : threads) t.join();
    if (exhausted && unproven == 0) bound = best.load();
    finished = true;
}

}  // namespace eiya
