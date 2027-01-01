// Variables that are zero unless a yes/no decision is taken: l z <= x <= u z.
//
// A function f of such a variable is f(0) while z = 0 and lies above a line s x + c for z = 1. So
//
//     out >= s x + c z + f(0) (1 - z)
//
// holds for both values of z. For a fraction of z this is far stronger than any line in x alone:
// it is the perspective of f (Frangioni and Gentile, 2006), which makes fixed charges, minimum
// quantities and a limited number of choices visible to the relaxation.
#pragma once

#include "landscape.hpp"

namespace eiya {

class Switches {
    struct Switch { int z = -1; double low = 0, high = 0; };
    std::vector<Switch> of_;

public:
    explicit Switches(const Landscape& land) : of_(land.base.n) {
        const Model& p = land.base;
        // Per variable and switch: the sides that rows of two terms enforce.
        struct Side { int z; double low, high; };
        std::vector<std::vector<Side>> found(p.n);
        for (int i = 0; i < p.m; ++i) {
            const int from = p.rows.begin(i);
            if (land.defines[i] || p.rows.end(i) - from != 2) continue;
            for (int k : {0, 1}) {
                const int x = p.rows.index[from + k], z = p.rows.index[from + 1 - k];
                const double a = p.rows.value[from + k], c = p.rows.value[from + 1 - k];
                if (!p.integral[z] || p.lb[z] != 0 || p.ub[z] != 1 || a == 0 || x == z) continue;
                // a x + c z <= 0 is x <= (-c / a) z or x >= (-c / a) z.
                Side side{z, -inf, inf};
                if (p.hi[i] == 0) (a > 0 ? side.high : side.low) = -c / a;
                if (p.lo[i] == 0) (a > 0 ? side.low : side.high) = -c / a;
                if (side.low == -inf && side.high == inf) continue;
                auto same = std::find_if(found[x].begin(), found[x].end(), [&](const Side& s) { return s.z == z; });
                if (same == found[x].end()) found[x].push_back(side);
                else same->low = std::max(same->low, side.low), same->high = std::min(same->high, side.high);
            }
        }
        for (int j = 0; j < p.n; ++j)
            for (Side s : found[j]) {
                // Without a row, a limit at zero does the same.
                if (s.low == -inf && p.lb[j] == 0) s.low = 0;
                if (s.high == inf && p.ub[j] == 0) s.high = 0;
                if (s.low > s.high || !std::isfinite(s.low) || !std::isfinite(s.high)) continue;
                if (of_[j].z < 0 || s.high - s.low < of_[j].high - of_[j].low) of_[j] = {s.z, s.low, s.high};
            }
    }
    bool has(int j) const { return of_[j].z >= 0; }

    // Lines through the perspective of a function at the point x.
    template <class Add>
    void support(const Curve& c, const Bounds& b, const std::vector<double>& x, Add add) const {
        const Switch& s = of_[c.a];
        if (s.z < 0 || b.lb[s.z] == b.ub[s.z] || x[s.z] < 1e-9) return;
        const double l = std::max(s.low, b.lb[c.a] > 0 ? b.lb[c.a] : -inf);
        const double u = std::min(s.high, b.ub[c.a] < 0 ? b.ub[c.a] : inf);
        const double rest = value(c, 0.0);
        if (!(l < u) || !std::isfinite(rest)) return;
        const double at = std::min(u, std::max(l, x[c.a] / x[s.z]));
        for (bool below : {true, false}) {
            const double slope = envelope_slope(c, l, u, at, below);
            if (!std::isfinite(slope) || std::fabs(slope) > 1e9) continue;
            const Range r = beside(c, l, u, slope);
            const double side = below ? r.lo : r.hi;
            if (!std::isfinite(side)) continue;
            const double room = 1e-15 * (std::fabs(side) + std::fabs(rest)) + 1e-300;
            add(Line{c.out, c.a, s.z, -slope, rest - side, below ? rest - room : -inf,
                     below ? inf : rest + room});
        }
    }
};

}  // namespace eiya
