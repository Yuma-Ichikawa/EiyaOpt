// The inverse of a basis, held in full. For a few hundred rows, updating it costs less than
// solving with a factorization, and one pass over it gives exact steepest edge weights.
#pragma once

#include "model.hpp"

namespace eiya {

class DenseInverse {
    int m_ = 0;
    std::vector<double> inverse_;  // m x m by columns

    double* column(int k) { return inverse_.data() + static_cast<std::size_t>(k) * m_; }
    const double* column(int k) const {
        return inverse_.data() + static_cast<std::size_t>(k) * m_;
    }
    // y += a x
    void add(double a, const double* x, double* y) const {
        for (int i = 0; i < m_; ++i) y[i] += a * x[i];
    }

public:
    void identity(int m) {
        m_ = m;
        inverse_.assign(static_cast<std::size_t>(m) * m, 0.0);
        for (int i = 0; i < m; ++i) column(i)[i] = 1.0;
    }

    // Pivots between two factorizations. Large bases take longer to rebuild.
    bool worn(int updates) const { return updates >= std::max(120, m_ / 2); }

    void row(int r, std::vector<double>& out) const {
        for (int k = 0; k < m_; ++k) out[k] = column(k)[r];
    }

    // out = inverse x
    void forward(const std::vector<double>& x, std::vector<double>& out) const {
        std::fill(out.begin(), out.end(), 0.0);
        for (int k = 0; k < m_; ++k)
            if (x[k] != 0) add(x[k], column(k), out.data());
    }

    void forward(const Sparse& columns, int j, std::vector<double>& out) const {
        std::fill(out.begin(), out.end(), 0.0);
        for (int k = columns.begin(j); k < columns.end(j); ++k)
            add(columns.value[k], column(columns.index[k]), out.data());
    }

    void logical(int i, std::vector<double>& out) const {
        std::copy(column(i), column(i) + m_, out.begin());
    }

    // y = x inverse
    void backward(const std::vector<double>& x, std::vector<double>& y) const {
        std::vector<int> at;
        for (int r = 0; r < m_; ++r)
            if (x[r] != 0) at.push_back(r);
        for (int k = 0; k < m_; ++k) {
            const double* c = column(k);
            double v = 0;
            for (int r : at) v += x[r] * c[r];
            y[k] = v;
        }
    }

    // Exchange the basic variable of row r. If tau is given, it becomes inverse x row, taken
    // before the exchange.
    void replace(int r, const std::vector<double>& row, const std::vector<double>& enter,
                 double* tau) {
        const double scale = 1 / enter[r];
        const double* const in = enter.data();
        for (int k = 0; k < m_; ++k) {
            const double y = row[k], f = y * scale;
            if (y == 0) continue;
            double* const c = column(k);
            if (tau) {
                for (int i = 0; i < m_; ++i) {
                    tau[i] += y * c[i];
                    c[i] -= f * in[i];
                }
            } else {
                add(-f, in, c);
            }
            c[r] = f;
        }
    }

    void row_norms(std::vector<double>& out) const {
        std::fill(out.begin(), out.end(), 0.0);
        for (int k = 0; k < m_; ++k) {
            const double* c = column(k);
            for (int i = 0; i < m_; ++i) out[i] += c[i] * c[i];
        }
    }
};

}  // namespace eiya
