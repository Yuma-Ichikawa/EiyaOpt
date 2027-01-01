// Branch and bound for max constant + s'Cs over signs s. A branch decides whether two signs are
// equal or opposite, which merges them, so that every node is a smaller problem of the same form.
#pragma once

#include "spins_bound.hpp"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <deque>
#include <mutex>
#include <thread>

namespace eiya {

class Spins {
public:
    struct Settings {
        int threads = 1;
        std::uint64_t seed = 0;
        double seconds = 1e9;
        double unit = 0;        // values are multiples of it, 0 if unknown
        double tolerance = 0;   // distance that counts as proven, relative to the value
        bool rows = false;      // part of the matrix are penalties for rows
        bool draw = false;
    };
    struct Found { std::vector<signed char> s; double value; };
    struct Report { std::int64_t id, parent; int depth, state; double bound; };

    Settings settings;
    std::atomic<bool> stop{false}, finished{false}, exhausted{false};
    std::atomic<std::int64_t> nodes{0}, evaluations{0}, open_count{0};
    std::atomic<double> best, bound{inf};
    std::mutex news_mutex;
    std::deque<Found> found;
    std::deque<Report> drawn;

    Spins(int n, std::vector<double> c, double constant, std::vector<signed char> start, Settings o)
        : settings(o), best(-inf), n_(n), c_(std::move(c)), constant_(constant) {
        if (!start.empty()) offer(start);
    }
    ~Spins() { halt(); }
    void start() { main_ = std::thread([this] { run(); }); }
    void halt() {
        stop = true;
        wake_.notify_all();
        if (main_.joinable()) main_.join();
    }

private:
    static constexpr double inf = std::numeric_limits<double>::infinity();
    static constexpr int few = 14;  // signs that are quicker to try than to bound
    using Clock = std::chrono::steady_clock;
    struct Node {
        std::vector<std::int16_t> group;  // of every original sign
        std::vector<signed char> turn;    // relative to its group
        int size = 0, depth = 0;
        std::vector<Triangle> cuts;
        std::vector<float> z;
        double alpha = 0, bound = inf;
        std::int64_t id = 0, parent = 0;
    };
    struct Later { bool operator()(const Node& a, const Node& b) const { return a.bound < b.bound; } };

    int n_;
    std::vector<double> c_;
    double constant_;
    std::thread main_;
    std::mutex mutex_;
    std::condition_variable wake_;
    std::vector<Node> heap_;
    std::vector<double> doing_;
    int idle_ = 0;
    std::int64_t ids_ = 0;
    Clock::time_point began_;

    bool late() const {
        return stop || std::chrono::duration<double>(Clock::now() - began_).count() > settings.seconds;
    }
    // A node whose limit is below this holds nothing better.
    double enough() const {
        const double v = best.load(std::memory_order_relaxed);
        if (v == -inf) return -inf;
        return settings.unit > 0 ? v + settings.unit * (1 - 1e-6) : v + settings.tolerance * std::max(1.0, std::fabs(v));
    }
    double value(const std::vector<signed char>& s) const {
        double v = constant_;
        for (int i = 0; i < n_; ++i) {
            double row = 0;
            const double* r = &c_[static_cast<std::size_t>(i) * n_];
            for (int j = 0; j < n_; ++j) row += r[j] * s[j];
            v += s[i] * row;
        }
        return v;
    }
    void offer(const std::vector<signed char>& s) {
        const double v = value(s);
        std::lock_guard<std::mutex> lock(news_mutex);
        const double old = best.load();
        if (!(v > old + 1e-12 * std::fabs(v))) return;
        best = v;
        found.push_back({s, v});
    }
    void draw(const Node& n, int state) {
        if (!settings.draw) return;
        std::lock_guard<std::mutex> lock(news_mutex);
        if (drawn.size() < 4000) drawn.push_back({n.id, n.parent, n.depth, state, n.bound});
    }

    void load(const Node& n, SpinBound& b) const {
        const int m = b.m = n.size;
        b.c.assign(static_cast<std::size_t>(m) * m, 0);
        b.constant = constant_;
        for (int i = 0; i < n_; ++i) {
            const double* r = &c_[static_cast<std::size_t>(i) * n_];
            double* to = &b.c[static_cast<std::size_t>(n.group[i]) * m];
            const double t = n.turn[i];
            for (int j = 0; j < n_; ++j) to[n.group[j]] += t * n.turn[j] * r[j];
        }
        for (int i = 0; i < m; ++i) {
            double& d = b.c[static_cast<std::size_t>(i) * m + i];
            b.constant += d;
            d = 0;
        }
        b.cuts = n.cuts;
        b.z.assign(n.z.begin(), n.z.end());
        b.alpha = n.alpha;
    }
    void tell(const Node& n, const std::vector<signed char>& s) {
        std::vector<signed char> all(static_cast<std::size_t>(n_));
        for (int i = 0; i < n_; ++i) all[i] = static_cast<signed char>(n.turn[i] * s[n.group[i]]);
        offer(all);
    }

    // The two parts of a node: signs a and b are equal (way 1) or opposite (way -1).
    Node child(const Node& n, const SpinBound& b, int a, int other, int way) const {
        Node c;
        c.size = n.size - 1, c.depth = n.depth + 1, c.parent = n.id, c.bound = n.bound;
        c.alpha = b.alpha * 4;
        c.group = n.group, c.turn = n.turn;
        auto place = [&](int i) { return i == other ? (a > other ? a - 1 : a) : i > other ? i - 1 : i; };
        for (int i = 0; i < n_; ++i) {
            if (c.group[i] == other) c.turn[i] = static_cast<signed char>(c.turn[i] * way);
            c.group[i] = static_cast<std::int16_t>(place(c.group[i]));
        }
        c.z.assign(static_cast<std::size_t>(c.size), 0);
        for (int i = 0; i < n.size; ++i) c.z[place(i)] += static_cast<float>(b.z[i]);
        std::unordered_set<std::uint64_t> known;
        for (std::size_t q = 0; q < b.cuts.size(); ++q) {
            const Triangle& t = b.cuts[q];
            int at[3] = {t.i, t.j, t.k}, sign[3] = {1, 1, 1};
            int ab = t.a() > 0 ? 1 : -1, ac = t.b() > 0 ? 1 : -1, bc = t.c() > 0 ? 1 : -1;
            for (int p = 0; p < 3; ++p) {
                if (at[p] == other) sign[p] = way;
                at[p] = place(at[p]);
            }
            if (at[0] == at[1] || at[0] == at[2] || at[1] == at[2]) continue;
            ab *= sign[0] * sign[1], ac *= sign[0] * sign[2], bc *= sign[1] * sign[2];
            // Back into rising order.
            if (at[0] > at[1]) std::swap(at[0], at[1]), std::swap(ac, bc);
            if (at[1] > at[2]) std::swap(at[1], at[2]), std::swap(ab, ac);
            if (at[0] > at[1]) std::swap(at[0], at[1]), std::swap(ac, bc);
            const Triangle moved{static_cast<std::int16_t>(at[0]), static_cast<std::int16_t>(at[1]), static_cast<std::int16_t>(at[2]),
                                 static_cast<std::int16_t>(Triangle::kind_of(ab, ac))};
            if (!known.insert(moved.key()).second) continue;
            c.cuts.push_back(moved);
            c.z.push_back(static_cast<float>(b.z[n.size + q]));
        }
        return c;
    }

    // The pair to decide next. With rows, any two that say nothing about each other, which soon
    // settles what the rows allow. Without, heavy ones first, since they move the limit most.
    std::pair<int, int> undecided(const SpinBound& b) const {
        std::vector<double> weight(static_cast<std::size_t>(b.m), 1);
        if (!settings.rows)
            for (int i = 0; i < b.m; ++i)
                for (int j = 0; j < b.m; ++j) weight[i] += std::fabs(b.c[static_cast<std::size_t>(i) * b.m + j]);
        std::pair<int, int> pick{1, 0};
        double top = -inf;
        for (int i = 0; i < b.m; ++i)
            for (int j = 0; j < i; ++j) {
                const double v = (1 - std::min(1.0, std::fabs(b.at(i, j)))) * (weight[i] + weight[j]);
                if (v > top) top = v, pick = {i, j};
            }
        return pick;
    }

    // Lower the limit of a node until it is closed or no longer worth the time.
    bool close(Node& n, SpinBound& b, std::mt19937_64& random) {
        const int m = b.m;
        double scale = 0;
        for (double v : b.c) scale += std::fabs(v);
        scale /= m;
        if (scale == 0 || m <= few) {
            std::vector<signed char> s(static_cast<std::size_t>(m), 1);
            const double top = scale == 0 ? b.constant : b.enumerate(s);
            tell(n, s);
            n.bound = std::min(n.bound, top);
            return true;
        }
        const bool root = n.depth == 0;
        if (root) {
            b.alpha = 0.4 * scale / m;
            b.z.assign(static_cast<std::size_t>(m), 0);
            for (int i = 0; i < m; ++i) {
                double v = 0;
                for (int j = 0; j < m; ++j) v += std::fabs(b.c[static_cast<std::size_t>(i) * m + j]);
                b.z[i] = 0.5 * v;
            }
        }
        const double least = 1e-4 * scale / m;  // alpha: what remains of the smoothing is then tiny
        double tolerance = 0.1;
        std::vector<double> history;
        std::vector<signed char> s;
        for (int turn = 0; turn < 60 && !late(); ++turn) {
            const double limit = b.minimize(root ? 80 : 50, tolerance, enough());
            n.bound = std::min(n.bound, limit);
            if (n.bound < enough()) return true;
            if (turn % 3 == 0) {
                b.round(random, root ? 20 : 4, s);
                if (!s.empty()) tell(n, s);
                if (n.bound < enough()) return true;
            }
            history.push_back(limit);
            const std::size_t k = history.size();
            if (k >= 5) {
                // Would the limit get there at this pace, in about the time of two more nodes?
                const double gain = history[k - 4] - limit, need = limit - enough();
                if (gain * (root ? 4 : 2) < need) break;
            }
            b.drop_idle(1e-6 * scale / m);
            const int fresh = b.separate(static_cast<std::size_t>(6) * m, 0.03);
            if (fresh < 2 * m || turn % 2) b.alpha = std::max(least, 0.5 * b.alpha), tolerance = std::max(0.01, 0.8 * tolerance);
        }
        return false;
    }

    void work(int who) {
        SpinBound b;
        std::mt19937_64 random(settings.seed * 7919 + static_cast<std::uint64_t>(who));
        Node n;
        while (pop(who, n)) {
            load(n, b);
            b.evaluations = 0;
            const bool closed = close(n, b, random);
            ++nodes;
            evaluations += b.evaluations;
            draw(n, closed ? 2 : 1);
            if (!closed && !late()) {
                const auto [a, other] = undecided(b);
                Node one = child(n, b, a, other, 1), two = child(n, b, a, other, -1);
                push(std::move(one)), push(std::move(two));
            } else if (!closed) {
                push(std::move(n));  // time is up, and its limit still counts
            }
            std::lock_guard<std::mutex> lock(mutex_);
            doing_[who] = -inf;
            settle();
        }
    }
    void push(Node&& n) {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            n.id = ++ids_;
            heap_.push_back(std::move(n));
            std::push_heap(heap_.begin(), heap_.end(), Later{});
            open_count = static_cast<std::int64_t>(heap_.size());
        }
        wake_.notify_one();
    }
    bool pop(int who, Node& n) {
        std::unique_lock<std::mutex> lock(mutex_);
        ++idle_;
        while (true) {
            if (late()) { wake_.notify_all(); return false; }
            while (!heap_.empty()) {
                std::pop_heap(heap_.begin(), heap_.end(), Later{});
                n = std::move(heap_.back());
                heap_.pop_back();
                open_count = static_cast<std::int64_t>(heap_.size());
                if (n.bound < enough()) {  // and so are all the others
                    heap_.clear();
                    open_count = 0;
                    continue;
                }
                --idle_;
                doing_[who] = n.bound;
                return true;
            }
            if (idle_ == settings.threads) { wake_.notify_all(); return false; }
            wake_.wait_for(lock, std::chrono::milliseconds(20));
            if (idle_ == settings.threads && heap_.empty()) { wake_.notify_all(); return false; }
        }
    }
    void settle() {  // with mutex_ held
        double top = heap_.empty() ? -inf : heap_.front().bound;
        for (double v : doing_) top = std::max(top, v);
        bound = std::max(top, best.load());
    }
    void run() {
        began_ = Clock::now();
        Node root;
        root.size = n_;
        root.group.resize(static_cast<std::size_t>(n_));
        root.turn.assign(static_cast<std::size_t>(n_), 1);
        for (int i = 0; i < n_; ++i) root.group[i] = static_cast<std::int16_t>(i);
        doing_.assign(static_cast<std::size_t>(settings.threads), -inf);
        push(std::move(root));
        std::vector<std::thread> crew;
        for (int t = 1; t < settings.threads; ++t) crew.emplace_back([this, t] { work(t); });
        work(0);
        for (auto& t : crew) t.join();
        std::lock_guard<std::mutex> lock(mutex_);
        exhausted = heap_.empty() && !late();
        settle();
        finished = true;
    }
};
}  // namespace eiya
