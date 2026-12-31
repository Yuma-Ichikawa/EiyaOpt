// Parallel branch and cut.
//
// Every worker owns a simplex tableau and dives: it follows one child and keeps the other for
// later. Its own open nodes form a stack, so going back usually needs few pivots. A worker
// without work takes the oldest open node of another one, which tends to root a large subtree.
//
// A node is cut off only on the word of Rigor. If a relaxation looks infeasible but the proof
// does not survive rounding, the node is branched on instead, or counted as unproven.
#pragma once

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
    bool prefer(double bound, Node& node);
    void give(Node&& node);
    void settle(int who, double lowest);
};

inline void Search::settle(int who, double lowest) {
    std::lock_guard<std::mutex> lock(pool_mutex_);
    floor_[who] = lowest;
    double low = inf;
    for (double v : floor_) low = std::min(low, v);
    for (const Node& n : pool_) low = std::min(low, n.bound);
    if (std::isfinite(low) && low > bound.load()) bound = std::min(low, best.load());
}

// A node from the pool, if it holds the bound down more than the best one of a worker.
inline bool Search::prefer(double bound, Node& node) {
    if (!offered_.load(std::memory_order_relaxed)) return false;
    std::lock_guard<std::mutex> lock(pool_mutex_);
    auto pick = pool_.end();
    for (auto it = pool_.begin(); it != pool_.end(); ++it)
        if (it->bound < bound) pick = it, bound = it->bound;
    if (pick == pool_.end()) return false;
    node = std::move(*pick);
    pool_.erase(pick);
    offered_ = static_cast<int>(pool_.size());
    return true;
}

inline void Search::give(Node&& node) {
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

}  // namespace eiya

#include "search_root.hpp"
#include "search_worker.hpp"

namespace eiya {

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
