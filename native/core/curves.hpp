// Nonlinear functions of one or two variables, and straight lines that stay on one side of them.
//
// Everything global optimization needs follows from one question: how small and how large does
// f(x) - s x get on an interval? For every function here the answer is found at the ends of the
// interval or where f' = s, which has a closed form. So any slope s gives two valid lines, and
// the best slope at a point is that of the convex envelope.
#pragma once

#include <algorithm>
#include <cmath>

#include "model.hpp"

namespace eiya {

enum class Op : int { affine = 0, product, power, exp, log, sin, tanh, abs, entropy };

// out = op(a), or a * b, or the sum given by row a of the model. Entropy is x log x.
struct Curve {
    Op op;
    int out, a, b;
    double p;
};

struct Range {
    double lo, hi;
    bool empty() const { return lo > hi; }
};

constexpr double pi = 3.141592653589793238462643383279502884;

inline Range widened(double lo, double hi) {
    // Library functions are accurate to about one unit in the last place.
    if (std::isfinite(lo)) lo -= 1e-15 * std::fabs(lo) + 1e-300;
    if (std::isfinite(hi)) hi += 1e-15 * std::fabs(hi) + 1e-300;
    return {lo, hi};
}

inline bool whole(double p) { return p == std::floor(p); }
inline bool even(double p) { return whole(p) && std::fmod(std::fabs(p), 2.0) == 0; }

// Values of x for which a function is defined.
inline Range domain(const Curve& c) {
    if (c.op == Op::log) return {0, inf};
    if (c.op == Op::entropy) return {1e-300, inf};
    if (c.op == Op::power && !whole(c.p)) return {0, inf};
    return {-inf, inf};
}

inline double value(const Curve& c, double x) {
    switch (c.op) {
        case Op::power: return c.p == 2 ? x * x : c.p == -1 ? 1 / x : c.p == 0.5 ? std::sqrt(x) : std::pow(x, c.p);
        case Op::exp: return std::exp(x);
        case Op::log: return std::log(x);
        case Op::sin: return std::sin(x);
        case Op::tanh: return std::tanh(x);
        case Op::abs: return std::fabs(x);
        case Op::entropy: return x > 0 ? x * std::log(x) : 0;
        default: return x;
    }
}

inline double slope(const Curve& c, double x) {
    switch (c.op) {
        case Op::power: return c.p == 2 ? 2 * x : c.p == -1 ? -1 / (x * x) : c.p * std::pow(x, c.p - 1);
        case Op::exp: return std::exp(x);
        case Op::log: return 1 / x;
        case Op::sin: return std::cos(x);
        case Op::tanh: { const double t = std::tanh(x); return 1 - t * t; }
        case Op::abs: return x > 0 ? 1 : x < 0 ? -1 : 0;
        case Op::entropy: return std::log(x) + 1;
        default: return 1;
    }
}

// All values on an interval inside the domain.
inline Range image(const Curve& c, double l, double u) {
    const double a = value(c, l), b = value(c, u);
    switch (c.op) {
        case Op::exp: case Op::log: case Op::tanh: return widened(a, b);
        case Op::entropy: {
            const double low = std::exp(-1.0);
            return u <= low ? widened(b, a) : widened(l >= low ? a : -low, std::max(a, b));
        }
        case Op::abs: return l >= 0 ? Range{a, b} : u <= 0 ? Range{b, a} : Range{0, std::max(a, b)};
        case Op::sin: {
            if (!std::isfinite(l) || !std::isfinite(u) || u - l >= 2 * pi) return {-1, 1};
            Range r{std::min(a, b), std::max(a, b)};
            if (std::ceil((l - pi / 2) / (2 * pi)) * 2 * pi + pi / 2 <= u) r.hi = 1;
            if (std::ceil((l + pi / 2) / (2 * pi)) * 2 * pi - pi / 2 <= u) r.lo = -1;
            r = {r.lo - 1e-15, r.hi + 1e-15};
            return {std::max(-1.0, r.lo), std::min(1.0, r.hi)};
        }
        default: break;
    }
    if (c.p > 0) {
        if (l >= 0 || !even(c.p)) return widened(a, b);
        if (u <= 0) return widened(b, a);
        return widened(0, std::max(a, b));
    }
    if (l < 0 && u > 0) return even(c.p) ? widened(std::min(a, b), inf) : Range{-inf, inf};
    if (l == 0) return widened(u == inf ? 0 : b, inf);
    if (u == 0) return even(c.p) ? widened(l == -inf ? 0 : a, inf) : widened(-inf, l == -inf ? 0 : a);
    return widened(std::min(a, b), std::max(a, b));
}

// Arguments in [l, u] that can give a value in r. Only used where it is simple.
inline Range preimage(const Curve& c, Range r, double l, double u) {
    auto keep = [&](double lo, double hi) {
        const Range w = widened(lo, hi);
        return Range{std::max(l, w.lo - 1e-13), std::min(u, w.hi + 1e-13)};
    };
    switch (c.op) {
        case Op::exp:
            if (r.hi <= 0) return {1, 0};
            return keep(r.lo > 0 ? std::log(r.lo) : -inf, std::log(r.hi));
        case Op::log: return keep(std::exp(r.lo), std::exp(r.hi));
        case Op::tanh:
            return keep(r.lo > -1 ? std::atanh(std::min(r.lo, 1 - 1e-16)) : -inf,
                        r.hi < 1 ? std::atanh(std::max(r.hi, -1 + 1e-16)) : inf);
        case Op::abs: {
            if (r.hi < 0) return {1, 0};
            Range k = keep(-r.hi, r.hi);
            if (r.lo > 0) {
                if (k.lo > -r.lo) k.lo = std::max(k.lo, r.lo - 1e-13);
                if (k.hi < r.lo) k.hi = std::min(k.hi, -r.lo + 1e-13);
            }
            return k;
        }
        case Op::power: {
            const double q = 1 / c.p;
            if (c.p > 0 && even(c.p)) {
                if (r.hi < 0) return {1, 0};
                const double far = std::pow(r.hi, q), near = r.lo > 0 ? std::pow(r.lo, q) : 0;
                Range k = keep(-far, far);
                if (near > 0) {
                    if (k.lo > -near) k.lo = std::max(k.lo, near * (1 - 1e-14) - 1e-13);
                    if (k.hi < near) k.hi = std::min(k.hi, -near * (1 - 1e-14) + 1e-13);
                }
                return k;
            }
            if (c.p > 0) {
                auto root = [&](double v) { return v < 0 ? -std::pow(-v, q) : std::pow(v, q); };
                if (!whole(c.p)) return r.hi < 0 ? Range{1, 0} : keep(std::pow(std::max(0.0, r.lo), q), std::pow(r.hi, q));
                return keep(root(r.lo), root(r.hi));
            }
            if (l >= 0 && r.hi > 0)  // decreasing and positive
                return keep(r.hi < inf ? std::pow(r.hi, q) : 0, r.lo > 0 ? std::pow(r.lo, q) : inf);
            return {l, u};
        }
        default: return {l, u};
    }
}

// Smallest and largest value of f(x) - s x on a bounded interval.
inline Range beside(const Curve& c, double l, double u, double s) {
    double lo = inf, hi = -inf, size = 0;
    auto look = [&](double x) {
        if (!(x >= l && x <= u)) return;
        const double f = value(c, x), g = f - s * x;
        if (std::isnan(g)) return;
        lo = std::min(lo, g);
        hi = std::max(hi, g);
        if (std::isfinite(g)) size = std::max(size, std::fabs(f) + std::fabs(s * x));
    };
    look(l);
    look(u);
    switch (c.op) {
        case Op::abs: look(0); break;
        case Op::entropy: look(std::exp(s - 1)); break;
        case Op::exp: if (s > 0) look(std::log(s)); break;
        case Op::log: if (s > 0) look(1 / s); break;
        case Op::tanh:
            if (s > 0 && s <= 1) {
                const double x = std::atanh(std::sqrt(1 - s));
                look(x);
                look(-x);
            }
            break;
        case Op::sin:
            if (std::fabs(s) <= 1) {
                const double base = std::acos(s);
                for (double way : {base, -base}) {
                    const double first = way + 2 * pi * std::ceil((l - way) / (2 * pi));
                    // Between two of these points the function f(x) - s x moves by -2 pi s, so
                    // the first and the last one are enough.
                    look(first);
                    look(way + 2 * pi * std::floor((u - way) / (2 * pi)));
                }
            }
            break;
        case Op::power: {
            const double t = s / c.p, q = 1 / (c.p - 1);
            if (c.p == 2) { look(s / 2); break; }
            if (t > 0) look(std::pow(t, q));
            if (whole(c.p)) {
                if (even(c.p) && t < 0) look(-std::pow(-t, q));
                if (!even(c.p) && t > 0) look(-std::pow(t, q));
            }
            break;
        }
        default: break;
    }
    const double room = 4e-15 * size + 1e-300;
    return {lo - room, hi + room};
}

// 1 if the function is convex on the interval, -1 if it is concave, 0 if neither is known.
inline int shape(const Curve& c, double l, double u) {
    switch (c.op) {
        case Op::exp: case Op::abs: case Op::entropy: return 1;
        case Op::log: return -1;
        case Op::tanh: return l >= 0 ? -1 : u <= 0 ? 1 : 0;
        case Op::sin: {
            if (u - l > pi) return 0;
            const double k = std::floor(l / pi);
            if (u > (k + 1) * pi) return 0;
            return std::fmod(std::fabs(k), 2.0) == 0 ? -1 : 1;
        }
        case Op::power:
            if (c.p > 0 && c.p < 1) return -1;
            if (even(c.p)) return c.p > 0 || l > 0 || u < 0 ? 1 : 0;
            return l >= 0 ? 1 : u <= 0 ? -1 : 0;
        default: return 0;
    }
}

// Slope of the line that is highest at x among all lines below the function (or lowest among
// all lines above it). The height as a function of the slope is concave, so sections find it.
inline double envelope_slope(const Curve& c, double l, double u, double x, bool below) {
    const double width = u - l;
    const double inner = std::min(std::max(x, l + 1e-7 * width), u - 1e-7 * width);
    const double chord = (value(c, u) - value(c, l)) / width;
    const int form = shape(c, l, u);
    if (form == (below ? 1 : -1)) return slope(c, inner);
    if (form != 0 && std::isfinite(chord)) return chord;
    double low = std::isfinite(chord) ? chord : slope(c, inner), high = low;
    for (int i = 0; i <= 16; ++i) {
        const double d = slope(c, l + width * std::min(std::max(i / 16.0, 1e-6), 1 - 1e-6));
        if (std::isfinite(d)) low = std::min(low, d), high = std::max(high, d);
    }
    auto height = [&](double s) {
        const Range r = beside(c, l, u, s);
        return below ? r.lo + s * x : -(r.hi + s * x);
    };
    const double golden = 0.6180339887498949;
    double a = high - golden * (high - low), b = low + golden * (high - low);
    double fa = height(a), fb = height(b);
    for (int i = 0; i < 48 && high - low > 1e-13 * (1 + std::fabs(low)); ++i) {
        if (fa >= fb) {
            high = b, b = a, fb = fa;
            a = high - golden * (high - low), fa = height(a);
        } else {
            low = a, a = b, fa = fb;
            b = low + golden * (high - low), fb = height(b);
        }
    }
    return fa >= fb ? a : b;
}

// low <= out + ca a + cb b <= high
struct Line {
    int out, a, b;
    double ca, cb, low, high;
    double at(const std::vector<double>& x) const {
        return x[out] + ca * x[a] + (b >= 0 ? cb * x[b] : 0.0);
    }
    double violation(const std::vector<double>& x) const {
        const double v = at(x);
        return std::max(low - v, v - high);
    }
};

inline Range times(Range x, Range y) {
    double lo = inf, hi = -inf;
    for (double a : {x.lo, x.hi})
        for (double b : {y.lo, y.hi}) {
            const double v = a == 0 || b == 0 ? 0 : a * b;
            lo = std::min(lo, v), hi = std::max(hi, v);
        }
    return widened(lo, hi);
}

// Lines that hold on an unbounded interval: tangents of functions that are convex or concave
// on all of it.
template <class Add>
void everywhere(const Curve& c, double l, double u, double x, Add add) {
    const int form = c.op == Op::sin ? 0 : shape(c, l, u);
    x = std::min(std::max(x, l), u);
    // Where the tangent would be too steep for the arithmetic, a gentler one still helps.
    for (int i = 0; i < 60 && form != 0 && !(std::fabs(slope(c, x)) < 1e6); ++i) {
        const double near = std::isfinite(l) ? l : std::isfinite(u) ? u : 0.0;
        x = near + 0.5 * (x - near);
        if (x == near) x = near + (std::isfinite(l) ? 1e-3 : -1e-3);
    }
    if (form == 0) return;
    const double s = slope(c, x), f = value(c, x), at = f - s * x;
    if (!std::isfinite(s) || !std::isfinite(at) || std::fabs(s) > 1e9) return;
    const double room = 8e-15 * (std::fabs(f) + std::fabs(s * x)) + 1e-300;
    add(Line{c.out, c.a, -1, -s, 0, form > 0 ? at - room : -inf, form > 0 ? inf : at + room});
}

// If the argument only takes the values base + k, a convex function lies above the line through
// two neighbours. That line is closer than any tangent.
template <class Add>
void between(const Curve& c, double l, double u, double x, double base, Add add) {
    if (!std::isfinite(l) || !std::isfinite(u)) return;
    const double p = base + std::floor(x - base), q = p + 1;
    const int form = p >= l - 1e-9 && q <= u + 1e-9 ? shape(c, std::min(l, p), std::max(u, q)) : 0;
    if (form == 0) return;
    const double fp = value(c, p), s = value(c, q) - fp, at = fp - s * p;
    if (!std::isfinite(at) || std::fabs(s) > 1e9) return;
    const double room = 1e-14 * (std::fabs(fp) + std::fabs(s * p) + std::fabs(s)) + 1e-300;
    add(Line{c.out, c.a, -1, -s, 0, form > 0 ? at - room : -inf, form > 0 ? inf : at + room});
}

// The most violated valid lines for one function at the point x of a relaxation.
template <class Add>
void support(const Curve& c, const Bounds& b, const std::vector<double>& x, Add add) {
    const double l = b.lb[c.a], u = b.ub[c.a];
    if (c.op == Op::product) {
        const double k = b.lb[c.b], v = b.ub[c.b];
        for (auto [p, q, below] : {std::tuple{l, k, true}, {u, v, true}, {u, k, false}, {l, v, false}}) {
            if (!std::isfinite(p) || !std::isfinite(q)) continue;
            const double r = p * q, room = 1e-15 * std::fabs(r) + 1e-300;
            add(Line{c.out, c.a, c.b, -q, -p, below ? -r - room : -inf, below ? inf : -r + room});
        }
        return;
    }
    if (!(u - l > 0)) {
        const Range r = image(c, l, u);
        add(Line{c.out, c.a, -1, 0, 0, r.lo, r.hi});
        return;
    }
    if (!std::isfinite(l) || !std::isfinite(u)) {
        everywhere(c, l, u, x[c.a], add);
        return;
    }
    for (bool below : {true, false}) {
        const double s = envelope_slope(c, l, u, std::min(std::max(x[c.a], l), u), below);
        if (!std::isfinite(s) || std::fabs(s) > 1e9) continue;
        const Range r = beside(c, l, u, s);
        if (std::isfinite(below ? r.lo : r.hi))
            add(Line{c.out, c.a, -1, -s, 0, below ? r.lo : -inf, below ? inf : r.hi});
    }
}

}  // namespace eiya
