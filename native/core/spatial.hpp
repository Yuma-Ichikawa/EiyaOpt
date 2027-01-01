// Global optimization with nonlinear functions: branch and bound over boxes.
//
// In a box every function lies between straight lines, so a linear program gives a bound. Where
// its solution breaks a function, a line of the convex envelope is added, and when that no longer
// helps the box is divided. Boxes shrink by propagating bounds through rows and functions, and
// local search supplies the solutions. Bounds go through Rigor, and all lines carry the rounding
// errors of their computation.
#pragma once

#include <condition_variable>
#include <deque>
#include <memory>
#include <mutex>
#include <queue>
#include <thread>

#include "climb.hpp"
#include "composites.hpp"
#include "curvature.hpp"
#include "rigor.hpp"
#include "shrink.hpp"
#include "switches.hpp"

namespace eiya {

struct Box {
    Bounds b;
    double bound = -inf;
    int depth = 0, split = -1;  // the variable whose division made this box
    std::int64_t id = 0, parent = 0;
    std::shared_ptr<const std::vector<Line>> lines;
    std::shared_ptr<const std::vector<Plane>> planes;
    bool convex = false;
};

class Spatial {
public:
    struct Settings {
        int threads = 1;
        std::uint64_t seed = 0;
        double seconds = 1e9, relative = 1e-6, absolute = 1e-7;
        double offset = 0;  // constant of the goal, which counts for relative distances
        bool draw = false;
    };
    struct Found { std::vector<double> x; double value; };
    struct Report { std::int64_t id, parent; int depth, state; double bound; };

    Landscape land;
    Settings settings;
    Switches switches;
    std::atomic<bool> stop{false};
    std::mutex news_mutex;
    std::deque<Found> found;
    std::deque<Report> drawn;
    std::atomic<std::int64_t> nodes{0}, unproven{0}, pivots{0}, open_count{0};
    std::atomic<double> best{inf}, bound{-inf};
    std::atomic<bool> finished{false}, exhausted{false}, endless{false}, unlimited{false};

    Spatial(Landscape l, Settings s) : land(std::move(l)), settings(s), switches(land) { trace(), lattice(), records_.resize(land.base.n); }
    ~Spatial() { halt(); }
    void start() { main_ = std::thread([this] { run(); }); }
    void halt() {
        stop = true;
        wake_.notify_all();
        if (main_.joinable()) main_.join();
    }

private:
    // The decisions behind every variable, as long as they are few.
    static constexpr std::size_t few = 12;
    std::vector<double> base_;  // the variable takes values base + k only, or NaN
    void lattice() {
        base_.assign(land.base.n, NAN);
        for (int j : land.free)
            if (land.base.integral[j]) base_[j] = 0;
        const Sparse& rows = land.base.rows;
        for (const Curve& c : land.curves) {
            if (c.op != Op::affine) continue;
            double at = -land.base.lo[c.a];
            for (int e = rows.begin(c.a); e < rows.end(c.a); ++e)
                if (rows.index[e] != c.out)
                    at += rows.value[e] == std::floor(rows.value[e]) ? rows.value[e] * base_[rows.index[e]] : NAN;
            base_[c.out] = at;
        }
    }
    std::vector<std::vector<int>> behind_;
    void trace() {
        behind_.resize(land.base.n);
        for (int j : land.free) behind_[j] = {j};
        const Sparse& rows = land.base.rows;
        for (const Curve& c : land.curves) {
            std::vector<int> all;
            bool lost = false;
            auto add = [&](int j) {
                if (behind_[j].empty()) lost = true;
                all.insert(all.end(), behind_[j].begin(), behind_[j].end());
            };
            if (c.op == Op::affine) {
                for (int e = rows.begin(c.a); e < rows.end(c.a); ++e)
                    if (rows.index[e] != c.out) add(rows.index[e]);
            } else {
                add(c.a);
                if (c.op == Op::product) add(c.b);
            }
            std::sort(all.begin(), all.end());
            all.erase(std::unique(all.begin(), all.end()), all.end());
            if (lost || all.size() > few) all.clear();
            behind_[c.out] = std::move(all);
        }
    }
    // How much of the open gap the division of a variable has closed so far.
    struct Record { double sum = 0; int count = 0; };
    std::mutex record_mutex_;
    std::vector<Record> records_;
    void learn(int j, double share) {
        std::lock_guard<std::mutex> lock(record_mutex_);
        records_[j].sum += std::min(1.0, std::max(0.0, share));
        ++records_[j].count;
    }
    Record record(int j) {
        std::lock_guard<std::mutex> lock(record_mutex_);
        return records_[j];
    }
    struct Later {
        bool operator()(const Box& a, const Box& b) const { return a.bound > b.bound; }
    };
    std::thread main_;
    std::mutex mutex_;
    std::condition_variable wake_;
    std::vector<Box> heap_;  // smallest bound first
    std::vector<Box> deep_;  // last in, first out, once the heap has filled its memory
    double deep_low_ = inf;  // no bound in deep_ is below this
    std::vector<double> doing_;
    int idle_ = 0;
    std::int64_t ids_ = 1;
    double lost_ = inf;  // smallest bound of boxes that were given up
    std::vector<double> champion_;
    Clock::time_point began_;

    bool late() const { return stop || seconds_since(began_) > settings.seconds; }
    double cutoff() const {
        const double v = best.load(std::memory_order_relaxed);
        return std::isfinite(v) ? v - room(v) : inf;
    }
    double room(double v) const { return std::max(settings.absolute, settings.relative * std::fabs(v + settings.offset)); }
    void draw(const Box& n, int state) {
        if (!settings.draw) return;
        std::lock_guard<std::mutex> lock(news_mutex);
        if (drawn.size() < 4000) drawn.push_back({n.id, n.parent, n.depth, state, n.bound});
    }
    void offer(const std::vector<double>& x) {
        const double v = land.cost(x);
        std::lock_guard<std::mutex> lock(news_mutex);
        if (v >= best.load()) return;
        best = v;
        champion_ = x;
        found.push_back({x, v});
        if (endless && v < -1e20) unlimited = true, stop = true;
    }

    struct Worker;
    void run();
    void roots(Worker& w, Bounds& b);
    void tidy(const Bounds& b);
    void starts(Worker& w, const Bounds& b, int from, int step, int count);
    double reach(Worker& w, const Bounds& b, int j, double sign, int rounds = 40);
    void tighten(Worker& w);
    std::shared_ptr<const Bounds> known_;  // limits that hold for every box
    std::int64_t review_ = 200;
    std::shared_ptr<const Bounds> known() {
        std::lock_guard<std::mutex> lock(news_mutex);
        return known_;
    }
    void push(Box&& n);
    bool pop(int who, Box& n);
    void settle();
};

inline void Spatial::push(Box&& n) {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        n.id = ++ids_;
        draw(n, 0);
        if (heap_.size() * land.base.n < 40'000'000) {
            heap_.push_back(std::move(n));
            std::push_heap(heap_.begin(), heap_.end(), Later());
        } else {
            deep_low_ = std::min(deep_low_, n.bound);
            deep_.push_back(std::move(n));
        }
        open_count = static_cast<std::int64_t>(heap_.size() + deep_.size());
    }
    wake_.notify_one();
}

inline void Spatial::settle() {  // with mutex_ held
    double low = lost_;
    for (double v : doing_) low = std::min(low, v);
    if (!heap_.empty()) low = std::min(low, heap_.front().bound);
    if (!deep_.empty()) low = std::min(low, deep_low_);
    if (low == inf) return;
    if (low > bound.load()) bound = std::min(low, best.load());
}

inline bool Spatial::pop(int who, Box& n) {
    std::unique_lock<std::mutex> lock(mutex_);
    doing_[who] = inf;
    ++idle_;
    settle();
    while (heap_.empty() && deep_.empty()) {
        if (idle_ == settings.threads || late()) {
            if (idle_ == settings.threads && !late()) exhausted = true;
            wake_.notify_all();
            return false;
        }
        wake_.wait_for(lock, std::chrono::milliseconds(20));
    }
    if (late()) return false;
    if (!deep_.empty()) {
        n = std::move(deep_.back());
        deep_.pop_back();
        if (deep_.empty()) deep_low_ = inf;
    } else {
        std::pop_heap(heap_.begin(), heap_.end(), Later());
        n = std::move(heap_.back());
        heap_.pop_back();
    }
    doing_[who] = n.bound;
    --idle_;
    open_count = static_cast<std::int64_t>(heap_.size() + deep_.size());
    return true;
}

}  // namespace eiya

#include "spatial_root.hpp"
#include "spatial_worker.hpp"

namespace eiya {

inline void Spatial::run() {
    began_ = Clock::now();
    settings.threads = std::max(1, settings.threads);
    land.base.finish();
    doing_.assign(settings.threads, inf);
    Worker first(*this, 0);
    Bounds b{land.base.lb, land.base.ub};
    const bool some = first.shrinker.shrink(b, 60);
    if (some) roots(first, b);
    if (!some || b.lb.empty()) {
        exhausted = true;
        finished = true;
        return;
    }
    Box root;
    root.b = b;
    push(std::move(root));
    std::vector<std::thread> threads;
    const int count = 8 + 2 * static_cast<int>(std::min<std::size_t>(40, land.free.size()));
    for (int i = 0; i < settings.threads; ++i)
        threads.emplace_back([this, i, count, &b] {
            Worker w(*this, i);
            w.root = b;
            // One thread bounds the root at once, the others look for solutions first.
            if (i > 0 || settings.threads == 1) starts(w, b, i, settings.threads, count);
            Box n, next;
            long picked = 0;
            while (pop(i, n)) {
                // Without a solution every thread goes deep. Later one in sixteen does.
                const bool dive = !std::isfinite(best.load()) || ++picked % 16 == 0;
                while (w.handle(std::move(n), next, dive) && !late()) n = std::move(next);
                if (i == 0 && nodes > review_) {
                    tighten(w);
                    review_ = 4 * nodes;
                }
            }
        });
    for (auto& t : threads) t.join();
    if (!late() && !champion_.empty() && land.base.m > 0) tidy(b);
    {
        std::lock_guard<std::mutex> lock(mutex_);
        settle();
        if (exhausted && unproven == 0) bound = std::isfinite(best.load()) ? std::max(bound.load(), cutoff()) : inf;
    }
    finished = true;
}

}  // namespace eiya
