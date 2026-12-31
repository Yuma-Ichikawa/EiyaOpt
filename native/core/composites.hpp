// Functions that are convex as a whole although their parts are not.
//
// sqrt(sum of squares), log(sum of exponentials) and x^2 / y are built from a concave step on top
// of convex ones, so lines for the single steps leave a gap. Their tangent planes close it.
#pragma once

#include "landscape.hpp"

namespace eiya {

// sum of terms >= low
struct Plane {
    std::vector<int> index;
    std::vector<double> value;
    double low;
};

class Composites {
    enum Kind { norm, softmax, ratio };
    struct Item {
        Kind kind;
        int out;
        std::vector<int> x;
        std::vector<double> w;
        double c;
    };
    std::vector<Item> items_;

public:
    explicit Composites(const Landscape& land) {
        const Model& p = land.base;
        std::vector<const Curve*> made(p.n, nullptr);
        for (const Curve& c : land.curves) made[c.out] = &c;
        auto is = [&](int j, Op op, double power) {
            return made[j] && made[j]->op == op && (op != Op::power || made[j]->p == power);
        };
        for (const Curve& c : land.curves) {
            if (c.op == Op::product) {
                for (auto [a, b] : {std::pair{c.a, c.b}, {c.b, c.a}})
                    if (is(a, Op::power, 2) && is(b, Op::power, -1) && p.lb[made[b]->a] >= 0)
                        items_.push_back({ratio, c.out, {made[a]->a, made[b]->a}, {}, 0});
                continue;
            }
            const bool root = c.op == Op::power && c.p == 0.5;
            if (!root && c.op != Op::log) continue;
            if (!made[c.a] || made[c.a]->op != Op::affine) continue;
            const int row = made[c.a]->a;
            Item item{root ? norm : softmax, c.out, {}, {}, -p.lo[row]};
            bool good = item.c >= 0;
            for (int e = p.rows.begin(row); e < p.rows.end(row) && good; ++e) {
                const int j = p.rows.index[e];
                if (j == c.a) continue;
                good = p.rows.value[e] > 0 && is(j, root ? Op::power : Op::exp, 2);
                if (good) item.x.push_back(made[j]->a), item.w.push_back(p.rows.value[e]);
            }
            if (good && !item.x.empty()) items_.push_back(std::move(item));
        }
    }

    // Tangent planes that cut off the point x of a relaxation.
    template <class Add>
    void support(const std::vector<double>& x, Add add) const {
        for (const Item& q : items_) {
            const std::size_t k = q.x.size();
            std::vector<double> g(k);
            double f = 0;
            if (q.kind == ratio) {
                const double a = x[q.x[0]], b = x[q.x[1]];
                if (!(b > 1e-9)) continue;
                f = a * a / b;
                g = {2 * a / b, -(a / b) * (a / b)};
            } else {
                double sum = q.c, top = 0;
                if (q.kind == softmax)  // relative to the largest exponent
                    for (int j : q.x) top = std::max(top, x[j]);
                if (top != 0) sum = q.c * std::exp(-top);
                for (std::size_t i = 0; i < k; ++i) {
                    const double v = x[q.x[i]];
                    const double part = q.kind == norm ? v : std::exp(v - top);
                    g[i] = q.w[i] * part;
                    sum += q.kind == norm ? g[i] * v : g[i];
                }
                if (!(sum > 1e-18)) continue;
                f = q.kind == norm ? std::sqrt(sum) : top + std::log(sum);
                for (double& v : g) v /= q.kind == norm ? f : sum;
            }
            if (!std::isfinite(f) || x[q.out] > f - 1e-7 * (1 + std::fabs(f))) continue;
            Plane t{{q.out}, {1.0}, f};
            double size = std::fabs(f);
            for (std::size_t i = 0; i < k; ++i) {
                if (std::fabs(g[i]) < 1e-14) continue;
                bool merged = false;
                for (std::size_t e = 1; e < t.index.size() && !merged; ++e)
                    if (t.index[e] == q.x[i]) t.value[e] -= g[i], merged = true;
                if (!merged) t.index.push_back(q.x[i]), t.value.push_back(-g[i]);
                t.low -= g[i] * x[q.x[i]];
                size += std::fabs(g[i] * x[q.x[i]]);
            }
            t.low -= 1e-13 * size + 1e-15;
            if (std::isfinite(t.low)) add(std::move(t));
        }
    }
};

}  // namespace eiya
