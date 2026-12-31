// What the bindings share: arrays from Python and objects that Python owns.
#pragma once

#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include <vector>

// Copies a contiguous buffer of a known length.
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

// A background search inside of a capsule. Python only holds the handle.
template <class T>
struct Handle {
    static T* get(PyObject* capsule, const char* name) {
        return static_cast<T*>(PyCapsule_GetPointer(capsule, name));
    }
    static void release(T* object) {
        Py_BEGIN_ALLOW_THREADS
        delete object;
        Py_END_ALLOW_THREADS
    }
};
