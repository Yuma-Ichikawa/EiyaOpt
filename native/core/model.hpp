// Problem data shared by all parts of the solver. Minimize cost x, lo <= A x <= hi, lb <= x <= ub.
#pragma once

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <limits>
#include <vector>

namespace eiya {

constexpr double inf = std::numeric_limits<double>::infinity();
constexpr double unit = 0x1p-53;  // largest relative error of one rounded operation

using Clock = std::chrono::steady_clock;
inline double seconds_since(Clock::time_point t) {
    return std::chrono::duration<double>(Clock::now() - t).count();
}

// Compressed vectors, either the rows or the columns of a matrix.
struct Sparse {
    std::vector<int> start{0}, index;
    std::vector<double> value;
    int size() const { return static_cast<int>(start.size()) - 1; }
    int begin(int i) const { return start[i]; }
    int end(int i) const { return start[i + 1]; }
    void append(const std::vector<int>& at, const std::vector<double>& what) {
        index.insert(index.end(), at.begin(), at.end());
        value.insert(value.end(), what.begin(), what.end());
        start.push_back(static_cast<int>(index.size()));
    }
    Sparse transposed(int minor) const {
        Sparse t;
        t.start.assign(minor + 1, 0);
        for (int j : index) ++t.start[j + 1];
        for (int j = 0; j < minor; ++j) t.start[j + 1] += t.start[j];
        t.index.resize(index.size());
        t.value.resize(value.size());
        std::vector<int> at(t.start.begin(), t.start.end() - 1);
        for (int i = 0; i < size(); ++i)
            for (int k = start[i]; k < start[i + 1]; ++k) {
                const int p = at[index[k]]++;
                t.index[p] = i;
                t.value[p] = value[k];
            }
        return t;
    }
};

struct Cut {
    std::vector<int> index;
    std::vector<double> value;
    double hi = 0, violation = 0;  // value x <= hi
};

struct Model {
    int n = 0, m = 0;
    Sparse rows, cols;
    std::vector<double> cost, lb, ub, lo, hi;
    std::vector<double> allowed;  // violation of each original row that counts as rounding
    std::vector<char> integral;
    std::vector<Cut> pool;  // valid inequalities from elsewhere, used where they are violated
    double step = 0;  // objective values of integral plans differ by multiples of this

    void add_row(const std::vector<int>& at, const std::vector<double>& what, double low,
                 double high) {
        rows.append(at, what);
        lo.push_back(low);
        hi.push_back(high);
        ++m;
    }
    void finish() { cols = rows.transposed(n); }
};

struct Bounds {
    std::vector<double> lb, ub;
};

}  // namespace eiya
