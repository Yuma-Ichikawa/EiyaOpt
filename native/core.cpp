// Python interface of the branch and cut solver in native/core. The search runs in its own
// threads. Python starts it, asks for news from time to time, and can stop it.

#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include <cstring>
#include <memory>
#include <new>

#include "core/search.hpp"

namespace {
using eiya::Search;

struct View {
    Py_buffer buffer{};
    bool held = false;
    ~View() { if (held) PyBuffer_Release(&buffer); }
    template <class T>
    bool copy(PyObject* object, Py_ssize_t count, std::vector<T>& out) {
        if (PyObject_GetBuffer(object, &buffer, PyBUF_CONTIG_RO) != 0) return false;
        held = true;
        if (buffer.len != count * static_cast<Py_ssize_t>(sizeof(T))) {
            PyErr_SetString(PyExc_ValueError, "buffer has the wrong length");
            return false;
        }
        const T* data = static_cast<const T*>(buffer.buf);
        out.assign(data, data + count);
        return true;
    }
};

void destroy(PyObject* capsule) {
    auto* search = static_cast<Search*>(PyCapsule_GetPointer(capsule, "eiyaopt.search"));
    Py_BEGIN_ALLOW_THREADS
    delete search;
    Py_END_ALLOW_THREADS
}

Search* get(PyObject* capsule) {
    return static_cast<Search*>(PyCapsule_GetPointer(capsule, "eiyaopt.search"));
}

PyObject* start(PyObject*, PyObject* args) {
    eiya::Model p;
    eiya::Options o;
    Py_ssize_t entries;
    unsigned long long seed;
    int draw;
    PyObject *starts, *index, *value, *cost, *lb, *ub, *lo, *hi, *allowed, *integral, *pool;
    if (!PyArg_ParseTuple(args, "iinOOOOOOOOOOOdiKdp", &p.n, &p.m, &entries, &starts, &index, &value,
                          &cost, &lb, &ub, &lo, &hi, &allowed, &integral, &pool, &p.step, &o.threads, &seed,
                          &o.seconds, &draw))
        return nullptr;
    if (!PyList_Check(pool)) {
        PyErr_SetString(PyExc_TypeError, "the pool must be a list");
        return nullptr;
    }
    if (p.n < 1 || p.m < 0 || o.threads < 1 || o.threads > 256) {
        PyErr_SetString(PyExc_ValueError, "invalid size");
        return nullptr;
    }
    o.seed = seed;
    o.draw = draw != 0;
    View v[10];
    try {
        if (!v[0].copy(starts, p.m + 1, p.rows.start) || !v[1].copy(index, entries, p.rows.index) ||
            !v[2].copy(value, entries, p.rows.value) || !v[3].copy(cost, p.n, p.cost) ||
            !v[4].copy(lb, p.n, p.lb) || !v[5].copy(ub, p.n, p.ub) || !v[6].copy(lo, p.m, p.lo) ||
            !v[7].copy(hi, p.m, p.hi) || !v[8].copy(integral, p.n, p.integral) ||
            !v[9].copy(allowed, p.m, p.allowed))
            return nullptr;
        // The pool is a list of (index bytes, value bytes, right-hand side).
        for (Py_ssize_t k = 0; k < PyList_Size(pool); ++k) {
            const char *at, *what;
            Py_ssize_t size, width;
            eiya::Cut c;
            if (!PyArg_ParseTuple(PyList_GetItem(pool, k), "y#y#d", &at, &size, &what, &width, &c.hi))
                return nullptr;
            const auto count = static_cast<std::size_t>(size) / sizeof(int);
            if (count * sizeof(double) != static_cast<std::size_t>(width) || count == 0) continue;
            c.index.resize(count);
            c.value.resize(count);
            std::memcpy(c.index.data(), at, count * sizeof(int));
            std::memcpy(c.value.data(), what, count * sizeof(double));
            bool inside = true;
            for (int j : c.index) inside &= j >= 0 && j < p.n;
            if (inside) p.pool.push_back(std::move(c));
        }
        bool good = p.rows.start.front() == 0 && p.rows.start.back() == entries;
        for (int i = 0; i < p.m && good; ++i) good = p.rows.start[i] <= p.rows.start[i + 1];
        for (int j : p.rows.index) good &= j >= 0 && j < p.n;
        if (!good) {
            PyErr_SetString(PyExc_ValueError, "invalid matrix");
            return nullptr;
        }
        auto search = std::make_unique<Search>(std::move(p), o);
        PyObject* capsule = PyCapsule_New(search.get(), "eiyaopt.search", destroy);
        if (!capsule) return nullptr;
        search.release()->start();
        return capsule;
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
}

PyObject* poll(PyObject*, PyObject* capsule) {
    Search* s = get(capsule);
    if (!s) return nullptr;
    std::deque<eiya::Found> found;
    std::deque<eiya::NodeReport> drawn;
    // Read the flag first: what is found before the end is then not missed.
    const bool finished = s->finished;
    {
        std::lock_guard<std::mutex> lock(s->news_mutex);
        found.swap(s->found);
        drawn.swap(s->drawn);
    }
    PyObject* points = PyList_New(0);
    PyObject* nodes = PyList_New(0);
    if (!points || !nodes) return nullptr;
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
        PyList_Append(nodes, item);
        Py_XDECREF(item);
    }
    return Py_BuildValue(
        "{s:d,s:d,s:L,s:L,s:L,s:L,s:L,s:i,s:L,s:N,s:N,s:N,s:N,s:N,s:N}", "best", s->best.load(), "bound",
        s->bound.load(), "nodes", static_cast<long long>(s->nodes), "pivots",
        static_cast<long long>(s->pivots), "open", static_cast<long long>(s->open()), "cuts",
        static_cast<long long>(s->cuts), "unproven", static_cast<long long>(s->unproven), "rounds",
        s->rounds.load(), "focus", static_cast<long long>(s->focus), "finished",
        PyBool_FromLong(finished), "exhausted", PyBool_FromLong(s->exhausted), "unsuitable",
        PyBool_FromLong(s->unsuitable), "rigorous",
        PyBool_FromLong(!s->rounded), "found", points, "drawn", nodes);
}

PyObject* offer(PyObject*, PyObject* args) {
    PyObject* capsule;
    double value;
    if (!PyArg_ParseTuple(args, "Od", &capsule, &value)) return nullptr;
    Search* s = get(capsule);
    if (!s) return nullptr;
    s->offer(value);
    Py_RETURN_NONE;
}

PyObject* stop(PyObject*, PyObject* capsule) {
    Search* s = get(capsule);
    if (!s) return nullptr;
    s->stop = true;
    Py_RETURN_NONE;
}

PyMethodDef methods[] = {
    {"start", start, METH_VARARGS, "Start a search in the background and return a handle."},
    {"poll", poll, METH_O, "State of the search and everything new since the last call."},
    {"offer", offer, METH_VARARGS, "Tell the search the value of a known solution."},
    {"stop", stop, METH_O, "Ask the search to end."},
    {nullptr, nullptr, 0, nullptr},
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_core", "EiyaOpt branch and cut.", -1,
                      methods, nullptr, nullptr, nullptr, nullptr};
}  // namespace

PyMODINIT_FUNC PyInit__core() { return PyModule_Create(&module); }
