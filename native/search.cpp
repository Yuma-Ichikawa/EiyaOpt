// Native weighted constraint search for MILP.
//
// It takes plain buffers, runs without the GIL and returns after a time slice, so that several
// Python threads can search with different seeds and exchange solutions in between. It follows the tight-move scheme with constraint weights of
// Lin et al., "Local-MIP" (2024), and Luteberget & Sartor, "Feasibility Jump" (2022).
#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <limits>
#include <new>
#include <vector>

namespace {
using Clock = std::chrono::steady_clock;
// A large finite sentinel, because the kernel is compiled with finite-math assumptions.
constexpr double kInf = 1e300;
inline bool finite(double v) { return v < 1e299 && v > -1e299; }

struct Random {
    std::uint64_t s[2];
    explicit Random(std::uint64_t seed) {
        for (auto& v : s) {
            seed += 0x9e3779b97f4a7c15ULL;
            std::uint64_t z = seed;
            z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
            z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
            v = z ^ (z >> 31);
        }
    }
    std::uint64_t next() {  // xoroshiro128+
        const std::uint64_t a = s[0];
        std::uint64_t b = s[1];
        const std::uint64_t out = a + b;
        b ^= a;
        s[0] = ((a << 24) | (a >> 40)) ^ b ^ (b << 16);
        s[1] = (b << 37) | (b >> 27);
        return out;
    }
    int below(int n) { return static_cast<int>(((next() >> 32) * static_cast<std::uint64_t>(n)) >> 32); }
    double unit() { return static_cast<double>(next() >> 11) * 0x1.0p-53; }
};

struct Deadline {
    Clock::time_point end;
    explicit Deadline(double seconds)
        : end(Clock::now() + std::chrono::duration_cast<Clock::duration>(
                                 std::chrono::duration<double>(seconds))) {}
    bool passed() const { return Clock::now() >= end; }
};

struct Mip {
    int rows, cols;
    const std::int64_t *rstart, *cstart;
    const std::int32_t *rindex, *cindex;
    const double *rvalue, *cvalue;
    const double *lower, *upper;  // rows
    const double *lb, *ub;
    const unsigned char* integral;
    const double* cost;
};

class MipSearch {
  public:
    MipSearch(const Mip& m, double* x, std::uint64_t seed)
        : m(m), x(x), rng(seed), activity(m.rows), weight(m.rows, 1.0), where(m.rows, -1),
          blockUp(m.cols, 0), blockDown(m.cols, 0) {
        for (int j = 0; j < m.cols; ++j)
            if (m.cost[j] != 0)
                priced.push_back(j);
    }

    // Search for points with cost below cutoff - margin. Returns the best cost found.
    double run(double cutoff, double margin, double seconds, const volatile unsigned char* halt,
               std::int64_t& steps) {
        const Deadline deadline(seconds);
        std::vector<double> best;
        double record = cutoff;
        reset();
        std::int64_t step = 0, idle = 0;
        while (true) {
            if ((step & 31) == 0 && (*halt || deadline.passed()))
                break;
            ++step;
            if (violated.empty()) {
                improve(step);
                refresh();
                if (violated.empty() && objective < record) {
                    record = objective;
                    best.assign(x, x + m.cols);
                    idle = 0;
                }
                target = record - margin;
                if (priced.empty() && !best.empty())
                    break;
                if (violated.empty() && objective <= target)
                    continue;
            }
            if (++idle > 200000) {
                // Start again from the best point with fresh weights.
                if (!best.empty())
                    std::copy(best.begin(), best.end(), x);
                std::fill(weight.begin(), weight.end(), 1.0);
                price = 1.0;
                for (int c = 0; c < std::max(1, m.cols / 50); ++c)
                    scatter(rng.below(m.cols));
                reset();
                idle = 0;
            }
            Move move = violated.empty() ? pricedMove(step) : tightMove(step);
            if (move.column >= 0 && move.score > 0) {
                apply(move.column, move.delta, step);
                continue;
            }
            // Local minimum: make the unsatisfied rows more important, then step anyway.
            if (rng.unit() < 0.0003) {
                for (int i = 0; i < m.rows; ++i)
                    if (where[i] < 0 && weight[i] > 1)
                        weight[i] -= 1;
            } else {
                for (int i : violated)
                    weight[i] += 1;
                if (violated.empty())
                    price += 1;
            }
            if (!violated.empty()) {
                const int row = violated[rng.below(static_cast<int>(violated.size()))];
                move = Move{};
                consider(row, step, 60, move);
            }
            if (move.column >= 0)
                apply(move.column, move.delta, step);
            if ((step & 0x3ffff) == 0)
                refresh();
        }
        if (!best.empty())
            std::copy(best.begin(), best.end(), x);
        steps = step;
        return best.empty() ? kInf : record;
    }

  private:
    struct Move {
        int column = -1;
        double delta = 0, score = -kInf;
    };
    static constexpr double tolerance = 1e-7;
    const Mip& m;
    double* x;
    Random rng;
    std::vector<double> activity, weight;
    std::vector<int> violated, where, priced;
    std::vector<std::int64_t> blockUp, blockDown;
    double objective = 0, target = kInf, price = 1.0;

    double excess(int i, double a) const {
        return std::max(0.0, std::max(m.lower[i] - a, a - m.upper[i]));
    }
    double slack(int i) const {
        double scale = 1.0;
        if (finite(m.upper[i])) scale = std::max(scale, std::fabs(m.upper[i]));
        if (finite(m.lower[i])) scale = std::max(scale, std::fabs(m.lower[i]));
        return tolerance * std::min(scale, 10.0);
    }
    void mark(int i) {
        const bool bad = excess(i, activity[i]) > slack(i);
        if (bad && where[i] < 0) {
            where[i] = static_cast<int>(violated.size());
            violated.push_back(i);
        } else if (!bad && where[i] >= 0) {
            const int last = violated.back();
            violated[where[i]] = last;
            where[last] = where[i];
            violated.pop_back();
            where[i] = -1;
        }
    }
    void refresh() {
        objective = 0;
        for (int j = 0; j < m.cols; ++j)
            objective += m.cost[j] * x[j];
        for (int i = 0; i < m.rows; ++i) {
            double a = 0;
            for (auto k = m.rstart[i]; k < m.rstart[i + 1]; ++k)
                a += m.rvalue[k] * x[m.rindex[k]];
            activity[i] = a;
            mark(i);
        }
    }
    void reset() {
        violated.clear();
        std::fill(where.begin(), where.end(), -1);
        for (int j = 0; j < m.cols; ++j) {
            if (m.integral[j]) x[j] = std::rint(x[j]);
            x[j] = std::min(std::max(x[j], m.lb[j]), m.ub[j]);
        }
        refresh();
    }
    void scatter(int j) {
        if (finite(m.lb[j]) && finite(m.ub[j])) {
            const double v = m.lb[j] + rng.unit() * (m.ub[j] - m.lb[j]);
            x[j] = m.integral[j] ? std::rint(v) : v;
        }
    }
    void apply(int j, double delta, std::int64_t step) {
        x[j] += delta;
        if (m.integral[j]) x[j] = std::rint(x[j]);
        objective += m.cost[j] * delta;
        for (auto k = m.cstart[j]; k < m.cstart[j + 1]; ++k) {
            const int i = m.cindex[k];
            activity[i] += m.cvalue[k] * delta;
            mark(i);
        }
        // Forbid the way back for a few steps.
        (delta > 0 ? blockDown : blockUp)[j] = step + 3 + rng.below(10);
    }
    double score(int j, double delta) const {
        double total = 0;
        for (auto k = m.cstart[j]; k < m.cstart[j + 1]; ++k) {
            const int i = m.cindex[k];
            const double before = excess(i, activity[i]);
            const double after = excess(i, activity[i] + m.cvalue[k] * delta);
            const double tol = slack(i);
            if (before > tol)
                total += after <= tol ? weight[i] : after < before ? 0.5 * weight[i]
                       : after > before ? -0.5 * weight[i] : 0;
            else if (after > tol)
                total -= weight[i];
        }
        if (m.cost[j] != 0 && finite(target)) {
            const double change = m.cost[j] * delta;
            if (objective > target)
                total += objective + change <= target ? price : change < 0 ? 0.5 * price
                       : -0.5 * price;
            else if (objective + change > target)
                total -= price;
        }
        return total;
    }
    void offer(int j, double delta, std::int64_t step, Move& best) {
        if (m.integral[j]) delta = std::rint(delta);
        const double next = std::min(std::max(x[j] + delta, m.lb[j]), m.ub[j]);
        delta = next - x[j];
        if (std::fabs(delta) < 1e-12 || (delta > 0 ? blockUp : blockDown)[j] > step)
            return;
        const double s = score(j, delta);
        if (s > best.score || (s == best.score && (rng.next() & 1)))
            best = Move{j, delta, s};
    }
    // Moves that satisfy the given row exactly.
    void consider(int i, std::int64_t step, int samples, Move& best) {
        const auto begin = m.rstart[i], size = m.rstart[i + 1] - begin;
        if (!size) return;
        const bool high = activity[i] > m.upper[i];
        const double need = high ? m.upper[i] - activity[i] : m.lower[i] - activity[i];
        const auto count = std::min<std::int64_t>(size, samples);
        const auto offset = size > samples ? rng.below(static_cast<int>(size)) : 0;
        for (std::int64_t c = 0; c < count; ++c) {
            const auto k = begin + (offset + c) % size;
            const int j = m.rindex[k];
            double delta = need / m.rvalue[k];
            if (m.integral[j])
                delta = delta > 0 ? std::ceil(delta - 1e-9) : std::floor(delta + 1e-9);
            offer(j, delta, step, best);
        }
    }
    Move tightMove(std::int64_t step) {
        Move best;
        const int count = std::min<int>(static_cast<int>(violated.size()), 8);
        for (int c = 0; c < count; ++c)
            consider(violated[rng.below(static_cast<int>(violated.size()))], step, 40, best);
        return best;
    }
    // All rows hold but the objective is not good enough yet.
    Move pricedMove(std::int64_t step) {
        Move best;
        if (priced.empty()) return best;
        const int count = std::min<int>(static_cast<int>(priced.size()), 60);
        for (int c = 0; c < count; ++c) {
            const int j = priced[rng.below(static_cast<int>(priced.size()))];
            double delta = (target - objective) / m.cost[j];
            if (m.integral[j])
                delta = delta > 0 ? std::ceil(delta - 1e-9) : std::floor(delta + 1e-9);
            if (!finite(delta)) delta = m.cost[j] > 0 ? -1 : 1;
            offer(j, delta, step, best);
            if (m.integral[j]) offer(j, m.cost[j] > 0 ? -1 : 1, step, best);
        }
        return best;
    }
    // Improve the objective as far as the rows allow, one variable at a time.
    void improve(std::int64_t) {
        const int size = static_cast<int>(priced.size());
        if (!size) return;
        const int offset = rng.below(size);
        for (int c = 0; c < size; ++c) {
            const int j = priced[(offset + c) % size];
            const double sign = m.cost[j] > 0 ? -1.0 : 1.0;
            double room = sign > 0 ? m.ub[j] - x[j] : x[j] - m.lb[j];
            for (auto k = m.cstart[j]; k < m.cstart[j + 1] && room > 0; ++k) {
                const int i = m.cindex[k];
                const double rate = m.cvalue[k] * sign;
                const double limit = rate > 0 ? m.upper[i] - activity[i] : m.lower[i] - activity[i];
                room = std::min(room, std::max(0.0, limit / rate));
            }
            if (!finite(room)) continue;
            if (m.integral[j]) room = std::floor(room + 1e-9);
            if (room <= 1e-9) continue;
            const double delta = sign * room;
            x[j] += delta;
            objective += m.cost[j] * delta;
            for (auto k = m.cstart[j]; k < m.cstart[j + 1]; ++k)
                activity[m.cindex[k]] += m.cvalue[k] * delta;
        }
    }
};

// A typed view of a contiguous Python buffer.
template <class T>
struct View {
    Py_buffer buffer{};
    bool held = false;
    bool take(PyObject* object, Py_ssize_t count, bool writable = false) {
        const int flags = writable ? PyBUF_CONTIG : PyBUF_CONTIG_RO;
        if (PyObject_GetBuffer(object, &buffer, flags) != 0) return false;
        held = true;
        if (buffer.itemsize != static_cast<Py_ssize_t>(sizeof(T)) ||
            buffer.len != count * static_cast<Py_ssize_t>(sizeof(T))) {
            PyErr_SetString(PyExc_ValueError, "buffer has the wrong type or length");
            return false;
        }
        return true;
    }
    T* data() const { return static_cast<T*>(buffer.buf); }
    ~View() {
        if (held) PyBuffer_Release(&buffer);
    }
};

struct ReleaseGIL {
    PyThreadState* saved = PyEval_SaveThread();
    ~ReleaseGIL() { PyEval_RestoreThread(saved); }
};

bool sparse(const std::int64_t* start, const std::int32_t* index, int major, int minor,
            Py_ssize_t entries) {
    if (start[0] != 0 || start[major] != entries) return false;
    for (int i = 0; i < major; ++i)
        if (start[i] > start[i + 1]) return false;
    for (Py_ssize_t k = 0; k < entries; ++k)
        if (index[k] < 0 || index[k] >= minor) return false;
    return true;
}

PyObject* py_mip(PyObject*, PyObject* args) {
    Mip m{};
    Py_ssize_t entries;
    PyObject *rs, *ri, *rv, *cs, *ci, *cv, *lo, *hi, *lb, *ub, *flag, *cost, *point, *halt;
    double cutoff, margin, seconds;
    unsigned long long seed;
    if (!PyArg_ParseTuple(args, "iinOOOOOOOOOOOOOdddKO", &m.rows, &m.cols, &entries, &rs, &ri, &rv,
                          &cs, &ci, &cv, &lo, &hi, &lb, &ub, &flag, &cost, &point, &cutoff,
                          &margin, &seconds, &seed, &halt))
        return nullptr;
    if (m.rows < 0 || m.cols < 1 || entries < 0 || !(seconds > 0)) {
        PyErr_SetString(PyExc_ValueError, "invalid size or time");
        return nullptr;
    }
    View<std::int64_t> a, d;
    View<std::int32_t> b, e;
    View<double> c, f, g, h, k, l, q, x;
    View<unsigned char> t, z;
    if (!a.take(rs, m.rows + 1) || !b.take(ri, entries) || !c.take(rv, entries) ||
        !d.take(cs, m.cols + 1) || !e.take(ci, entries) || !f.take(cv, entries) ||
        !g.take(lo, m.rows) || !h.take(hi, m.rows) || !k.take(lb, m.cols) || !l.take(ub, m.cols) ||
        !t.take(flag, m.cols) || !q.take(cost, m.cols) || !x.take(point, m.cols, true) || !z.take(halt, 1))
        return nullptr;
    if (!sparse(a.data(), b.data(), m.rows, m.cols, entries) ||
        !sparse(d.data(), e.data(), m.cols, m.rows, entries)) {
        PyErr_SetString(PyExc_ValueError, "invalid matrix");
        return nullptr;
    }
    m.rstart = a.data(), m.rindex = b.data(), m.rvalue = c.data();
    m.cstart = d.data(), m.cindex = e.data(), m.cvalue = f.data();
    m.lower = g.data(), m.upper = h.data(), m.lb = k.data(), m.ub = l.data();
    m.integral = t.data(), m.cost = q.data();
    double found = kInf;
    std::int64_t steps = 0;
    try {
        ReleaseGIL unlocked;
        MipSearch search(m, x.data(), seed);
        found = search.run(cutoff, margin, seconds, z.data(), steps);
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
    return Py_BuildValue("dL", found, static_cast<long long>(steps));
}

PyMethodDef methods[] = {
    {"mip", py_mip, METH_VARARGS, "Weighted search for one time slice. Updates the point in place."},
    {nullptr, nullptr, 0, nullptr},
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_search", "EiyaOpt native local search.", -1, methods,
                      nullptr, nullptr, nullptr, nullptr};
}  // namespace

PyMODINIT_FUNC PyInit__search() { return PyModule_Create(&module); }
