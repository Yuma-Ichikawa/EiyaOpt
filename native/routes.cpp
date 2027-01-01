// Python bindings for deliveries: pricing and listing of routes, and a search for good plans.

#include "core/deliveries_labels.hpp"
#include "core/deliveries_search.hpp"
#include "python.hpp"

#include <cstring>

namespace {
using namespace deliveries;

PyObject* stops_of(const std::vector<int>& stops) {
    return PyBytes_FromStringAndSize(reinterpret_cast<const char*>(stops.data()),
                                     static_cast<Py_ssize_t>(stops.size() * sizeof(int)));
}

bool load(PyObject* data, Map& m, int most_stops) {
    PyObject* o[5];
    if (!PyArg_ParseTuple(data, "iiOOOOO", &m.n, &m.kinds, &o[0], &o[1], &o[2], &o[3], &o[4])) return false;
    if (m.n < 1 || m.n > most_stops || m.kinds < 1 || m.kinds > most_kinds) {
        PyErr_SetString(PyExc_ValueError, "invalid size");
        return false;
    }
    const Py_ssize_t w = m.n + 1, k = m.kinds;
    View v[5];
    return v[0].copy(o[0], w * w, m.cost) && v[1].copy(o[1], k * w * w, m.pause) && v[2].copy(o[2], k * w, m.low) &&
           v[3].copy(o[3], k * w, m.high) && v[4].copy(o[4], k * w, m.last);
}

PyObject* answer(const std::vector<Route>& routes, bool complete, double least) {
    PyObject* out = PyList_New(0);
    if (!out) return nullptr;
    for (const Route& q : routes) {
        PyObject* item = Py_BuildValue("ddN", q.value, q.real, stops_of(q.stops));
        if (!item || PyList_Append(out, item) < 0) {
            Py_XDECREF(item);
            Py_DECREF(out);
            return nullptr;
        }
        Py_DECREF(item);
    }
    return Py_BuildValue("NdN", PyBool_FromLong(complete), least, out);
}

// Each triple as three stops and a price.
bool load(PyObject* stops, PyObject* prices, const Map& m, Triples& out) {
    Py_ssize_t count = PyObject_Length(prices);
    if (count < 0) return false;
    View v[2];
    std::vector<int> at;
    std::vector<double> price;
    if (count > 128) {
        PyErr_SetString(PyExc_ValueError, "too many triples");
        return false;
    }
    if (!v[0].copy(stops, 3 * count, at) || !v[1].copy(prices, count, price)) return false;
    out.at.resize(static_cast<std::size_t>(m.n) + 1);
    for (std::size_t q = 0; q < price.size(); ++q) {
        for (int i = 0; i < 3; ++i)
            if (at[3 * q + i] < 1 || at[3 * q + i] > m.n) {
                PyErr_SetString(PyExc_ValueError, "a stop is unknown");
                return false;
            }
        out.add(at[3 * q], at[3 * q + 1], at[3 * q + 2], price[q]);
    }
    return true;
}

// What a search for routes needs: the map, prices, triples, and what a stop remembers.
struct Prices {
    Map m;
    std::vector<double> reduced;
    Triples triples;
    std::vector<Set> near;

    bool load(PyObject* data) {
        PyObject *map, *costs, *stops, *amounts, *sets;
        if (!PyArg_ParseTuple(data, "OOOOO", &map, &costs, &stops, &amounts, &sets) || !::load(map, m, most_exact))
            return false;
        View v[2];
        std::vector<unsigned char> member;  // stops x stops: whether the first remembers the second
        const Py_ssize_t w = m.n + 1;
        if (!v[0].copy(costs, w * w, reduced) || !v[1].copy(sets, w * w, member)) return false;
        near.resize(static_cast<std::size_t>(w));
        for (int j = 1; j <= m.n; ++j)
            for (int i = 1; i <= m.n; ++i) if (member[m.at(j, i)]) near[static_cast<std::size_t>(j)].put(i);
        return ::load(stops, amounts, m, triples);
    }
};

PyObject* price(PyObject*, PyObject* args) {
    PyObject* data;
    int most, quick, direct;
    double seconds;
    Prices p;
    if (!PyArg_ParseTuple(args, "Oidpp", &data, &most, &seconds, &quick, &direct) || !p.load(data)) return nullptr;
    Price s;
    Py_BEGIN_ALLOW_THREADS
    s.run(p.m, p.reduced, p.triples, p.near, static_cast<std::size_t>(std::max(most, 1)), seconds, quick != 0, direct != 0);
    Py_END_ALLOW_THREADS
    return answer(s.routes, s.complete, s.least);
}

PyObject* list(PyObject*, PyObject* args) {
    PyObject* data;
    int most, direct;
    double seconds, limit;
    Prices p;
    if (!PyArg_ParseTuple(args, "Odidp", &data, &limit, &most, &seconds, &direct) || !p.load(data)) return nullptr;
    List s;
    Py_BEGIN_ALLOW_THREADS
    s.run(p.m, p.reduced, p.triples, p.near, limit, static_cast<std::size_t>(std::max(most, 1)), seconds, direct != 0);
    Py_END_ALLOW_THREADS
    return answer(s.routes, s.complete, 0);
}

PyObject* improve(PyObject*, PyObject* args) {
    Map m;
    PyObject *data, *plan;
    int fewest, most;
    long rounds;
    double seconds, heat;
    unsigned long long seed;
    PyObject* flag;
    if (!PyArg_ParseTuple(args, "OiiOlddKO", &data, &fewest, &most, &plan, &rounds, &seconds, &heat, &seed, &flag) ||
        !load(data, m, 5000))
        return nullptr;
    View stop;
    if (PyObject_GetBuffer(flag, &stop.buffer, PyBUF_CONTIG_RO) != 0) return nullptr;
    stop.held = true;
    if (stop.buffer.len < 1) {
        PyErr_SetString(PyExc_ValueError, "invalid flag");
        return nullptr;
    }
    const volatile char* halt = static_cast<const volatile char*>(stop.buffer.buf);
    if (most < 1 || !PyList_Check(plan)) {
        PyErr_SetString(PyExc_ValueError, "invalid plan");
        return nullptr;
    }
    std::vector<std::vector<int>> begin;
    std::vector<char> seen(m.n + 1, 0);
    for (Py_ssize_t r = 0; r < PyList_Size(plan); ++r) {
        char* raw;
        Py_ssize_t size;
        if (PyBytes_AsStringAndSize(PyList_GetItem(plan, r), &raw, &size) < 0) return nullptr;
        std::vector<int> stops(static_cast<std::size_t>(size) / sizeof(int));
        if (!stops.empty()) std::memcpy(stops.data(), raw, stops.size() * sizeof(int));
        for (int s : stops)
            if (s < 1 || s > m.n || seen[s]++) {
                PyErr_SetString(PyExc_ValueError, "a stop is unknown or appears twice");
                return nullptr;
            }
        begin.push_back(std::move(stops));
    }
    Fleet f(m, fewest, most, seed);
    Py_BEGIN_ALLOW_THREADS
    f.adopt(begin);
    f.search(rounds, seconds, heat, halt);
    Py_END_ALLOW_THREADS
    PyObject* out = PyList_New(0);
    if (!out) return nullptr;
    for (const auto& r : f.routes) {
        if (r.empty()) continue;
        PyObject* item = stops_of(r);
        if (!item || PyList_Append(out, item) < 0) {
            Py_XDECREF(item);
            Py_DECREF(out);
            return nullptr;
        }
        Py_DECREF(item);
    }
    return Py_BuildValue("NdNl", PyBool_FromLong(f.whole), f.cost, out, f.turns);
}

PyMethodDef methods[] = {
    {"price", price, METH_VARARGS, "Routes with a negative reduced cost, the best ones first."},
    {"list", list, METH_VARARGS, "The shortest route for every set of stops, up to a reduced cost."},
    {"improve", improve, METH_VARARGS, "A good plan by ruin and recreate."},
    {nullptr, nullptr, 0, nullptr},
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_routes", "EiyaOpt deliveries.", -1,
                      methods, nullptr, nullptr, nullptr, nullptr};
}  // namespace

PyMODINIT_FUNC PyInit__routes() { return PyModule_Create(&module); }
