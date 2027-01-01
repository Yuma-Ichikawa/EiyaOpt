// Branch and bound over the on/off decisions, with one relaxation per thread.
#pragma once

#include "selection_leaf.hpp"

namespace eiya {

class Selection {
public:
    struct Settings {
        int threads = 1;
        std::uint64_t seed = 0;
        double seconds = 1e9, relative = 1e-6, absolute = 1e-9;
        double offset = 0;  // constant of the goal, which counts for relative distances
        bool draw = false;
    };
    struct Found { std::vector<double> x; std::vector<signed char> z; double value; };
    struct Report { std::int64_t id, parent; int depth, state; double bound; };

    Pairs data;
    Settings settings;
    std::atomic<bool> stop{false}, finished{false}, exhausted{false};
    std::atomic<std::int64_t> nodes{0}, turns{0}, open_count{0}, unproven{0};
    std::atomic<double> best{Pairs::inf}, bound{-Pairs::inf};
    std::mutex news_mutex;
    std::deque<Found> found;
    std::deque<Report> drawn;

    Selection(Pairs p, Settings s) : data(std::move(p)), settings(s) {}
    ~Selection() { halt(); }
    void start() { main_ = std::thread([this] { run(); }); }
    void halt() {
        stop = true;
        wake_.notify_all();
        if (main_.joinable()) main_.join();
    }

private:
    struct Node {
        std::vector<signed char> state;
        std::vector<float> w, v;
        double bound = -Pairs::inf;
        int depth = 0, split = -1;
        std::int64_t id = 0, parent = 0;
    };
    struct Later { bool operator()(const Node& a, const Node& b) const { return a.bound > b.bound; } };
    using Clock = std::chrono::steady_clock;

    std::thread main_;
    std::mutex mutex_;
    std::condition_variable wake_;
    std::vector<Node> heap_;
    std::vector<double> doing_;
    int idle_ = 0;
    double lost_ = Pairs::inf;  // smallest bound of nodes that could not be finished
    std::int64_t ids_ = 0;
    Clock::time_point began_;
    double step_ = 1;
    Relaxation::State warm_;
    // Gain of the bound per decision and side, learned while branching.
    struct Score { std::atomic<double> sum[2]{}; std::atomic<int> count[2]{}; };
    std::vector<Score> scores_;

    bool late() const {
        return stop || std::chrono::duration<double>(Clock::now() - began_).count() > settings.seconds;
    }
    double cutoff() const {
        const double v = best.load(std::memory_order_relaxed);
        return std::isfinite(v) ? v - std::max(settings.absolute, settings.relative * std::fabs(v + settings.offset)) : v;
    }
    void draw(const Node& n, int state) {
        if (!settings.draw) return;
        std::lock_guard<std::mutex> lock(news_mutex);
        if (drawn.size() < 4000) drawn.push_back({n.id, n.parent, n.depth, state, n.bound});
    }
    void offer(const std::vector<signed char>& z, const std::vector<double>& x, double v) {
        std::lock_guard<std::mutex> lock(news_mutex);
        if (!(v < best.load())) return;
        best = v;
        found.push_back({x, z, v});
    }

    struct Worker;
    void run();
    void push(Node&& n);
    bool pop(int who, Node& n);
    void settle();  // with mutex_ held
};

struct Selection::Worker {
    Selection& s;
    const Pairs& p;
    Relaxation method;
    Leaf leaf;
    std::mt19937_64 random;
    std::vector<double> point, gain, x, drift;

    Worker(Selection& search, int who, double step)
        : s(search), p(search.data), method(search.data, step), leaf(search.data), random(search.settings.seed * 7919 + who) {}

    // Decisions that the rows force. False if some row cannot hold.
    bool spread(std::vector<signed char>& state) const {
        for (bool again = true; again;) {
            again = false;
            for (int i = 0; i < p.m; ++i) {
                double low = 0, high = 0;
                auto reach = [&](int j, double& a, double& b) {  // while on
                    const double c = p.row(i, j), q = c * p.low[j], r = c * p.high[j];
                    a = (c == 0 ? 0 : std::min(q, r)) + p.row(i, p.n + j);
                    b = (c == 0 ? 0 : std::max(q, r)) + p.row(i, p.n + j);
                };
                double a, b;
                for (int j = 0; j < p.n; ++j) {
                    if (state[j] == 0) continue;
                    reach(j, a, b);
                    low += state[j] > 0 ? a : std::min(0.0, a);
                    high += state[j] > 0 ? b : std::max(0.0, b);
                }
                const double room = 1e-8;
                if (low > p.hi[i] + room || high < p.lo[i] - room) return false;
                for (int j = 0; j < p.n; ++j) {
                    if (state[j] >= 0) continue;
                    reach(j, a, b);
                    const bool on = low - std::min(0.0, a) + a <= p.hi[i] + room && high - std::max(0.0, b) + b >= p.lo[i] - room;
                    const bool off = low - std::min(0.0, a) <= p.hi[i] + room && high - std::max(0.0, b) >= p.lo[i] - room;
                    if (on && off) continue;
                    if (!on && !off) return false;
                    state[j] = on;
                    again = true;
                    break;  // the sums have changed
                }
                if (again) break;
            }
        }
        return true;
    }

    // Make the remaining decisions in the order of the relaxation, then find the amounts.
    bool complete(std::vector<signed char> state, double threshold) {
        std::vector<int> order;
        for (int i = 0; i < p.n; ++i) if (state[i] < 0) order.push_back(i);
        std::sort(order.begin(), order.end(), [&](int a, int b) { return point[p.n + a] > point[p.n + b]; });
        for (int i : order) {
            if (state[i] >= 0) continue;
            const signed char wish = point[p.n + i] >= threshold;
            auto trial = state;
            trial[i] = wish;
            if (!spread(trial)) {
                trial = state;
                trial[i] = !wish;
                if (!spread(trial)) return false;
            }
            state = std::move(trial);
        }
        return test(state);
    }
    bool test(const std::vector<signed char>& state) {
        const double v = leaf.solve(state, x);
        if (!(v < s.best.load())) return false;
        s.offer(state, x, v);
        return true;
    }

    // Exchange one chosen pair for another as long as that helps.
    void improve(std::vector<signed char> state, const std::vector<signed char>& root, double seconds) {
        const auto from = Clock::now();
        std::vector<int> on, off;
        for (bool better = true; better && !s.late();) {
            better = false;
            on.clear(), off.clear();
            for (int i = 0; i < p.n; ++i) if (root[i] < 0) (state[i] ? on : off).push_back(i);
            std::shuffle(on.begin(), on.end(), random);
            std::sort(off.begin(), off.end(), [&](int a, int b) { return gain[a] < gain[b]; });
            const std::size_t width = std::min<std::size_t>(off.size(), 30);
            auto attempt = [&](int out, int in) {
                auto trial = state;
                if (out >= 0) trial[out] = 0;
                if (in >= 0) trial[in] = 1;
                if (!spread(trial) || !test(trial)) return false;
                state = std::move(trial);
                return better = true;
            };
            for (int i : on) {
                if (better || std::chrono::duration<double>(Clock::now() - from).count() > seconds) break;
                if (attempt(i, -1)) break;
                for (std::size_t k = 0; k < width && !better; ++k) attempt(i, off[k]);
            }
            for (std::size_t k = 0; k < width && !better; ++k) attempt(-1, off[k]);
            if (std::chrono::duration<double>(Clock::now() - from).count() > seconds) return;
        }
    }

    enum class Verdict { closed, open };

    // Bound a node, and fix what its multipliers decide.
    Verdict relax(Node& n, Relaxation::State& state, int most, int step) {
        double last = n.bound;
        for (int turn = 0; turn < most; turn += step) {
            drift = state.v;
            const double distance = method.iterate(state, n.state, point, step);
            for (int i = 0; i < p.m; ++i) drift[i] = method.sigma[i] * (state.v[i] - drift[i]);
            if (distance > 1e-6 && method.separates(drift, n.state)) return Verdict::closed;
            s.turns += step;
            const double v = method.bound(state, n.state, point, gain);
            const double limit = s.cutoff();
            n.bound = std::max(n.bound, v);
            if (n.bound >= limit) return Verdict::closed;
            bool moved = false;
            if (std::isfinite(limit))
                for (int i = 0; i < p.n; ++i) {
                    if (n.state[i] >= 0) continue;
                    if (v + std::max(0.0, gain[i]) >= limit) n.state[i] = 0, moved = true;
                    else if (v + std::max(0.0, -gain[i]) >= limit) n.state[i] = 1, moved = true;
                }
            if (moved && !spread(n.state)) return Verdict::closed;
            if (s.late()) break;
            if (moved) { last = n.bound; continue; }
            if (distance < 1e-8) break;
            // Go on while a few more rounds could close the node.
            const double speed = n.bound - last;
            const bool patient = most > 1000;
            if (!patient && turn >= 2 * step && speed < 0.05 * (limit - n.bound)) break;
            if (patient && distance < 1e-5 && speed < 1e-5 * std::fabs(limit - n.bound)) break;
            last = n.bound;
        }
        return Verdict::open;
    }

    int choose(const Node& n) const {
        int best = -1;
        double most = -1;
        double usual[2] = {0, 0};
        int known[2] = {0, 0};
        for (int i = 0; i < p.n; ++i)
            for (int side : {0, 1})
                if (const int c = s.scores_[i].count[side]) usual[side] += s.scores_[i].sum[side] / c, ++known[side];
        for (int side : {0, 1}) usual[side] = known[side] ? usual[side] / known[side] : 1;
        for (int i = 0; i < p.n; ++i) {
            if (n.state[i] >= 0) continue;
            const double z = point[p.n + i];
            const double f[2] = {z, 1 - z};  // how far a decision for off or on moves
            double rate = 1;
            for (int side : {0, 1}) {
                const int c = s.scores_[i].count[side];
                const double own = c ? (s.scores_[i].sum[side] + 2 * usual[side]) / (c + 2) : usual[side] * (side ? 1 : 1 + p.alone[i] * point[i] * point[i]);
                rate *= std::max(1e-9, f[side] * own);
            }
            if (rate > most) most = rate, best = i;
        }
        return best;
    }

    // Work on a node and go down one side of it until it is closed.
    void dive(Node n) {
        Relaxation::State state;
        state.w.assign(n.w.begin(), n.w.end());
        state.v.assign(n.v.begin(), n.v.end());
        for (;;) {
            ++s.nodes;
            const double before = n.bound;
            const Verdict verdict = spread(n.state) ? relax(n, state, 400, 20) : Verdict::closed;
            if (n.split >= 0) {
                const int i = std::abs(n.split) - 1, side = n.split > 0;
                const double raise = verdict == Verdict::closed ? std::max(n.bound, s.cutoff()) - before : n.bound - before;
                if (std::isfinite(raise)) {
                    double seen = s.scores_[i].sum[side];
                    while (!s.scores_[i].sum[side].compare_exchange_weak(seen, seen + std::max(0.0, raise))) {}
                    ++s.scores_[i].count[side];
                }
            }
            if (s.late()) { s.push(std::move(n)); return; }
            if (verdict == Verdict::closed) { s.draw(n, 2); return; }
            const int j = choose(n);
            if (j < 0) {
                // Every decision is made. The amounts give the exact cost, and the bound has to
                // reach it. If it does not, the node stays part of the answer.
                const double v = leaf.solve(n.state, x);
                if (v < s.best.load()) s.offer(n.state, x, v);
                s.draw(n, 3);
                if (leaf.certain && !std::isfinite(v) && (leaf.obvious || method.separates(leaf.mu, n.state))) return;
                if (leaf.certain && std::isfinite(v)) {
                    std::vector<double> there(x);
                    there.resize(2 * p.n, 1.0);
                    n.bound = std::max(n.bound, method.bound(leaf.mu, n.state, there, gain));
                }
                if (n.bound >= s.cutoff() || relax(n, state, 40000, 100) == Verdict::closed) return;
                std::lock_guard<std::mutex> lock(s.mutex_);
                if (!s.late()) ++s.unproven;
                s.lost_ = std::min(s.lost_, n.bound);
                return;
            }
            if (n.depth < 4 || random() % 32 == 0) complete(n.state, 0.5), complete(n.state, 0.02);
            s.draw(n, 1);
            Node other;
            other.state = n.state;
            other.w.assign(state.w.begin(), state.w.end());
            other.v.assign(state.v.begin(), state.v.end());
            other.bound = n.bound;
            other.depth = n.depth + 1;
            other.parent = n.id;
            const bool up = point[p.n + j] > 0.5;
            other.state[j] = !up;
            other.split = up ? -(j + 1) : j + 1;
            s.push(std::move(other));
            n.parent = n.id;
            n.state[j] = up;
            n.split = up ? j + 1 : -(j + 1);
            ++n.depth;
            {
                std::lock_guard<std::mutex> lock(s.mutex_);
                n.id = ++s.ids_;
            }
            s.draw(n, 0);
        }
    }
};

inline void Selection::push(Node&& n) {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!n.id) n.id = ++ids_;
        draw(n, 0);
        heap_.push_back(std::move(n));
        std::push_heap(heap_.begin(), heap_.end(), Later());
        open_count = static_cast<std::int64_t>(heap_.size());
    }
    wake_.notify_one();
}

inline void Selection::settle() {
    double low = lost_;
    for (double v : doing_) low = std::min(low, v);
    if (!heap_.empty()) low = std::min(low, heap_.front().bound);
    if (std::isfinite(low) && low > bound.load()) bound = std::min(low, best.load());
}

inline bool Selection::pop(int who, Node& n) {
    std::unique_lock<std::mutex> lock(mutex_);
    doing_[who] = Pairs::inf;
    ++idle_;
    for (;;) {
        // Nodes that a better plan has closed meanwhile.
        while (!heap_.empty() && heap_.front().bound >= cutoff()) heap_.clear();
        settle();
        if (!heap_.empty() && !late()) break;
        if (idle_ == settings.threads || late()) {
            if (heap_.empty() && idle_ == settings.threads && !late()) exhausted = true;
            wake_.notify_all();
            return false;
        }
        wake_.wait_for(lock, std::chrono::milliseconds(20));
    }
    std::pop_heap(heap_.begin(), heap_.end(), Later());
    n = std::move(heap_.back());
    heap_.pop_back();
    doing_[who] = n.bound;
    --idle_;
    open_count = static_cast<std::int64_t>(heap_.size());
    return true;
}

inline void Selection::run() {
    began_ = Clock::now();
    settings.threads = std::max(1, settings.threads);
    scores_ = std::vector<Score>(data.n);
    doing_.assign(settings.threads, Pairs::inf);
    Node root;
    root.state = data.state;
    std::vector<signed char> start;
    {
        // The step size that balances both residuals is found once, at the root.
        double step = 1;
        Worker w(*this, 0, step);
        if (!w.spread(root.state)) { exhausted = finished = true; return; }
        auto state = w.method.fresh();
        double top = -Pairs::inf;
        for (int k = 0; k < 6 && !late(); ++k) {
            const double now = w.method.rho;
            Node probe = root;
            auto trial = state;
            w.method.iterate(trial, probe.state, w.point, 60);
            const double v = w.method.bound(trial, probe.state, w.point, w.gain);
            if (v > top) top = v, step = now, warm_ = trial;
            w.method.rho = k % 2 ? 1 / (w.method.rho * 1.0) : 1 / (w.method.rho * 0.2);
            if (k == 5) break;
            w.method.factorize();
        }
        w.method.rho = step;
        w.method.factorize();
        step_ = step;
        state = warm_;
        if (w.relax(root, state, 20000, 50) == Worker::Verdict::closed) { exhausted = true; }
        bound = root.bound;
        w.complete(root.state, 0.5), w.complete(root.state, 0.02);
        {
            std::lock_guard<std::mutex> lock(news_mutex);
            if (!found.empty()) start = found.back().z;
        }
        if (!start.empty()) w.improve(start, root.state, std::min(1.0, 0.05 * settings.seconds));
        // The better plan may decide more at the root.
        if (!exhausted && w.relax(root, state, 200, 50) == Worker::Verdict::closed) exhausted = true;
        if (exhausted) { bound = best.load(); finished = true; return; }
        root.w.assign(state.w.begin(), state.w.end());
        root.v.assign(state.v.begin(), state.v.end());
    }
    push(std::move(root));
    std::vector<std::thread> threads;
    for (int i = 0; i < settings.threads; ++i)
        threads.emplace_back([this, i] {
            Worker w(*this, i, step_);
            Node n;
            while (pop(i, n)) w.dive(std::move(n));
        });
    for (auto& t : threads) t.join();
    {
        std::lock_guard<std::mutex> lock(mutex_);
        settle();
        if (exhausted && !unproven) bound = best.load();
    }
    finished = true;
}

}  // namespace eiya
