// Exact 0-1 knapsack via an expanding core around the fractional solution.
// See Pisinger (1997), doi:10.1287/opre.45.5.758 for the core algorithm family.
// No third-party solver code is linked or included here.
#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <limits>
#include <new>
#include <numeric>
#include <vector>

#if defined(_MSC_VER) && !defined(__clang__)
#include <__msvc_int128.hpp>
using Wide = std::_Signed128;
#else
using Wide = __int128;
#endif

namespace {
using Number = long long;
using Clock = std::chrono::steady_clock;
constexpr Number max_coefficient = 1'000'000'000'000LL;
constexpr int max_items = 200'000;

// Input caps imply totals <= 2e17. Products of totals and individual
// coefficients require at most 99 signed bits including subtraction.
struct Item {
    Number weight, profit;
    int id;
};

struct State {
    Number weight, profit;
    int trace;
};

struct Flip {
    int prior, id;
};

struct Answer {
    std::vector<unsigned char> bits;
    Number bound = 0;
    bool optimal = true;
    const char* method = "native-reduction";
};

struct MemoryLimit {};
constexpr size_t max_frontier = 1u << 20;
constexpr size_t max_trace = 1u << 23;

bool denser(const Item& a, const Item& b) {
    const Wide lhs = Wide(a.profit) * b.weight;
    const Wide rhs = Wide(b.profit) * a.weight;
    if (lhs != rhs)
        return lhs > rhs;
    return a.weight != b.weight ? a.weight < b.weight : a.id < b.id;
}

struct Timer {
    Clock::time_point start;
    double seconds;
    bool expired() const {
        return std::chrono::duration<double>(Clock::now() - start).count() >= seconds;
    }
};

// For p = w + d, seek a witness saturating the cardinality bound. The
// incumbent contains the first k items. Swapping equal numbers across the
// cut preserves cardinality, so the sum of distances to the cut must equal
// the weight deficit. With d < 0 all distances and the deficit are reversed.
// Hash collisions can hide a witness, but never certify a suboptimal point.
bool fill_by_exchange(const std::vector<Item>& items, int k, Number deficit,
                      int sign, Timer timer, Answer& answer) {
    const int n = static_cast<int>(items.size());
    if (k == 0 || k == n || deficit <= 0)
        return false;
    const Number cut = items[k].weight;
    std::vector<Number> left, right;
    for (int i = k - 1; i >= 0; --i) {
        Number distance = sign * (cut - items[i].weight);
        if (distance > deficit)
            break;
        left.push_back(distance);
    }
    for (int i = k; i < n; ++i) {
        Number distance = sign * (items[i].weight - cut);
        if (distance > deficit)
            break;
        right.push_back(distance);
    }

    struct Exchange {
        Number total = -1;
        int a = -1, b = -1, c = -1;
    };
    auto commit = [&](Exchange from, Exchange to) {
        for (int i = 0; i < n; ++i)
            answer.bits[items[i].id] = i < k;
        for (int i : {from.a, from.b, from.c})
            if (i >= 0)
                answer.bits[items[k - 1 - i].id] = 0;
        for (int j : {to.a, to.b, to.c})
            if (j >= 0)
                answer.bits[items[k + j].id] = 1;
        return true;
    };
    int i = 0, j = static_cast<int>(right.size()) - 1;
    while (i < static_cast<int>(left.size()) && j >= 0) {
        const Number value = left[i] + right[j];
        if (value == deficit)
            return commit({left[i], i}, {right[j], j});
        if (value < deficit)
            ++i;
        else
            --j;
    }
    for (int count : {2, 3}) {
        if (std::min(left.size(), right.size()) < static_cast<size_t>(count) || timer.expired())
            break;
        const int limit = count == 2 ? 600 : 112;
        const int m = std::min(limit, static_cast<int>(left.size()));
        const int entries = count == 2 ? m * (m - 1) / 2 : m * (m - 1) * (m - 2) / 6;
        int bits = 6;
        while ((1 << bits) < entries)
            ++bits;
        std::vector<Exchange> slots(1 << bits);
        auto index = [bits](Number key) {
            return (std::uint64_t(key) * 0x9e3779b97f4a7c15ULL) >> (64 - bits);
        };
        auto enumerate = [&](const std::vector<Number>& side, auto visit) {
            const int size = std::min(limit, static_cast<int>(side.size()));
            for (int a = 0; a < size && !timer.expired(); ++a) {
                for (int b = a + 1; b < size && side[a] + side[b] <= deficit; ++b) {
                    const Number sum = side[a] + side[b];
                    if (count == 2) {
                        if (visit(Exchange{sum, a, b}))
                            return true;
                    } else {
                        for (int c = b + 1; c < size && sum + side[c] <= deficit; ++c)
                            if (visit(Exchange{sum + side[c], a, b, c}))
                                return true;
                    }
                }
            }
            return false;
        };
        enumerate(left, [&](Exchange x) {
            slots[index(x.total)] = x;
            return false;
        });
        if (enumerate(right, [&](Exchange y) {
                const Number wanted = deficit - y.total;
                const Exchange x = slots[index(wanted)];
                return x.total == wanted && commit(x, y);
            }))
            return true;
    }
    return false;
}

void maximize(std::vector<Item>& items, Number capacity, Timer timer, Answer& answer) {
    Number fixed = 0, gcd_w = 0, gcd_p = 0;
    auto end = std::remove_if(items.begin(), items.end(), [&](const Item& a) {
        if (a.profit <= 0 || a.weight > capacity)
            return true;
        if (a.weight == 0) {
            fixed += a.profit;
            answer.bits[a.id] = 1;
            return true;
        }
        gcd_w = std::gcd(gcd_w, a.weight);
        gcd_p = std::gcd(gcd_p, a.profit);
        return false;
    });
    items.erase(end, items.end());
    answer.bound = fixed;
    if (items.empty())
        return;
    if (timer.expired()) {
        answer.optimal = false;
        for (const Item& a : items)
            answer.bound += a.profit;
        return;
    }

    capacity /= gcd_w;
    for (Item& a : items) {
        a.weight /= gcd_w;
        a.profit /= gcd_p;
    }
    std::sort(items.begin(), items.end(), denser);

    const int n = static_cast<int>(items.size());
    State prefix{0, 0, -1};
    int split = 0;
    while (split < n && prefix.weight + items[split].weight <= capacity) {
        const Item a = items[split++];
        answer.bits[a.id] = 1;
        prefix.weight += a.weight;
        prefix.profit += a.profit;
    }
    if (split == n) {
        answer.bound = fixed + gcd_p * prefix.profit;
        return;
    }
    const Item pivot = items[split];
    const Wide residual = Wide(capacity - prefix.weight) * pivot.profit;
    Number upper = prefix.profit + static_cast<Number>(residual / pivot.weight);

    // With p = w + d and d >= 0, density ordering sorts by increasing
    // weight. No solution can select more than 'split' items. With d < 0
    // the order is reversed and beating the prefix requires >= split+1.
    const Number d = pivot.profit - pivot.weight;
    const bool affine = std::all_of(items.begin(), items.end(), [d](const Item& a) {
        return a.profit - a.weight == d;
    });
    if (affine)
        upper = std::min(upper, std::max(prefix.profit, capacity + d * (split + (d < 0))));

    // Complete the greedy incumbent. Keep a snapshot of the prefix, since
    // every search state is encoded as a chain of flips relative to it.
    const auto base = answer.bits;
    Number best = prefix.profit, used = prefix.weight;
    for (int i = split + 1; i < n && used < capacity; ++i) {
        const Item a = items[i];
        if (used + a.weight <= capacity) {
            used += a.weight;
            best += a.profit;
            answer.bits[a.id] = 1;
        }
    }
    if (best == upper) {
        answer.bound = fixed + gcd_p * best;
        return;
    }
    if (affine && !timer.expired()) {
        const int k = split + (d < 0);
        const Number slack = capacity - prefix.weight;
        // For subset sum there is no cardinality penalty. A smaller
        // starting set widens the pool of possible exchanges if slack is tiny.
        if (fill_by_exchange(items, k, d < 0 ? pivot.weight - slack : slack,
                             d < 0 ? -1 : 1, timer, answer)
            || (d == 0 && k > 1 && !timer.expired() &&
                fill_by_exchange(items, k - 1, slack + items[k - 1].weight, 1, timer, answer))) {
            answer.method = "native-exchange";
            answer.bound = fixed + gcd_p * upper;
            return;
        }
    }

    answer.method = "native-core-dp";
    int best_trace = -1;
    std::vector<State> frontier{prefix}, next;
    std::vector<Flip> history;
    history.reserve(256);
    int left = split, right = split;
    Number removable = prefix.weight;
    bool remove = false;

    // At the LP multiplier p*/w*, a flip costs |p_i w* - w_i p*|.
    // The sum of these nonnegative costs cannot exceed the LP slack over
    // the next integer improvement. This proves individual variable fixings.
    auto can_flip = [&](const Item& a, bool deletion) {
        const Wide delta = Wide(a.profit) * pivot.weight - Wide(a.weight) * pivot.profit;
        return (deletion ? delta : -delta)
            <= residual + Wide(prefix.profit - best - 1) * pivot.weight;
    };

    auto finish = [&](bool optimal) {
        answer.optimal = optimal;
        answer.bound = fixed + gcd_p * (optimal ? best : upper);
        if (best_trace >= 0) {
            answer.bits = base;
            for (int t = best_trace; t >= 0; t = history[t].prior)
                answer.bits[history[t].id] ^= 1;
        }
    };

    while (!frontier.empty()) {
        if (timer.expired())
            return finish(false);
        while (left && !can_flip(items[left - 1], true))
            removable -= items[--left].weight;
        while (right < n && !can_flip(items[right], false))
            ++right;
        if (!left && right == n)
            break;

        const bool deletion = (remove && left) || right == n;
        const Item a = deletion ? items[--left] : items[right++];
        remove = !deletion;
        if (deletion)
            removable -= a.weight;
        const Number dw = deletion ? -a.weight : a.weight;
        const Number dp = deletion ? -a.profit : a.profit;

        // Remaining additions have density <= the next right-hand density.
        // Remaining removals cost >= the next left-hand density. If slack is
        // negative, a removal is required. In either sign regime the same
        // linear dual inequality bounds all completions of this state.
        auto promising = [&](const State& s) {
            const bool overweight = s.weight > capacity;
            if (overweight ? (!left || s.weight > capacity + removable) : right == n)
                return false;
            const Item& edge = overweight ? items[left - 1] : items[right];
            return Wide(s.profit - best - 1) * edge.weight
                + Wide(capacity - s.weight) * edge.profit >= 0;
        };

        // Merge the sorted frontier with its translated copy. An earlier
        // state of equal or larger profit dominates every later one, since
        // the unprocessed items are identical for both states.
        next.clear();
        const size_t count = frontier.size();
        next.reserve(std::min(2 * count, max_frontier));
        Number record = std::numeric_limits<Number>::min();
        size_t i = 0, j = 0;
        while (i < count || j < count) {
            if (((i + j) & 0x3fff) == 0x3fff && timer.expired())
                return finish(false);
            const bool flip = i == count || (j < count && (
                frontier[j].weight + dw < frontier[i].weight ||
                (frontier[j].weight + dw == frontier[i].weight &&
                 frontier[j].profit + dp > frontier[i].profit)));
            State s = flip ? frontier[j++] : frontier[i++];
            if (flip) {
                s.weight += dw;
                s.profit += dp;
            }
            if (s.profit <= record)
                continue;
            record = s.profit;
            const bool improvement = s.weight <= capacity && s.profit > best;
            if (improvement)
                best = s.profit;
            const bool keep = promising(s);
            if (!keep && !improvement)
                continue;
            if (flip) {
                if (history.size() >= max_trace)
                    throw MemoryLimit{};
                history.push_back({s.trace, a.id});
                s.trace = static_cast<int>(history.size()) - 1;
            }
            if (improvement) {
                best_trace = s.trace;
                if (best == upper)
                    return finish(true);
            }
            if (keep) {
                if (next.size() >= max_frontier)
                    throw MemoryLimit{};
                next.push_back(s);
            }
        }
        frontier.swap(next);
    }
    finish(true);
}

struct ReleaseGIL {
    PyThreadState* saved = PyEval_SaveThread();
    ~ReleaseGIL() { PyEval_RestoreThread(saved); }
};

bool read_number(PyObject* obj, Number minimum, Number& dest) {
    if (PyLong_CheckExact(obj)) {
        dest = PyLong_AsLongLong(obj);
        if (PyErr_Occurred())
            PyErr_Clear();
        else if (minimum <= dest && dest <= max_coefficient)
            return true;
    }
    PyErr_SetString(PyExc_ValueError, "invalid integer coefficient or capacity");
    return false;
}

PyObject* solve(PyObject*, PyObject* args) {
    Timer timer{Clock::now(), 0};
    PyObject *weights, *profits, *cap;
    if (!PyArg_ParseTuple(args, "OOOd", &weights, &profits, &cap, &timer.seconds))
        return nullptr;
    if (!PyList_CheckExact(weights) || !PyList_CheckExact(profits) ||
        PyList_GET_SIZE(weights) != PyList_GET_SIZE(profits) ||
        PyList_GET_SIZE(weights) > max_items || !std::isfinite(timer.seconds) ||
        timer.seconds <= 0) {
        PyErr_SetString(PyExc_ValueError, "invalid knapsack input dimensions or time limit");
        return nullptr;
    }
    Number capacity;
    if (!read_number(cap, 0, capacity))
        return nullptr;
    const int n = static_cast<int>(PyList_GET_SIZE(weights));
    Answer answer;
    try {
        answer.bits.resize(n);
        std::vector<Item> items(n);
        for (int i = 0; i < n; ++i) {
            if (!read_number(PyList_GET_ITEM(weights, i), 0, items[i].weight) ||
                !read_number(PyList_GET_ITEM(profits, i), -max_coefficient, items[i].profit))
                return nullptr;
            items[i].id = i;
        }
        ReleaseGIL unlocked;
        maximize(items, capacity, timer, answer);
    } catch (const MemoryLimit&) {
        Py_RETURN_NONE;
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    } catch (...) {
        PyErr_SetString(PyExc_RuntimeError, "unexpected native knapsack error");
        return nullptr;
    }
    PyObject* values = PyList_New(n);
    if (!values)
        return nullptr;
    for (int i = 0; i < n; ++i) {
        PyObject* bit = PyLong_FromLong(answer.bits[i]);
        if (!bit) {
            Py_DECREF(values);
            return nullptr;
        }
        PyList_SET_ITEM(values, i, bit);
    }
    return Py_BuildValue("NOLs", values, answer.optimal ? Py_True : Py_False,
                         answer.bound, answer.method);
}

PyMethodDef methods[] = {
    {"solve", solve, METH_VARARGS, "Solve a validated binary knapsack."},
    {nullptr, nullptr, 0, nullptr},
};
PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_knapsack", "EiyaOpt exact binary knapsack kernel.", -1, methods,
    nullptr, nullptr, nullptr, nullptr
};
}  // namespace

PyMODINIT_FUNC PyInit__knapsack() { return PyModule_Create(&module); }
