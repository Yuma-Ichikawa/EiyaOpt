// Python interface of the search for a selection. It runs in its own threads, and Python asks
// for news.

#include "python.hpp"

#include <memory>
#include <new>

#include "core/selection_search.hpp"

namespace {
using eiya::Selection;
constexpr const char* kind = "eiyaopt.selection";

void destroy(PyObject* capsule) { Handle<Selection>::release(Handle<Selection>::get(capsule, kind)); }

PyObject* start(PyObject*, PyObject* args) {
    eiya::Pairs p;
    Selection::Settings o;
    unsigned long long seed;
    int draw;
    PyObject *rest, *alone, *cx, *cz, *low, *high, *state, *rows, *lo, *hi;
    if (!PyArg_ParseTuple(args, "iiOOOOOOOOOOiKdddp", &p.n, &p.m, &rest, &alone, &cx, &cz, &low, &high, &state,
                          &rows, &lo, &hi, &o.threads, &seed, &o.seconds, &o.relative, &o.offset, &draw))
        return nullptr;
    if (p.n < 1 || p.n > 20000 || p.m < 0 || o.threads < 1 || o.threads > 256) {
        PyErr_SetString(PyExc_ValueError, "invalid size");
        return nullptr;
    }
    o.seed = seed;
    o.draw = draw != 0;
    const Py_ssize_t n = p.n, m = p.m;
    View v[10];
    try {
        if (!v[0].copy(rest, n * n, p.rest) || !v[1].copy(alone, n, p.alone) || !v[2].copy(cx, n, p.cx) ||
            !v[3].copy(cz, n, p.cz) || !v[4].copy(low, n, p.low) || !v[5].copy(high, n, p.high) ||
            !v[6].copy(state, n, p.state) || !v[7].copy(rows, m * 2 * n, p.rows) || !v[8].copy(lo, m, p.lo) ||
            !v[9].copy(hi, m, p.hi))
            return nullptr;
        auto search = std::make_unique<Selection>(std::move(p), o);
        PyObject* capsule = PyCapsule_New(search.get(), kind, destroy);
        if (!capsule) return nullptr;
        search.release()->start();
        return capsule;
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
}

PyObject* poll(PyObject*, PyObject* capsule) {
    Selection* s = Handle<Selection>::get(capsule, kind);
    if (!s) return nullptr;
    std::deque<Selection::Found> found;
    std::deque<Selection::Report> drawn;
    const bool finished = s->finished;  // first, so that nothing found before the end is missed
    {
        std::lock_guard<std::mutex> lock(s->news_mutex);
        found.swap(s->found);
        drawn.swap(s->drawn);
    }
    PyObject* points = PyList_New(0);
    PyObject* nodes = PyList_New(0);
    if (!points || !nodes) return nullptr;
    for (const auto& f : found) {
        PyObject* item = Py_BuildValue(
            "dy#y#", f.value, reinterpret_cast<const char*>(f.x.data()), static_cast<Py_ssize_t>(f.x.size() * sizeof(double)),
            reinterpret_cast<const char*>(f.z.data()), static_cast<Py_ssize_t>(f.z.size()));
        PyList_Append(points, item);
        Py_XDECREF(item);
    }
    for (const auto& n : drawn) {
        PyObject* item = Py_BuildValue("LLidi", static_cast<long long>(n.id), static_cast<long long>(n.parent),
                                       n.depth, n.bound, n.state);
        PyList_Append(nodes, item);
        Py_XDECREF(item);
    }
    return Py_BuildValue("{s:d,s:d,s:L,s:L,s:L,s:L,s:N,s:N,s:N,s:N}", "best", s->best.load(), "bound", s->bound.load(),
                         "nodes", static_cast<long long>(s->nodes), "turns", static_cast<long long>(s->turns), "open",
                         static_cast<long long>(s->open_count), "unproven", static_cast<long long>(s->unproven), "finished", PyBool_FromLong(finished), "exhausted",
                         PyBool_FromLong(s->exhausted), "found", points, "drawn", nodes);
}

PyObject* stop(PyObject*, PyObject* capsule) {
    Selection* s = Handle<Selection>::get(capsule, kind);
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
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_selection", "EiyaOpt search for selections.", -1,
                      methods, nullptr, nullptr, nullptr, nullptr};
}  // namespace

PyMODINIT_FUNC PyInit__selection() { return PyModule_Create(&module); }
