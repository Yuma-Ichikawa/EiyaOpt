// Python interface of global optimization with nonlinear functions. Like the branch and cut, the
// search runs in its own threads, and Python asks for news.

#include "python.hpp"

#include <memory>
#include <new>

#include "core/spatial.hpp"

namespace {
using eiya::Spatial;
constexpr const char* kind = "eiyaopt.spatial";

void destroy(PyObject* capsule) { Handle<Spatial>::release(Handle<Spatial>::get(capsule, kind)); }

PyObject* start(PyObject*, PyObject* args) {
    eiya::Landscape land;
    eiya::Model& p = land.base;
    Spatial::Settings o;
    Py_ssize_t entries, count;
    unsigned long long seed;
    int draw;
    PyObject *starts, *index, *value, *cost, *lb, *ub, *lo, *hi, *allowed, *integral, *ops, *powers;
    if (!PyArg_ParseTuple(args, "iinnOOOOOOOOOOOOiKdddp", &p.n, &p.m, &entries, &count, &starts, &index,
                          &value, &cost, &lb, &ub, &lo, &hi, &allowed, &integral, &ops, &powers,
                          &o.threads, &seed, &o.seconds, &o.relative, &o.offset, &draw))
        return nullptr;
    if (p.n < 1 || p.m < 0 || o.threads < 1 || o.threads > 256) {
        PyErr_SetString(PyExc_ValueError, "invalid size");
        return nullptr;
    }
    o.seed = seed;
    o.draw = draw != 0;
    View v[12];
    std::vector<int> code;
    std::vector<double> power;
    try {
        if (!v[0].copy(starts, p.m + 1, p.rows.start) || !v[1].copy(index, entries, p.rows.index) ||
            !v[2].copy(value, entries, p.rows.value) || !v[3].copy(cost, p.n, p.cost) ||
            !v[4].copy(lb, p.n, p.lb) || !v[5].copy(ub, p.n, p.ub) || !v[6].copy(lo, p.m, p.lo) ||
            !v[7].copy(hi, p.m, p.hi) || !v[8].copy(allowed, p.m, p.allowed) ||
            !v[9].copy(integral, p.n, p.integral) || !v[10].copy(ops, 4 * count, code) ||
            !v[11].copy(powers, count, power))
            return nullptr;
        bool good = p.rows.start.front() == 0 && p.rows.start.back() == entries;
        for (int i = 0; i < p.m && good; ++i) good = p.rows.start[i] <= p.rows.start[i + 1];
        for (int j : p.rows.index) good &= j >= 0 && j < p.n;
        land.defines.assign(p.m, 0);
        std::vector<char> made(p.n, 0);
        for (Py_ssize_t k = 0; k < count && good; ++k) {
            const eiya::Curve c{static_cast<eiya::Op>(code[4 * k]), code[4 * k + 1], code[4 * k + 2],
                                code[4 * k + 3], power[k]};
            const bool sum = c.op == eiya::Op::affine;
            good = code[4 * k] >= 0 && code[4 * k] <= 8 && c.out >= 0 && c.out < p.n && c.a >= 0 &&
                   c.a < (sum ? p.m : p.n) && c.b >= 0 && c.b < p.n && !made[c.out];
            if (!good) break;
            made[c.out] = 1;
            if (sum) land.defines[c.a] = 1;
            land.curves.push_back(c);
        }
        if (!good) {
            PyErr_SetString(PyExc_ValueError, "invalid model");
            return nullptr;
        }
        for (int j = 0; j < p.n; ++j)
            if (!made[j]) land.free.push_back(j);
        auto search = std::make_unique<Spatial>(std::move(land), o);
        PyObject* capsule = PyCapsule_New(search.get(), kind, destroy);
        if (!capsule) return nullptr;
        search.release()->start();
        return capsule;
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
}

PyObject* poll(PyObject*, PyObject* capsule) {
    Spatial* s = Handle<Spatial>::get(capsule, kind);
    if (!s) return nullptr;
    std::deque<Spatial::Found> found;
    std::deque<Spatial::Report> drawn;
    // Read the flag first: what is found before the end is then not missed.
    const bool finished = s->finished;
    {
        std::lock_guard<std::mutex> lock(s->news_mutex);
        found.swap(s->found);
        drawn.swap(s->drawn);
    }
    PyObject* points = PyList_New(0);
    PyObject* boxes = PyList_New(0);
    if (!points || !boxes) return nullptr;
    for (const auto& f : found) {
        PyObject* x = PyBytes_FromStringAndSize(reinterpret_cast<const char*>(f.x.data()),
                                                static_cast<Py_ssize_t>(f.x.size() * sizeof(double)));
        PyObject* pair = Py_BuildValue("dN", f.value, x);
        PyList_Append(points, pair);
        Py_XDECREF(pair);
    }
    for (const auto& n : drawn) {
        PyObject* item = Py_BuildValue("LLidi", static_cast<long long>(n.id),
                                       static_cast<long long>(n.parent), n.depth, n.bound, n.state);
        PyList_Append(boxes, item);
        Py_XDECREF(item);
    }
    return Py_BuildValue(
        "{s:d,s:d,s:L,s:L,s:L,s:L,s:N,s:N,s:N,s:N,s:N,s:N}", "best", s->best.load(), "bound",
        s->bound.load(), "nodes", static_cast<long long>(s->nodes), "open",
        static_cast<long long>(s->open_count), "pivots", static_cast<long long>(s->pivots), "unproven",
        static_cast<long long>(s->unproven), "finished", PyBool_FromLong(finished), "exhausted",
        PyBool_FromLong(s->exhausted), "unlimited", PyBool_FromLong(s->unlimited), "endless", PyBool_FromLong(s->endless), "found", points, "drawn", boxes);
}

PyObject* stop(PyObject*, PyObject* capsule) {
    Spatial* s = Handle<Spatial>::get(capsule, kind);
    if (!s) return nullptr;
    s->stop = true;
    Py_RETURN_NONE;
}

PyMethodDef methods[] = {
    {"start", start, METH_VARARGS, "Start a search in the background and return a handle."},
    {"poll", poll, METH_O, "State of the search and everything new since the last call."},
    {"stop", stop, METH_O, "Ask the search to end."},
    {nullptr, nullptr, 0, nullptr},
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_spatial", "Global optimization over boxes.", -1,
                      methods, nullptr, nullptr, nullptr, nullptr};
}  // namespace

PyMODINIT_FUNC PyInit__spatial() { return PyModule_Create(&module); }
