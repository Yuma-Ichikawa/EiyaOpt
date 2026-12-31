// Exact maximum weight clique and heuristic graph coloring on bitset graphs.
//
// clique: branch and bound in the style of San Segundo's BBMC. The bound colors the remaining
// vertices and splits their weights between color classes (Babel 1994, Tavares 2015), which is
// the usual greedy coloring if all weights are equal.
// color: DSATUR (Brelaz 1979), then TabuCol (Hertz and de Werra 1987) with one color fewer.

#include <Python.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <new>
#include <random>
#include <vector>

#if defined(_MSC_VER)
#include <intrin.h>
#endif

namespace {
using Clock = std::chrono::steady_clock;
using Word = std::uint64_t;
using Weight = std::int64_t;

inline int lowest(Word w) {
#if defined(_MSC_VER)
    unsigned long i;
    _BitScanForward64(&i, w);
    return static_cast<int>(i);
#else
    return __builtin_ctzll(w);
#endif
}

struct Timer {
    Clock::time_point end;
    int ticks = 0;
    bool over = false;
    explicit Timer(double seconds)
        : end(Clock::now() + std::chrono::duration_cast<Clock::duration>(
                                 std::chrono::duration<double>(seconds))) {}
    bool expired(int every) {
        if (!over && ++ticks >= every) {
            ticks = 0;
            over = Clock::now() >= end;
        }
        return over;
    }
};

struct Graph {
    int n = 0, words = 0;
    std::vector<Word> bits;
    Graph(int size, const Word* source) : n(size), words((size + 63) / 64) {
        bits.assign(source, source + static_cast<std::size_t>(n) * words);
    }
    const Word* row(int v) const { return bits.data() + static_cast<std::size_t>(v) * words; }
    bool edge(int u, int v) const { return row(u)[v >> 6] >> (v & 63) & 1; }
};

struct Clique {
    int n, words;
    std::vector<int> name;     // new number -> original vertex
    std::vector<Word> bits;    // renumbered adjacency
    std::vector<Weight> weight;
    std::vector<int> current, best;
    Weight best_weight = 0;
    Timer timer;
    struct Level {
        std::vector<Word> rest, uncolored, candidates;
        std::vector<Weight> left, bound;
        std::vector<int> order;
    };
    std::vector<Level> levels;

    Clique(const Graph& g, const Weight* w, double seconds)
        : n(g.n), words(g.words), timer(seconds) {
        // Repeatedly remove the vertex of least degree. The last ones get the low numbers.
        std::vector<int> degree(n, 0);
        std::vector<char> gone(n, 0);
        for (int v = 0; v < n; ++v) {
            for (int u = 0; u < n; ++u) degree[v] += g.edge(v, u);
        }
        name.assign(n, 0);
        for (int place = n - 1; place >= 0; --place) {
            int pick = -1;
            for (int v = 0; v < n; ++v)
                if (!gone[v] && (pick < 0 || w[v] < w[pick] ||
                                 (w[v] == w[pick] && degree[v] < degree[pick])))
                    pick = v;
            gone[pick] = 1;
            name[place] = pick;
            for (int u = 0; u < n; ++u) degree[u] -= g.edge(pick, u);
        }
        bits.assign(static_cast<std::size_t>(n) * words, 0);
        weight.resize(n);
        for (int i = 0; i < n; ++i) {
            weight[i] = w[name[i]];
            for (int j = 0; j < n; ++j)
                if (g.edge(name[i], name[j]))
                    bits[static_cast<std::size_t>(i) * words + (j >> 6)] |= Word{1} << (j & 63);
        }
    }
    const Word* row(int v) const { return bits.data() + static_cast<std::size_t>(v) * words; }

    // Vertices whose weight is used up, each with the bound reached at that moment. A vertex
    // that is left out cannot improve the best clique together with the ones before it.
    void order(Level& level, Weight target) {
        level.order.clear();
        level.bound.clear();
        level.uncolored = level.rest;
        for (int k = 0; k < words; ++k)
            for (Word w = level.rest[k]; w; w &= w - 1) {
                const int v = 64 * k + lowest(w);
                level.left[v] = weight[v];
            }
        Weight total = 0;
        std::vector<int> members;
        for (;;) {
            level.candidates = level.uncolored;
            members.clear();
            Weight least = 0;
            for (int k = 0; k < words; ++k)
                while (level.candidates[k]) {
                    const int v = 64 * k + lowest(level.candidates[k]);
                    if (members.empty() || level.left[v] < least) least = level.left[v];
                    members.push_back(v);
                    const Word* near = row(v);
                    level.candidates[k] &= ~(Word{1} << (v & 63));
                    for (int i = k; i < words; ++i) level.candidates[i] &= ~near[i];
                }
            if (members.empty()) return;
            total += least;
            for (int v : members)
                if ((level.left[v] -= least) == 0) {
                    level.uncolored[v >> 6] &= ~(Word{1} << (v & 63));
                    if (total > target) {
                        level.order.push_back(v);
                        level.bound.push_back(total);
                    }
                }
        }
    }

    void expand(int depth, Weight value) {
        if (timer.expired(256)) return;
        Level& level = levels[depth];
        order(level, best_weight - value);
        for (int i = static_cast<int>(level.order.size()) - 1; i >= 0; --i) {
            if (value + level.bound[i] <= best_weight) return;
            const int v = level.order[i];
            current.push_back(v);
            const Weight now = value + weight[v];
            const Word* near = row(v);
            Level& next = levels[depth + 1];
            Word any = 0;
            for (int k = 0; k < words; ++k) any |= next.rest[k] = level.rest[k] & near[k];
            if (now > best_weight) {
                best_weight = now;
                best = current;
            }
            if (any) expand(depth + 1, now);
            current.pop_back();
            level.rest[v >> 6] &= ~(Word{1} << (v & 63));
            if (timer.over) return;
        }
    }

    bool run() {
        levels.resize(n + 2);
        for (Level& level : levels) {
            level.rest.assign(words, 0);
            level.uncolored.assign(words, 0);
            level.candidates.assign(words, 0);
            level.left.assign(n, 0);
        }
        for (int v = 0; v < n; ++v)
            if (weight[v] > 0) levels[0].rest[v >> 6] |= Word{1} << (v & 63);
        expand(0, 0);
        return !timer.over;
    }
};

struct Coloring {
    const Graph& g;
    std::vector<std::vector<int>> near;
    explicit Coloring(const Graph& graph) : g(graph), near(graph.n) {
        for (int v = 0; v < g.n; ++v)
            for (int u = 0; u < g.n; ++u)
                if (g.edge(v, u)) near[v].push_back(u);
    }

    int dsatur(std::vector<int>& color) const {
        color.assign(g.n, -1);
        std::vector<std::vector<char>> seen(g.n);
        std::vector<int> saturation(g.n, 0);
        int used = 0;
        for (int step = 0; step < g.n; ++step) {
            int pick = -1;
            for (int v = 0; v < g.n; ++v)
                if (color[v] < 0 &&
                    (pick < 0 || saturation[v] > saturation[pick] ||
                     (saturation[v] == saturation[pick] && near[v].size() > near[pick].size())))
                    pick = v;
            int c = 0;
            while (c < static_cast<int>(seen[pick].size()) && seen[pick][c]) ++c;
            color[pick] = c;
            used = std::max(used, c + 1);
            for (int u : near[pick]) {
                if (static_cast<int>(seen[u].size()) <= c) seen[u].resize(c + 1, 0);
                if (!seen[u][c]) seen[u][c] = 1, ++saturation[u];
            }
        }
        return used;
    }

    // Recolor conflicting vertices until none is left, or time or patience ends.
    bool tabu(std::vector<int>& color, int k, Timer& timer, std::mt19937_64& random) const {
        const int n = g.n;
        std::vector<int> count(static_cast<std::size_t>(n) * k, 0);
        std::vector<std::int64_t> until(static_cast<std::size_t>(n) * k, 0);
        for (int v = 0; v < n; ++v)
            if (color[v] >= k) color[v] = static_cast<int>(random() % k);
        for (int v = 0; v < n; ++v)
            for (int u : near[v]) ++count[static_cast<std::size_t>(v) * k + color[u]];
        std::int64_t conflicts = 0;
        for (int v = 0; v < n; ++v) conflicts += count[static_cast<std::size_t>(v) * k + color[v]];
        conflicts /= 2;
        std::int64_t least = conflicts;
        for (std::int64_t step = 1; conflicts; ++step) {
            if (timer.expired(16)) return false;
            int best_delta = 1 << 30, vertex = -1, target = -1, ties = 0, critical = 0;
            for (int v = 0; v < n; ++v) {
                const int* row = count.data() + static_cast<std::size_t>(v) * k;
                const int here = row[color[v]];
                if (!here) continue;
                ++critical;
                for (int c = 0; c < k; ++c) {
                    if (c == color[v]) continue;
                    const int delta = row[c] - here;
                    if (delta > best_delta) continue;
                    if (until[static_cast<std::size_t>(v) * k + c] > step &&
                        conflicts + delta >= least)
                        continue;
                    if (delta < best_delta) ties = 0, best_delta = delta;
                    if (random() % ++ties == 0) vertex = v, target = c;
                }
            }
            if (vertex < 0) continue;
            const int old = color[vertex];
            until[static_cast<std::size_t>(vertex) * k + old] =
                step + static_cast<int>(random() % 10) + critical * 6 / 10;
            color[vertex] = target;
            conflicts += best_delta;
            least = std::min(least, conflicts);
            for (int u : near[vertex]) {
                --count[static_cast<std::size_t>(u) * k + old];
                ++count[static_cast<std::size_t>(u) * k + target];
            }
        }
        return true;
    }
};

struct ReleaseGIL {
    PyThreadState* saved = PyEval_SaveThread();
    ~ReleaseGIL() { PyEval_RestoreThread(saved); }
};

struct Bytes {
    Py_buffer buffer{};
    bool held = false;
    bool take(PyObject* object, std::size_t size) {
        if (PyObject_GetBuffer(object, &buffer, PyBUF_CONTIG_RO) != 0) return false;
        held = true;
        if (static_cast<std::size_t>(buffer.len) == size) return true;
        PyErr_SetString(PyExc_ValueError, "buffer has the wrong length");
        return false;
    }
    ~Bytes() {
        if (held) PyBuffer_Release(&buffer);
    }
};

PyObject* list_of(const std::vector<int>& values) {
    PyObject* out = PyList_New(static_cast<Py_ssize_t>(values.size()));
    for (std::size_t i = 0; out && i < values.size(); ++i)
        PyList_SetItem(out, static_cast<Py_ssize_t>(i), PyLong_FromLong(values[i]));
    return out;
}

bool sizes(int n, double seconds) {
    if (n >= 1 && n <= 20000 && seconds > 0 && seconds < 1e9) return true;
    PyErr_SetString(PyExc_ValueError, "invalid size or time");
    return false;
}

PyObject* py_clique(PyObject*, PyObject* args) {
    int n;
    double seconds;
    PyObject *matrix, *weights;
    if (!PyArg_ParseTuple(args, "iOOd", &n, &matrix, &weights, &seconds) || !sizes(n, seconds))
        return nullptr;
    Bytes a, w;
    if (!a.take(matrix, static_cast<std::size_t>(n) * ((n + 63) / 64) * sizeof(Word)) ||
        !w.take(weights, static_cast<std::size_t>(n) * sizeof(Weight)))
        return nullptr;
    std::vector<int> members;
    Weight value = 0;
    bool done = false;
    try {
        ReleaseGIL unlocked;
        const Graph g(n, static_cast<const Word*>(a.buffer.buf));
        Clique search(g, static_cast<const Weight*>(w.buffer.buf), seconds);
        done = search.run();
        value = search.best_weight;
        for (int v : search.best) members.push_back(search.name[v]);
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
    return Py_BuildValue("LNO", static_cast<long long>(value), list_of(members),
                         done ? Py_True : Py_False);
}

PyObject* py_color(PyObject*, PyObject* args) {
    int n, goal;
    double seconds;
    unsigned long long seed;
    PyObject* matrix;
    if (!PyArg_ParseTuple(args, "iOidK", &n, &matrix, &goal, &seconds, &seed) ||
        !sizes(n, seconds))
        return nullptr;
    Bytes a;
    if (!a.take(matrix, static_cast<std::size_t>(n) * ((n + 63) / 64) * sizeof(Word)))
        return nullptr;
    std::vector<int> best;
    int used = 0;
    try {
        ReleaseGIL unlocked;
        const Graph g(n, static_cast<const Word*>(a.buffer.buf));
        const Coloring search(g);
        used = search.dsatur(best);
        Timer timer(seconds);
        std::mt19937_64 random(seed);
        while (used > std::max(goal, 1)) {
            std::vector<int> trial = best;
            if (!search.tabu(trial, used - 1, timer, random)) break;
            best = trial;
            --used;
        }
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
    return Py_BuildValue("iN", used, list_of(best));
}

PyMethodDef methods[] = {
    {"clique", py_clique, METH_VARARGS,
     "clique(n, adjacency, weights, seconds) -> weight, members, proven"},
    {"color", py_color, METH_VARARGS,
     "color(n, adjacency, goal, seconds, seed) -> number of colors, color of each vertex"},
    {nullptr, nullptr, 0, nullptr},
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_graph", "EiyaOpt cliques and colorings.", -1,
                      methods, nullptr, nullptr, nullptr, nullptr};
}  // namespace

PyMODINIT_FUNC PyInit__graph() { return PyModule_Create(&module); }
