// A basis as a sparse product L U, followed by one sparse factor per exchange of a column.
//
// Every pivot of the factorization belongs to a row, and the basic variable of that column takes
// the position of the row. So L, U and the solutions all live on the same m positions. Rows whose
// own logical variable is basic need no work: their column is a unit vector.
//
// Pivots are chosen as Markowitz (1957) proposed: few entries in the row and in the column, and
// not much smaller than the largest entry of the row. The factorization never changes once it is
// complete, so trial copies of the simplex method share it.
#pragma once

#include <memory>

#include "model.hpp"

namespace eiya {

class Factors {
    struct Packed {
        std::vector<int> start, index;
        std::vector<double> value;
    };
    struct Lu {
        std::vector<int> order;        // pivot rows in the order of elimination, without logicals
        std::vector<char> structural;  // per row
        std::vector<double> diagonal;  // per row
        Packed below, below_by_row;    // L: entries under a pivot, and the same by row
        Packed above, above_by_row;    // U: entries over a pivot, and the same by row
    };

    int m_ = 0;
    std::shared_ptr<const Lu> lu_;
    // Exchanges since then: position, pivot, and the other entries of the entering column.
    std::vector<int> position_;
    std::vector<double> pivot_;
    Packed change_{{0}, {}, {}};
    double burden_ = 0;  // entries of exchanges that solutions have passed so far

    struct Entry { int first, second; double value; };

    static Packed pack(const std::vector<Entry>& entries, int m, bool by_second) {
        Packed p;
        p.start.assign(m + 1, 0);
        for (const Entry& e : entries) ++p.start[(by_second ? e.second : e.first) + 1];
        for (int i = 0; i < m; ++i) p.start[i + 1] += p.start[i];
        p.index.resize(entries.size());
        p.value.resize(entries.size());
        std::vector<int> at(p.start.begin(), p.start.end() - 1);
        for (const Entry& e : entries) {
            const int k = at[by_second ? e.second : e.first]++;
            p.index[k] = by_second ? e.first : e.second;
            p.value[k] = e.value;
        }
        return p;
    }

    static void spread(const Packed& p, int i, double v, double* x) {
        for (int k = p.start[i], end = p.start[i + 1]; k < end; ++k) x[p.index[k]] -= p.value[k] * v;
    }

    class Elimination;

public:
    void identity(int m) {
        m_ = m;
        auto lu = std::make_shared<Lu>();
        lu->structural.assign(m, 0);
        lu->diagonal.assign(m, 1.0);
        lu->below = lu->below_by_row = lu->above = lu->above_by_row = pack({}, m, false);
        lu_ = std::move(lu);
        forget();
    }

    // Factorize the basis given by structural columns and the rows with a basic logical.
    // head receives the column of every other row, or -1 where a dependent column left a hole.
    // Such a row counts as if its logical variable were basic, which the caller has to arrange.
    void factorize(const Sparse& columns, const std::vector<int>& basic,
                   const std::vector<char>& logical, std::vector<int>& head);

    // Every solution passes all exchanges since the last factorization. Once they have cost as
    // much as a new factorization, it is time for one.
    bool worn(double share = 1) const {
        const auto entries = lu_->above.index.size() + lu_->below.index.size() + m_;
        return position_.size() >= 200 * share || burden_ > 20 * share * static_cast<double>(entries);
    }

    // x = inverse x
    void forward(std::vector<double>& x) const {
        double* const v = x.data();
        const Lu& f = *lu_;
        for (int p : f.order)
            if (v[p] != 0) spread(f.below, p, v[p], v);
        for (std::size_t k = f.order.size(); k-- > 0;) {
            const int p = f.order[k];
            if (v[p] == 0) continue;
            v[p] /= f.diagonal[p];
            spread(f.above, p, v[p], v);
        }
        for (std::size_t k = 0; k < position_.size(); ++k) {
            const int r = position_[k];
            if (v[r] == 0) continue;
            v[r] /= pivot_[k];
            spread(change_, static_cast<int>(k), v[r], v);
        }
        for (int i = 0; i < m_; ++i)
            if (std::fabs(v[i]) < 1e-14) v[i] = 0;
    }

    // y = y inverse
    void backward(std::vector<double>& y) const {
        double* const v = y.data();
        const Lu& f = *lu_;
        for (std::size_t k = position_.size(); k-- > 0;) {
            double sum = v[position_[k]];
            for (int e = change_.start[k], end = change_.start[k + 1]; e < end; ++e)
                sum -= change_.value[e] * v[change_.index[e]];
            v[position_[k]] = sum / pivot_[k];
        }
        for (int i = 0; i < m_; ++i)
            if (!f.structural[i] && v[i] != 0) spread(f.above_by_row, i, v[i], v);
        for (int p : f.order) {
            if (v[p] == 0) continue;
            v[p] /= f.diagonal[p];
            spread(f.above_by_row, p, v[p], v);
        }
        for (std::size_t k = f.order.size(); k-- > 0;) {
            const int p = f.order[k];
            if (v[p] != 0) spread(f.below_by_row, p, v[p], v);
        }
        for (int i = 0; i < m_; ++i)
            if (std::fabs(v[i]) < 1e-14) v[i] = 0;
    }

    void replace(int r, const std::vector<double>& enter) {
        position_.push_back(r);
        pivot_.push_back(enter[r]);
        for (int i = 0; i < m_; ++i)
            if (enter[i] != 0 && i != r) change_.index.push_back(i), change_.value.push_back(enter[i]);
        change_.start.push_back(static_cast<int>(change_.index.size()));
        burden_ += static_cast<double>(change_.index.size());
    }

private:
    void forget() {
        position_.clear();
        pivot_.clear();
        change_.start.assign(1, 0);
        change_.index.clear();
        change_.value.clear();
        burden_ = 0;
    }
};

// The part of the matrix that is not yet eliminated: rows with values, columns with patterns.
class Factors::Elimination {
    struct Row { std::vector<int> index; std::vector<double> value; };
    std::vector<Row> row_;                // per row
    std::vector<std::vector<int>> col_;   // per column of the basis: rows
    std::vector<char> row_done_, col_done_;
    std::vector<double> work_;
    std::vector<int> mark_;               // per column: 1 + position in the pivot row, or 0
    // Rows and columns by their number of entries, as doubly linked lists.
    struct Buckets {
        std::vector<int> first, next, before, where;
        void start(int items, int most) {
            first.assign(most + 2, -1);
            next.assign(items, -1);
            before.assign(items, -1);
            where.assign(items, -1);
        }
        void remove(int i) {
            const int c = where[i];
            if (c < 0) return;
            (before[i] >= 0 ? next[before[i]] : first[c]) = next[i];
            if (next[i] >= 0) before[next[i]] = before[i];
            where[i] = -1;
        }
        void place(int i, int c) {
            if (where[i] == c) return;
            remove(i);
            next[i] = first[c];
            before[i] = -1;
            if (first[c] >= 0) before[first[c]] = i;
            first[c] = i;
            where[i] = c;
        }
    } rows_, cols_;
    int count_ = 0;

    static constexpr double threshold = 0.1, tiny = 1e-9;

    static double largest(const Row& r) {
        double top = 0;
        for (double v : r.value) top = std::max(top, std::fabs(v));
        return top;
    }
    static double at(const Row& r, int c) {
        for (std::size_t k = 0; k < r.index.size(); ++k)
            if (r.index[k] == c) return r.value[k];
        return 0;
    }
    static void drop(std::vector<int>& list, int item) {
        for (std::size_t k = 0; k < list.size(); ++k)
            if (list[k] == item) {
                list[k] = list.back();
                list.pop_back();
                return;
            }
    }

public:
    std::vector<Entry> below, above;  // (row, column) of L by pivot rows, of U by column numbers
    std::vector<int> pivot_row;       // per column, or -1
    std::vector<int> order;
    std::vector<double> diagonal;

    Elimination(const Sparse& columns, const std::vector<int>& basic, const std::vector<char>& logical)
        : row_(logical.size()), col_(basic.size()), row_done_(logical.begin(), logical.end()),
          col_done_(basic.size(), 0), work_(basic.size(), 0.0), mark_(basic.size(), 0),
          count_(static_cast<int>(basic.size())), pivot_row(basic.size(), -1),
          diagonal(logical.size(), 1.0) {
        for (int c = 0; c < count_; ++c)
            for (int k = columns.begin(basic[c]); k < columns.end(basic[c]); ++k) {
                const int i = columns.index[k];
                if (logical[i]) {
                    above.push_back({i, c, columns.value[k]});
                } else {
                    row_[i].index.push_back(c);
                    row_[i].value.push_back(columns.value[k]);
                    col_[c].push_back(i);
                }
            }
        rows_.start(static_cast<int>(row_.size()), count_);
        cols_.start(count_, static_cast<int>(row_.size()));
        for (std::size_t i = 0; i < row_.size(); ++i)
            if (!row_done_[i]) rows_.place(static_cast<int>(i), static_cast<int>(row_[i].index.size()));
        for (int c = 0; c < count_; ++c) cols_.place(c, static_cast<int>(col_[c].size()));
    }

    void run() {
        int p, q;
        while (choose(p, q)) eliminate(p, q);
    }

private:
    bool choose(int& p, int& q) {
        // A column with one entry changes no other row, whatever the size of the entry.
        for (int c = cols_.first[1]; c >= 0; c = cols_.next[c]) {
            const int i = col_[c].front();
            if (std::fabs(at(row_[i], c)) > tiny) return p = i, q = c, true;
        }
        for (int i = rows_.first[1]; i >= 0; i = rows_.next[i])
            if (std::fabs(row_[i].value.front()) > tiny) return p = i, q = row_[i].index.front(), true;
        double best = inf;
        int seen = 0;
        const int most = static_cast<int>(std::max(rows_.first.size(), cols_.first.size()));
        for (int count = 1; count < most && seen < 4; ++count) {
            const double reach = static_cast<double>(count - 1) * (count - 1);
            if (best <= reach) break;
            if (count < static_cast<int>(cols_.first.size()))
                for (int c = cols_.first[count]; c >= 0 && seen < 4; c = cols_.next[c]) {
                    bool good = false;
                    for (int i : col_[c]) {
                        const double cost = static_cast<double>(count - 1) * (row_[i].index.size() - 1);
                        if (cost >= best) continue;
                        const double v = std::fabs(at(row_[i], c));
                        if (v < tiny || v < threshold * largest(row_[i])) continue;
                        best = cost, p = i, q = c, good = true;
                    }
                    seen += good;
                }
            if (best <= reach) break;
            if (count < static_cast<int>(rows_.first.size()))
                for (int i = rows_.first[count]; i >= 0 && seen < 4; i = rows_.next[i]) {
                    const double limit = std::max(tiny, threshold * largest(row_[i]));
                    bool good = false;
                    for (std::size_t k = 0; k < row_[i].index.size(); ++k) {
                        const int c = row_[i].index[k];
                        const double cost = static_cast<double>(count - 1) * (col_[c].size() - 1);
                        if (cost >= best || std::fabs(row_[i].value[k]) < limit) continue;
                        best = cost, p = i, q = c, good = true;
                    }
                    seen += good;
                }
        }
        return std::isfinite(best);
    }

    void eliminate(int p, int q) {
        Row& top = row_[p];
        double pivot = 0;
        for (std::size_t k = 0; k < top.index.size(); ++k) {
            const int c = top.index[k];
            drop(col_[c], p);
            if (c == q) {
                pivot = top.value[k];
                continue;
            }
            above.push_back({p, c, top.value[k]});
            work_[c] = top.value[k];
            mark_[c] = 1;
        }
        order.push_back(p);
        diagonal[p] = pivot;
        pivot_row[q] = p;
        row_done_[p] = col_done_[q] = 1;
        rows_.remove(p);
        cols_.remove(q);
        for (int i : col_[q]) {
            Row& r = row_[i];
            double factor = 0;
            for (std::size_t k = 0; k < r.index.size();) {
                const int c = r.index[k];
                bool gone = false;
                if (c == q) {
                    factor = r.value[k] / pivot;
                    gone = true;
                }
                if (gone) {
                    r.index[k] = r.index.back(), r.value[k] = r.value.back();
                    r.index.pop_back(), r.value.pop_back();
                    break;
                }
                ++k;
            }
            below.push_back({p, i, factor});
            if (factor != 0 && top.index.size() > 1) {
                for (std::size_t k = 0; k < r.index.size();) {
                    const int c = r.index[k];
                    if (mark_[c]) {
                        mark_[c] = 2;
                        r.value[k] -= factor * work_[c];
                        if (std::fabs(r.value[k]) < 1e-14) {
                            drop(col_[c], i);
                            r.index[k] = r.index.back(), r.value[k] = r.value.back();
                            r.index.pop_back(), r.value.pop_back();
                            continue;
                        }
                    }
                    ++k;
                }
                for (int c : top.index) {
                    if (c == q) continue;
                    if (mark_[c] == 1) {
                        r.index.push_back(c);
                        r.value.push_back(-factor * work_[c]);
                        col_[c].push_back(i);
                    }
                    mark_[c] = 1;
                }
            }
            rows_.place(i, static_cast<int>(r.index.size()));
        }
        for (int c : top.index) {
            mark_[c] = 0;
            if (c != q) cols_.place(c, static_cast<int>(col_[c].size()));
        }
        col_[q].clear();
    }
};

inline void Factors::factorize(const Sparse& columns, const std::vector<int>& basic,
                               const std::vector<char>& logical, std::vector<int>& head) {
    m_ = static_cast<int>(logical.size());
    Elimination work(columns, basic, logical);
    work.run();
    for (int i = 0; i < m_; ++i)
        if (!logical[i]) head[i] = -1;
    for (std::size_t c = 0; c < basic.size(); ++c)
        if (work.pivot_row[c] >= 0) head[work.pivot_row[c]] = basic[c];
    for (int i = 0; i < m_; ++i)
        if (head[i] < 0) work.order.push_back(i);
    // Columns are known by their pivot row from now on. Dependent ones are left out.
    std::vector<Entry> above;
    above.reserve(work.above.size());
    for (const Entry& e : work.above)
        if (work.pivot_row[e.second] >= 0) above.push_back({e.first, work.pivot_row[e.second], e.value});
    auto lu = std::make_shared<Lu>();
    lu->order = std::move(work.order);
    lu->diagonal = std::move(work.diagonal);
    lu->structural.assign(m_, 0);
    for (int p : lu->order) lu->structural[p] = 1;
    lu->below = pack(work.below, m_, false);
    lu->below_by_row = pack(work.below, m_, true);
    lu->above_by_row = pack(above, m_, false);
    lu->above = pack(above, m_, true);
    lu_ = std::move(lu);
    forget();
}

}  // namespace eiya
