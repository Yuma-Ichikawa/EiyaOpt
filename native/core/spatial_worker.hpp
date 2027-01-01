// One thread of the search over boxes: relaxation, solutions and division of one box at a time.
#pragma once

#include "spatial.hpp"

namespace eiya {

struct Spatial::Worker {
    Spatial& s;
    const Landscape& land;
    int who;
    std::mt19937_64 random;
    Rigor rigor;
    DualSimplex lp;
    Shrinker shrinker;
    Climber climber;
    Curvature curvature;
    Composites composites;
    Model work;
    std::vector<Line> lines;
    std::vector<Plane> planes;
    std::vector<double> x, y;
    std::vector<int> fractional;

    Worker(Spatial& search, int number)
        : s(search), land(search.land), who(number), random(search.settings.seed * 7919 + number),
          shrinker(search.land, search.best), climber(search.land), curvature(search.land), composites(search.land) {}

    void build() {
        const Model& p = land.base;
        work.n = p.n;
        work.m = p.m;
        work.rows = p.rows;
        work.lo = p.lo;
        work.hi = p.hi;
        work.cost = p.cost;
        work.integral = p.integral;
        std::vector<int> at;
        std::vector<double> what;
        for (const Line& l : lines) {
            at.assign(1, l.out);
            what.assign(1, 1.0);
            auto add = [&](int j, double c) {
                if (j < 0 || c == 0) return;
                for (std::size_t i = 0; i < at.size(); ++i)
                    if (at[i] == j) { what[i] += c; return; }
                at.push_back(j);
                what.push_back(c);
            };
            add(l.a, l.ca);
            add(l.b, l.cb);
            work.add_row(at, what, l.low, l.high);
        }
        for (const Plane& t : planes) work.add_row(t.index, t.value, t.low, inf);
        work.finish();
    }

    // Linear programs want limits. Where a variable has none it gets a distant one, and an
    // answer counts only if no price pushes against such a limit (`proven`).
    static constexpr double far = 1e7;
    static Bounds limited(Bounds b) {
        for (std::size_t j = 0; j < b.lb.size(); ++j) {
            if (!std::isfinite(b.lb[j])) b.lb[j] = std::min(-far, b.ub[j] - far);
            if (!std::isfinite(b.ub[j])) b.ub[j] = std::max(far, b.lb[j] + far);
        }
        return b;
    }
    bool leans(const Bounds& real) const {
        double size = 0;
        for (double d : rigor.reduced()) size = std::max(size, std::fabs(d));
        for (std::size_t j = 0; j < real.lb.size(); ++j) {
            const double d = rigor.reduced()[j];
            if (std::fabs(d) > 1e-11 * (1 + size) && !std::isfinite(d > 0 ? real.lb[j] : real.ub[j]))
                return true;
        }
        return false;
    }
    double proven(const Model& q, const Bounds& real, const Bounds& used) {
        const double v = rigor.objective(q, lp.prices(), used);
        return leans(real) ? -inf : v;
    }

    // Where moving away from a limit costs more than there is to gain, the range ends earlier.
    // The prices belong to the bound `here`, which may be weaker than what the box inherited.
    bool priced(Box& n, double here) {
        const double gain = s.cutoff() - here;
        if (!(gain >= 0) || !std::isfinite(gain)) return false;
        bool much = false;
        for (int j = 0; j < land.base.n; ++j) {
            const double d = rigor.reduced()[j], width = n.b.ub[j] - n.b.lb[j];
            if (!(std::fabs(d) * width > gain * 1.02) || std::fabs(d) < 1e-7) continue;
            const double reach = gain / std::fabs(d) * (1 + 1e-9) + 1e-9;
            const double side = d > 0 ? n.b.lb[j] : n.b.ub[j];
            if (!std::isfinite(side) || reach >= width) continue;
            if (d > 0) n.b.ub[j] = side + reach; else n.b.lb[j] = side - reach;
            if (land.base.integral[j])
                n.b.ub[j] = std::floor(n.b.ub[j] + 1e-9), n.b.lb[j] = std::ceil(n.b.lb[j] - 1e-9);
            much = much || reach < 0.9 * width;
        }
        return much;
    }

    // Bound the box with a relaxation. Returns false if the box is done.
    bool relax(Box& n, int rounds) {
        const Model& p = land.base;
        std::vector<signed char> status;
        double last = n.bound, here = -inf;
        int extra = 0;
        x.resize(p.n);
        for (int round = 0;; ++round) {
            build();
            const Bounds used = limited(n.b);
            work.lb = used.lb;
            work.ub = used.ub;
            lp.load(work);
            if (!status.empty()) lp.install(status);
            const long before = lp.iterations;
            LpStatus state = lp.solve(s.cutoff(), 3000 + 20L * work.m, s.stop);
            const auto unsure = [&] {
                return state == LpStatus::trouble ||
                       (state == LpStatus::infeasible &&
                        !(rigor.excludes(work, lp.ray(), used, s.cutoff()) && !leans(n.b)));
            };
            if (!status.empty() && unsure()) {  // once more, without the old basis
                lp.load(work);
                state = lp.solve(s.cutoff(), 3000 + 20L * work.m, s.stop);
            }
            s.pivots += lp.iterations - before;
            if (state == LpStatus::infeasible) {
                if (rigor.excludes(work, lp.ray(), used, s.cutoff()) && !leans(n.b)) return false;
                ++odd;
                return true;  // the numbers do not prove it, so the box is divided
            }
            if (state != LpStatus::trouble)
                n.bound = std::max(n.bound, here = proven(work, n.b, used));
            if (n.bound >= s.cutoff()) return false;
            if (state != LpStatus::optimal) { ++odd; return true; }
            for (int j = 0; j < p.n; ++j) x[j] = std::min(used.ub[j], std::max(used.lb[j], lp.value(j)));
            const bool narrowed = std::isfinite(s.best.load()) && priced(n, here);
            if (narrowed) {
                ++extra;
                if (!shrinker.shrink(n.b, 4)) return false;
                for (int j = 0; j < p.n; ++j) x[j] = std::min(n.b.ub[j], std::max(n.b.lb[j], x[j]));
            }
            // Shorter ranges make better lines, so another look pays.
            const bool again = narrowed && extra <= 3;
            if ((round >= rounds && !again) || s.late()) return true;
            const bool slow = !again && round > (n.depth == 0 ? 10 : 1) && n.bound - last < 1e-3 * std::fabs(s.best.load() - n.bound);
            if (slow) return true;
            last = n.bound;
            // Drop lines that do not matter here, add the ones that are broken.
            status = lp.status();
            std::vector<Line> kept;
            std::vector<signed char> states(status.begin(), status.begin() + p.n + p.m);
            for (std::size_t i = 0; i < lines.size(); ++i)
                if (status[p.n + p.m + i] != eiya::basic)
                    kept.push_back(lines[i]), states.push_back(status[p.n + p.m + i]);
            bool more = false;
            for (const Curve& c : land.curves) {
                if (c.op == Op::affine) continue;
                const auto add = [&](const Line& l) {
                    const double scale = 1 + std::fabs(l.ca) + std::fabs(l.cb);
                    if (l.violation(x) > 1e-7 * scale * (1 + std::fabs(x[l.out]) * 1e-2))
                        kept.push_back(l), states.push_back(eiya::basic), more = true;
                };
                support(c, n.b, x, add);
                if (c.op != Op::product) s.switches.support(c, n.b, x, add);
                if (c.op != Op::product && std::isfinite(s.base_[c.a]))
                    between(c, n.b.lb[c.a], n.b.ub[c.a], x[c.a], s.base_[c.a], add);
            }
            std::size_t used_planes = 0;
            for (std::size_t i = 0; i < planes.size(); ++i) {
                const signed char state = status[p.n + p.m + lines.size() + i];
                if (state == eiya::basic) continue;
                states.push_back(state);
                if (used_planes != i) planes[used_planes] = std::move(planes[i]);
                ++used_planes;
            }
            planes.resize(used_planes);
            composites.support(x, [&](Plane&& t) { planes.push_back(std::move(t)), more = true; });
            if (!more && !again) return true;
            lines = std::move(kept);
            status = std::move(states);
        }
    }
    long odd = 0;

    // Turn a point of the relaxation into a solution.
    void round_and_climb(const Box& n, bool climb) {
        y = x;
        for (int j : land.free)
            if (land.base.integral[j]) y[j] = std::round(y[j]);
        bool fine = false;
        std::vector<double> z = y;
        if (land.complete(z)) {
            land.broken(z, fine);
            if (fine) s.offer(z);
        }
        if (climb && climber.run(y, n.b, 60, s.stop)) s.offer(y);
    }

    // The variable whose division promises most: fractional integers first, then the argument of
    // the function that the relaxation breaks most, weighted by what its lines are worth.
    int choose(const Box& n, double& at) {
        const Model& p = land.base;
        int best = -1;
        double most = 1e-6;
        for (int j = 0; j < p.n; ++j)
            if (p.integral[j] && n.b.ub[j] - n.b.lb[j] > 0.5) {
                const double f = std::fabs(x[j] - std::round(x[j]));
                if (f > most) most = f, best = j;
            }
        if (best >= 0) { at = x[best]; return best; }
        most = 0;
        std::vector<double> worth(p.n, 0.0);
        const auto& price = lp.prices();
        for (std::size_t i = 0; i < lines.size() && p.m + i < price.size(); ++i)
            worth[lines[i].out] += std::fabs(price[p.m + i]);
        std::vector<double> scores(p.n, 0.0);
        auto length = [&](const Bounds& b, int v) { return std::min(b.ub[v] - b.lb[v], far); };
        auto width = [&](int v) { return length(n.b, v) / (1e-12 + length(root, v)); };
        auto wide = [&](int v) { return n.b.ub[v] - n.b.lb[v] > 1e-11 * (1 + std::fabs(x[v])); };
        for (const Curve& c : land.curves) {
            if (c.op == Op::affine) continue;
            const double truth = c.op == Op::product ? x[c.a] * x[c.b] : value(c, x[c.a]);
            double error = std::fabs(x[c.out] - truth);
            if (!std::isfinite(error)) error = 1e6;
            const double score = error * (worth[c.out] + 1e-4);
            if (!(score > 0)) continue;
            const std::vector<int>& decisions = s.behind_[c.out];
            if (decisions.empty()) {
                int j = c.a;
                if (c.op == Op::product && width(c.b) > width(c.a)) j = c.b;
                if (wide(j)) scores[j] += score;
                continue;
            }
            // Dividing a decision tightens every function above it.
            double all = 0;
            for (int j : decisions) all += width(j);
            for (int j : decisions)
                if (wide(j)) scores[j] += score * width(j) / (all + 1e-300);
        }
        ranking.clear();
        for (int j = 0; j < p.n; ++j)
            if (scores[j] > 0) ranking.push_back(j);
        const std::size_t top = std::min<std::size_t>(ranking.size(), 6);
        std::partial_sort(ranking.begin(), ranking.begin() + top, ranking.end(),
                          [&](int i, int j) { return scores[i] > scores[j]; });
        ranking.resize(top);
        if (top) best = ranking[0];
        if (top > 1 && std::isfinite(s.best.load())) best = experienced(n, scores);
        if (best < 0) {  // the relaxation is exact here, or nothing is left to divide
            double widest = 1e-9;
            for (const Curve& c : land.curves) {
                if (c.op == Op::affine) continue;
                const double w = n.b.ub[c.a] - n.b.lb[c.a];
                if (w > widest) widest = w, best = c.a;
            }
            for (int j = 0; j < p.n && best < 0; ++j)
                if (p.integral[j] && n.b.ub[j] > n.b.lb[j]) best = j;
            if (best >= 0) at = middle(n.b)[best];
            return best;
        }
        at = place(n, best);
        return best;
    }
    std::vector<int> ranking;

    // Where to divide the range of a variable.
    double place(const Box& n, int best) const {
        const double l = n.b.lb[best], u = n.b.ub[best], w = u - l;
        if (!std::isfinite(w)) {  // outwards in growing steps
            const double near = std::min(std::max(x[best], -1e5), 1e5);
            return std::isfinite(l)   ? l + std::max({1.0, std::fabs(l), near - l})
                   : std::isfinite(u) ? u - std::max({1.0, std::fabs(u), u - near})
                                      : near;
        }
        const double at = 0.7 * x[best] + 0.3 * (0.5 * (l + u));
        return std::min(std::max(at, l + 0.12 * w), u - 0.12 * w);
    }

    // Among promising variables, take the one whose division has closed most of the gap. Without
    // experience, try both halves: a poor choice high up in the tree multiplies all work below.
    int experienced(const Box& n, const std::vector<double>& scores) {
        double most = -1;
        int choice = ranking[0];
        const std::vector<int> candidates = ranking;
        for (int j : candidates) {
            if (scores[j] < 0.02 * scores[candidates[0]]) break;
            Record r = s.record(j);
            if (r.count < 8 && n.depth < 30) {
                attempt(n, j);
                r = s.record(j);
            }
            const double value = (r.count ? r.sum / r.count : 0) + 1e-3 * scores[j] / scores[candidates[0]];
            if (value > most) most = value, choice = j;
        }
        return choice;
    }
    void attempt(const Box& n, int j) {
        const std::vector<Line> lines_before = lines;
        const std::vector<Plane> planes_before = planes;
        const std::vector<double> x_before = x;
        const long odd_before = odd;
        const double at = place(n, j), gap = s.cutoff() - n.bound;
        const bool integer = land.base.integral[j];
        for (bool up : {false, true}) {
            Box child;
            child.b = n.b;
            child.bound = n.bound;
            child.depth = n.depth + 1;
            if (up) child.b.lb[j] = integer ? std::floor(at) + 1 : at;
            else child.b.ub[j] = integer ? std::floor(at) : at;
            lines = lines_before, planes = planes_before, x = x_before;
            const bool open = child.b.lb[j] <= child.b.ub[j] && shrinker.shrink(child.b, 4) && relax(child, 1);
            if (gap > 0) s.learn(j, open ? (child.bound - n.bound) / gap : 1);
        }
        lines = lines_before, planes = planes_before, x = x_before, odd = odd_before;
    }
    Bounds root;

    // A box in which no function has room left is decided by one point: that of the relaxation,
    // which is exact here, or the box itself if it is a point.
    bool settled(const Box& n) {
        std::vector<double> z = odd ? middle(n.b) : x;
        bool point = true, fine = false;
        for (int j : land.free) {
            point = point && n.b.ub[j] - n.b.lb[j] <= 1e-9 * (1 + std::fabs(z[j]));
            if (land.base.integral[j]) z[j] = std::round(z[j]);
        }
        if (!land.complete(z)) return point;
        land.broken(z, fine, 1);
        if (fine) s.offer(z);
        if (fine && (point || land.cost(z) <= n.bound + s.room(s.best.load()))) return true;
        land.broken(z, fine, 2);
        return point && !fine;
    }

    // Fix one integer variable after the other and let the rows react. False if that fails.
    bool settle_integers(Bounds b) {
        const Model& p = land.base;
        std::vector<int> order;
        for (int j : land.free)
            if (p.integral[j]) order.push_back(j);
        auto distance = [&](int j) { return std::fabs(x[j] - std::round(x[j])); };
        std::sort(order.begin(), order.end(), [&](int i, int j) { return distance(i) < distance(j); });
        for (int j : order) {
            if (b.lb[j] == b.ub[j]) continue;
            double v = std::round(std::min(b.ub[j], std::max(b.lb[j], x[j])));
            bool good = false;
            for (int side = 0; side < 2 && !good; ++side) {
                Bounds c = b;
                c.lb[j] = c.ub[j] = v;
                good = shrinker.shrink(c, 3);
                if (good) b = std::move(c);
                else v += x[j] > v || v == b.lb[j] ? 1 : -1;
                if (!good && (v < b.lb[j] || v > b.ub[j])) return false;
            }
            if (!good) return false;
        }
        y = x;
        for (int j : land.free) y[j] = std::min(b.ub[j], std::max(b.lb[j], y[j]));
        if (!climber.run(y, b, 60, s.stop)) return false;
        s.offer(y);
        return true;
    }

    // Work on one box. True if `next` holds a child to go on with at once.
    bool handle(Box n, Box& next, bool dive) {
        const double before = n.bound, limit = s.cutoff();
        divided = false;
        const bool more = process(n, next, dive);
        if (n.split >= 0 && std::isfinite(limit) && limit > before && std::isfinite(before))
            s.learn(n.split, divided ? (n.bound - before) / (limit - before) : 1);
        return more;
    }
    bool divided = false;

    bool process(Box& n, Box& next, bool dive) {
        ++s.nodes;
        if (!std::isfinite(s.best.load()) && *land.share < 1 &&
            (s.nodes > 20000 || seconds_since(s.began_) > 0.3 * s.settings.seconds))
            *land.share = 1;
        if (const auto known = s.known()) {
            for (std::size_t j = 0; j < n.b.lb.size(); ++j) {
                n.b.lb[j] = std::max(n.b.lb[j], known->lb[j]);
                n.b.ub[j] = std::min(n.b.ub[j], known->ub[j]);
                if (n.b.lb[j] > n.b.ub[j]) { s.draw(n, 2); return false; }
            }
        }
        if (n.bound >= s.cutoff() || !shrinker.shrink(n.b)) { s.draw(n, 2); return false; }
        n.bound = std::max(n.bound, shrinker.interval(n.b));
        lines = n.lines ? *n.lines : std::vector<Line>();
        planes = n.planes ? *n.planes : std::vector<Plane>();
        odd = 0;
        if (!relax(n, n.depth == 0 ? 200 : 4)) { s.draw(n, 2); return false; }
        const bool climb = n.depth < 6 || !std::isfinite(s.best.load()) || random() % 64 == 0;
        if (!odd) round_and_climb(n, climb);
        if (!odd && whole && (std::isfinite(s.best.load()) ? random() % 128 == 0 : n.depth % 4 == 0))
            settle_integers(n.b);
        if (n.bound >= s.cutoff() || !flatten(n)) { s.draw(n, 3); return false; }
        double at = 0;
        if (odd) x = middle(n.b);
        const int j = choose(n, at);
        if (j < 0 && settled(n)) { s.draw(n, 2); return false; }
        if (j < 0) {
            // Too small to divide. Its bound stays part of the answer.
            ++s.unproven;
            std::lock_guard<std::mutex> lock(s.mutex_);
            s.lost_ = std::min(s.lost_, n.bound);
            return false;
        }
        divided = true;
        s.draw(n, 1);
        auto shared = std::make_shared<const std::vector<Line>>(lines);
        auto flat = planes.empty() ? nullptr : std::make_shared<const std::vector<Plane>>(planes);
        const bool above = x[j] > at || (x[j] == at && random() % 2);
        bool more = false;
        for (bool up : {false, true}) {
            Box child;
            child.b = n.b;
            child.bound = n.bound;
            child.depth = n.depth + 1;
            child.parent = n.id;
            child.split = j;
            child.lines = shared;
            child.planes = flat;
            child.convex = n.convex;
            const bool integer = land.base.integral[j];
            const double split = integer ? std::floor(at) : at;
            if (up) child.b.lb[j] = integer ? split + 1 : split; else child.b.ub[j] = split;
            if (!(child.b.lb[j] <= child.b.ub[j])) continue;
            if (dive && up == above) next = std::move(child), more = true;
            else s.push(std::move(child));
        }
        return more;
    }
    const bool whole = std::any_of(land.free.begin(), land.free.end(), [&](int j) { return land.base.integral[j]; });
    // Close to the best plan, boxes would multiply: lines for single functions cannot follow
    // the curved valley around it. But there the objective, together with the rows at their
    // prices, is convex as a whole, and a tangent plane bounds it exactly. False if that ends it.
    bool flatten(Box& n) {
        if (!curvature.useful() || !std::isfinite(s.best.load()) || odd) return true;
        if (!n.convex && n.depth % curvature.pace()) return true;
        n.convex = false;
        const Model& p = land.base;
        std::vector<double> z = x, g, weight;
        for (int round = 0; round < 6; ++round) {
            weight = p.cost;
            for (int i = 0; i < p.m; ++i) {
                const double y = land.defines[i] ? 0 : lp.prices()[i];
                if (y == 0) continue;
                for (int e = p.rows.begin(i); e < p.rows.end(i); ++e)
                    weight[p.rows.index[e]] -= y * p.rows.value[e];
            }
            if (!curvature.convex(n.b, weight)) return true;
            n.convex = true;
            // The best place for a plane is the minimum on the box, then the new relaxation.
            z = x;
            if (round == 0) {
                if (climber.run(z, n.b, 60, s.stop)) {
                    if (integral(z)) s.offer(z);
                } else {
                    z = x;
                }
            }
            if (!climber.tangent(z, weight, g)) return true;
            double low = 0, size = 0;
            for (int j = 0; j < p.n; ++j) low += weight[j] * z[j], size += std::fabs(weight[j] * z[j]);
            for (std::size_t i = 0; i < g.size(); ++i)
                low -= g[i] * z[land.free[i]], size += std::fabs(g[i] * z[land.free[i]]);
            // What rounding may have changed, including the slope itself.
            double loose = 1e-13 * size + 1e-15;
            for (std::size_t i = 0; i < g.size(); ++i) {
                const double edge = std::max(std::fabs(n.b.lb[land.free[i]]), std::fabs(n.b.ub[land.free[i]]));
                loose += 1e-13 * std::fabs(g[i]) * std::min(edge, far);
            }
            Plane t{{}, {}, low - loose};
            for (std::size_t i = 0; i < g.size(); ++i) weight[land.free[i]] -= g[i];
            for (int j = 0; j < p.n; ++j)
                if (weight[j] != 0) t.index.push_back(j), t.value.push_back(weight[j]);
            if (t.index.empty()) return true;
            planes.push_back(std::move(t));
            const double before = n.bound;
            if (!relax(n, 1)) return false;
            if (odd || n.bound - before < 0.1 * (s.best.load() - n.bound)) break;
        }
        return true;
    }
    bool integral(const std::vector<double>& z) const {
        for (int j : land.free)
            if (land.base.integral[j] && std::fabs(z[j] - std::round(z[j])) > 1e-9) return false;
        return true;
    }
    static std::vector<double> middle(const Bounds& b) {
        std::vector<double> v(b.lb.size());
        for (std::size_t j = 0; j < v.size(); ++j) {
            const bool low = std::isfinite(b.lb[j]), high = std::isfinite(b.ub[j]);
            v[j] = low && high ? 0.5 * (b.lb[j] + b.ub[j])
                   : low       ? b.lb[j] + 1 + std::fabs(b.lb[j])
                   : high      ? b.ub[j] - 1 - std::fabs(b.ub[j])
                               : 0;
        }
        return v;
    }
};

}  // namespace eiya
