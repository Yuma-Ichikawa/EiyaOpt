// Short round trips through all cities, for costs that are the same in both directions.
//
// 2-opt and Or-opt moves over lists of near cities, with a queue of cities worth another look.
// A local optimum is shaken by exchanging two neighbouring short segments, repaired, and kept if
// it is not longer (iterated local search, see Johnson and McGeoch, 1997).

#include "python.hpp"

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <random>

namespace {
using Cost = std::int64_t;

class Tour {
    int n_, k_;
    const std::vector<Cost>& cost_;
    const std::vector<int>& near_;
    std::vector<int> queue_;
    std::vector<char> waiting_;

    Cost d(int a, int b) const { return cost_[static_cast<std::size_t>(a) * n_ + b]; }
    int after(int c) const { const int p = at[c] + 1; return order[p == n_ ? 0 : p]; }
    int before(int c) const { const int p = at[c]; return order[p ? p - 1 : n_ - 1]; }
    void wake(int c) {
        if (!waiting_[c]) waiting_[c] = 1, queue_.push_back(c);
    }
    // Reverse the path from position i to position j, both included, along the tour.
    void reverse(int i, int j) {
        int inside = j - i;
        if (inside < 0) inside += n_;
        ++inside;
        if (2 * inside > n_) {  // the other side is shorter
            const int a = i;
            i = j + 1 == n_ ? 0 : j + 1;
            j = a ? a - 1 : n_ - 1;
            inside = n_ - inside;
        }
        for (int s = inside / 2; s > 0; --s) {
            const int a = order[i], b = order[j];
            order[i] = b, at[b] = i;
            order[j] = a, at[a] = j;
            if (++i == n_) i = 0;
            if (--j < 0) j = n_ - 1;
        }
    }

    bool two_opt(int a) {
        for (bool forward : {true, false}) {
            const int b = forward ? after(a) : before(a);
            const Cost old = d(a, b);
            for (int q = 0; q < k_; ++q) {
                const int c = near_[static_cast<std::size_t>(a) * k_ + q];
                const Cost gain = old - d(a, c);
                if (gain <= 0) break;
                const int e = forward ? after(c) : before(c);
                if (c == b || e == a) continue;
                const Cost change = gain + d(c, e) - d(b, e);
                if (change <= 0) continue;
                if (forward) reverse(at[b], at[c]); else reverse(at[c], at[b]);
                length -= change;
                wake(a), wake(b), wake(c), wake(e);
                return true;
            }
        }
        return false;
    }

    // Move a segment that starts at a next to one of its near cities.
    bool or_opt(int a) {
        for (bool forward : {true, false})
            for (int size = 1; size <= 3 && size < n_ - 3; ++size) {
                int last = a;
                for (int s = 1; s < size; ++s) last = forward ? after(last) : before(last);
                const int p = forward ? before(a) : after(a), next = forward ? after(last) : before(last);
                if (p == next) continue;
                const Cost removed = d(p, a) + d(last, next) - d(p, next);
                if (removed <= 0) continue;
                for (int q = 0; q < k_; ++q) {
                    const int c = near_[static_cast<std::size_t>(a) * k_ + q];
                    if (d(a, c) >= removed) break;
                    int offset = forward ? at[c] - at[a] : at[a] - at[c];
                    if (offset < 0) offset += n_;
                    if (offset < size) continue;  // inside the segment
                    for (int side : {0, 1}) {
                        const int e = side ? after(c) : before(c);
                        int other = forward ? at[e] - at[a] : at[a] - at[e];
                        if (other < 0) other += n_;
                        if (other < size) continue;
                        const Cost change = removed - d(a, c) - d(last, e) + d(c, e);
                        if (change <= 0) continue;
                        move(a, last, c, e, forward);
                        length -= change;
                        wake(p), wake(next), wake(a), wake(last), wake(c), wake(e);
                        return true;
                    }
                }
            }
        return false;
    }
    std::vector<int> scratch_, piece_;
    // Take the segment a..last out and put it between c and e, with a next to c.
    void move(int a, int last, int c, int e, bool forward) {
        piece_.clear();
        for (int v = a;; v = forward ? after(v) : before(v)) {
            piece_.push_back(v);
            if (v == last) break;
        }
        // Shift the cities between the segment and its new place by reversals of three paths.
        scratch_.clear();
        const bool c_first = after(c) == e;
        const int start = c_first ? c : e;
        for (int v : piece_) waiting_[v] |= 2;
        int v = start;
        scratch_.push_back(v);
        if (c_first) scratch_.insert(scratch_.end(), piece_.begin(), piece_.end());
        else scratch_.insert(scratch_.end(), piece_.rbegin(), piece_.rend());
        for (v = after(start); v != start; v = after(v))
            if (!(waiting_[v] & 2)) scratch_.push_back(v);
        for (int w : piece_) waiting_[w] &= 1;
        for (int i = 0; i < n_; ++i) order[i] = scratch_[i], at[scratch_[i]] = i;
    }

public:
    std::vector<int> order, at;
    Cost length = 0;

    Tour(int n, int k, const std::vector<Cost>& cost, const std::vector<int>& near, std::vector<int> start)
        : n_(n), k_(k), cost_(cost), near_(near), waiting_(n, 0), order(std::move(start)), at(n) {
        for (int i = 0; i < n; ++i) at[order[i]] = i;
        for (int i = 0; i < n; ++i) length += d(order[i], order[i + 1 == n ? 0 : i + 1]);
    }

    void settle() {
        for (std::size_t head = 0; head < queue_.size(); ++head) {
            const int c = queue_[head];
            waiting_[c] = 0;
            while (two_opt(c) || or_opt(c)) {}
        }
        queue_.clear();
    }

    void search(double seconds, std::uint64_t seed) {
        std::mt19937_64 random(seed);
        const auto began = std::chrono::steady_clock::now();
        for (int i = 0; i < n_; ++i) wake(order[i]);
        settle();
        if (n_ < 8) return;
        std::vector<int> best_order = order, best_at = at;
        Cost best = length;
        const int reach = std::min(50, (n_ - 2) / 3);
        for (long turn = 0;; ++turn) {
            if (turn % 64 == 0 &&
                std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() > seconds) break;
            // Exchange the paths p+1..p+s and p+s+1..p+s+t.
            const int p = static_cast<int>(random() % n_), s = 1 + static_cast<int>(random() % reach);
            const int t = 1 + static_cast<int>(random() % reach);
            auto place = [&](int i) { return (p + i) % n_; };
            const int a = order[p], b = order[place(1)], c = order[place(s)], e = order[place(s + 1)];
            const int f = order[place(s + t)], g = order[place(s + t + 1)];
            if (g == a) continue;
            length += d(a, e) + d(f, b) + d(c, g) - d(a, b) - d(c, e) - d(f, g);
            scratch_.clear();
            for (int i = s + 1; i <= s + t; ++i) scratch_.push_back(order[place(i)]);
            for (int i = 1; i <= s; ++i) scratch_.push_back(order[place(i)]);
            for (int i = 0; i < s + t; ++i) order[place(i + 1)] = scratch_[i], at[scratch_[i]] = place(i + 1);
            for (int v : {a, b, c, e, f, g}) wake(v);
            settle();
            if (length <= best) {
                if (length < best || turn % 8 == 0) best_order = order, best_at = at, best = length;
                else order = best_order, at = best_at, length = best;
            } else {
                order = best_order, at = best_at, length = best;
            }
        }
        order = best_order, at = best_at, length = best;
    }
};

PyObject* improve(PyObject*, PyObject* args) {
    int n, k;
    double seconds;
    unsigned long long seed;
    PyObject *cost, *near, *start;
    if (!PyArg_ParseTuple(args, "iiOOOdK", &n, &k, &cost, &near, &start, &seconds, &seed)) return nullptr;
    if (n < 5 || k < 1 || k >= n || n > 20000) {
        PyErr_SetString(PyExc_ValueError, "invalid size");
        return nullptr;
    }
    View v[3];
    std::vector<Cost> c;
    std::vector<int> list, order;
    if (!v[0].copy(cost, static_cast<Py_ssize_t>(n) * n, c) || !v[1].copy(near, static_cast<Py_ssize_t>(n) * k, list) ||
        !v[2].copy(start, n, order))
        return nullptr;
    std::vector<char> seen(n, 0);
    bool good = true;
    for (int x : order) good = good && x >= 0 && x < n && !seen[x]++;
    for (int x : list) good = good && x >= 0 && x < n;
    if (!good) {
        PyErr_SetString(PyExc_ValueError, "the start is not a round trip");
        return nullptr;
    }
    Cost length = 0;
    Py_BEGIN_ALLOW_THREADS
    Tour tour(n, k, c, list, std::move(order));
    tour.search(seconds, seed);
    order = std::move(tour.order);
    length = tour.length;
    Py_END_ALLOW_THREADS
    return Py_BuildValue("Ly#", static_cast<long long>(length), reinterpret_cast<const char*>(order.data()),
                         static_cast<Py_ssize_t>(order.size() * sizeof(int)));
}

PyMethodDef methods[] = {
    {"improve", improve, METH_VARARGS, "Shorten a round trip for some time. Returns its length and order."},
    {nullptr, nullptr, 0, nullptr},
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_tour", "EiyaOpt round trips.", -1,
                      methods, nullptr, nullptr, nullptr, nullptr};
}  // namespace

PyMODINIT_FUNC PyInit__tour() { return PyModule_Create(&module); }
