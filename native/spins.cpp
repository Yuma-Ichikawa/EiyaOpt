// Python interface of the search over signs. It runs in its own threads, and Python asks for news.

#include "python.hpp"

#include <memory>
#include <new>

#include "core/spins.hpp"

namespace {
using eiya::Spins;
constexpr const char* kind = "eiyaopt.spins";

void destroy(PyObject* capsule) { Handle<Spins>::release(Handle<Spins>::get(capsule, kind)); }

PyObject* start(PyObject*, PyObject* args) {
    int n, rows, draw;
    double constant;
    unsigned long long seed;
    PyObject *matrix, *first;
    Spins::Settings o;
    if (!PyArg_ParseTuple(args, "iOdOiKdddpp", &n, &matrix, &constant, &first, &o.threads, &seed, &o.seconds, &o.unit,
                          &o.tolerance, &rows, &draw))
        return nullptr;
    if (n < 2 || n > 2000 || o.threads < 1 || o.threads > 256) {
        PyErr_SetString(PyExc_ValueError, "invalid size");
        return nullptr;
    }
    o.seed = seed;
    o.rows = rows != 0;
    o.draw = draw != 0;
    View v[2];
    std::vector<double> c;
    std::vector<signed char> s;
    const Py_ssize_t size = PyObject_Length(first);
    if (size < 0 || !v[0].copy(matrix, static_cast<Py_ssize_t>(n) * n, c) || !v[1].copy(first, size ? n : 0, s)) return nullptr;
    try {
        auto search = std::make_unique<Spins>(n, std::move(c), constant, std::move(s), o);
        PyObject* capsule = PyCapsule_New(search.get(), kind, destroy);
        if (!capsule) return nullptr;
        search.release()->start();
        return capsule;
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
}

PyObject* poll(PyObject*, PyObject* capsule) {
    Spins* s = Handle<Spins>::get(capsule, kind);
    if (!s) return nullptr;
    std::deque<Spins::Found> found;
    std::deque<Spins::Report> drawn;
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
        PyObject* item = Py_BuildValue("dy#", f.value, reinterpret_cast<const char*>(f.s.data()), static_cast<Py_ssize_t>(f.s.size()));
        PyList_Append(points, item);
        Py_XDECREF(item);
    }
    for (const auto& n : drawn) {
        PyObject* item = Py_BuildValue("LLidi", static_cast<long long>(n.id), static_cast<long long>(n.parent),
                                       n.depth, n.bound, n.state);
        PyList_Append(nodes, item);
        Py_XDECREF(item);
    }
    return Py_BuildValue("{s:d,s:d,s:L,s:L,s:L,s:N,s:N,s:N,s:N}", "best", s->best.load(), "bound", s->bound.load(),
                         "nodes", static_cast<long long>(s->nodes), "evaluations", static_cast<long long>(s->evaluations),
                         "open", static_cast<long long>(s->open_count), "finished", PyBool_FromLong(finished),
                         "exhausted", PyBool_FromLong(s->exhausted), "found", points, "drawn", nodes);
}

PyObject* stop(PyObject*, PyObject* capsule) {
    Spins* s = Handle<Spins>::get(capsule, kind);
    if (!s) return nullptr;
    s->stop = true;
    Py_RETURN_NONE;
}

// For tests: the positive eigenvalues and vectors of a symmetric matrix.
PyObject* positive(PyObject*, PyObject* args) {
    int n;
    PyObject* matrix;
    if (!PyArg_ParseTuple(args, "iO", &n, &matrix)) return nullptr;
    if (n < 1 || n > 2000) {
        PyErr_SetString(PyExc_ValueError, "invalid size");
        return nullptr;
    }
    View v;
    std::vector<double> a;
    if (!v.copy(matrix, static_cast<Py_ssize_t>(n) * n, a)) return nullptr;
    eiya::Spectral s;
    s.run(n, a);
    auto bytes = [](const std::vector<double>& v) {  // null is fine for no bytes
        return PyBytes_FromStringAndSize(reinterpret_cast<const char*>(v.data()), static_cast<Py_ssize_t>(v.size() * sizeof(double)));
    };
    return Py_BuildValue("NN", bytes(s.values), bytes(s.vectors));
}

PyMethodDef methods[] = {
    {"start", start, METH_VARARGS, "Start a search in the background and return a handle."},
    {"poll", poll, METH_O, "State of the search and everything new since the last call."},
    {"stop", stop, METH_O, "Ask the search to end."},
    {"positive", positive, METH_VARARGS, "Positive eigenvalues and their vectors."},
    {nullptr, nullptr, 0, nullptr},
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_spins", "EiyaOpt search over signs.", -1,
                      methods, nullptr, nullptr, nullptr, nullptr};
}  // namespace

PyMODINIT_FUNC PyInit__spins() { return PyModule_Create(&module); }
