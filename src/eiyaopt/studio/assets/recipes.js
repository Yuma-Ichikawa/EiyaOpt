// Prepared recipes for the examples, so that the first try needs no AI. An AI writes the same kind
// of recipe for documents of your own. The browser test runs each of them in both languages.
const shifts = ({ staff, need, now, name, wage, most, day, count, work, off }) => `days = [n["${day}"] for n in ${need}]
work = {(s["${name}"], d): choice("${work}", s["${name}"], d) for s in ${staff} for d in days}
for n in ${need}:  # rule 1
    limit(n["${day}"], total(work[s["${name}"], n["${day}"]] for s in ${staff}) >= n["${count}"])
for s in ${staff}:  # rule 2, rule 3
    limit(s["${name}"], total(work[s["${name}"], d] for d in days) <= s["${most}"])
    for d in days:
        if s[d]: limit(f"{s['${name}']} ${off} {d}", work[s["${name}"], d] == 0)
for s in ${now}:
    for d in days:
        if s[d]: today(work[s["${name}"], d], 1)
minimize(total(s["${wage}"] * work[s["${name}"], d] for s in ${staff} for d in days))`;
const delivery = ({ sites, freight, site, capacity, fixed, shop, crates, send, open }) => `send = {(w["${site}"], f["${shop}"]): integer("${send}", w["${site}"], f["${shop}"]) for w in ${sites} for f in ${freight}}
for f in ${freight}:  # rule 1
    limit(f["${shop}"], total(send[w["${site}"], f["${shop}"]] for w in ${sites}) == f["${crates}"])
for w in ${sites}:  # rule 2
    limit(w["${site}"], total(send[w["${site}"], f["${shop}"]] for f in ${freight}) <= w["${capacity}"])
minimize(  # rule 3
    total(f[w["${site}"]] * send[w["${site}"], f["${shop}"]] for w in ${sites} for f in ${freight})
    + total(w["${fixed}"] * used("${open}", w["${site}"], total(send[w["${site}"], f["${shop}"]] for f in ${freight})) for w in ${sites}))`;
const budget = ({ table, project, area, cost, months, benefit, money, people, site, base, kind, go, names }) => `do = {p["${project}"]: choice("${go}", p["${project}"]) for p in ${table}}
limit("${names[0]}", total(p["${cost}"] * do[p["${project}"]] for p in ${table}) <= ${money})  # rule 1
limit("${names[1]}", total(p["${months}"] * do[p["${project}"]] for p in ${table}) <= ${people})  # rule 2
limit("${names[2]}", do["${site}"] <= do["${base}"])  # rule 3
limit("${names[3]}", total(do[p["${project}"]] for p in ${table} if p["${area}"] == "${kind}") <= 2)  # rule 4
maximize(total(p["${benefit}"] * do[p["${project}"]] for p in ${table}))`;
const routes = ({ stops, times, stop, crates, closes, depot, drive, load, arrive }) => `drive = trips("${drive}", "${depot}", [s["${stop}"] for s in ${stops}], vehicles=3)  # rule 1
carry(drive, "${load}", {s["${stop}"]: s["${crates}"] for s in ${stops}}, max=75)  # rule 2
clock(drive, "${arrive}", ${times}, stay=6, closes={s["${stop}"]: s["${closes}"] for s in ${stops}})  # rule 3
minimize(distance(drive, ${times}))`;
const RECIPES = {
  en: {
    shifts: shifts({ staff: "staff", need: "need", now: "today_table", name: "name", wage: "wage per day", most: "max days", day: "day", count: "need", work: "works", off: "off on" }),
    delivery: delivery({ sites: "warehouses", freight: "freight_per_crate", site: "warehouse", capacity: "capacity", fixed: "fixed cost", shop: "shop", crates: "crates needed", send: "crates", open: "open" }),
    budget: budget({ table: "projects", project: "project", area: "area", cost: "cost (thousand)", months: "people-months", benefit: "yearly benefit (thousand)", money: 500, people: 14, site: "New website", base: "Customer database", kind: "Marketing", go: "do", names: ["budget", "people", "website needs database", "marketing"] }),
    routes: routes({ stops: "stops", times: "minutes", stop: "stop", crates: "crates", closes: "closes after (minutes)", depot: "Depot", drive: "drive", load: "load", arrive: "arrive" }),
  },
  ja: {
    shifts: shifts({ staff: "スタッフ", need: "必要人数", now: "現在", name: "名前", wage: "日給", most: "最大日数", day: "曜日", count: "必要人数", work: "出勤", off: "休み" }),
    delivery: delivery({ sites: "倉庫", freight: "t_1箱あたりの運賃", site: "倉庫", capacity: "出荷能力", fixed: "固定費", shop: "店", crates: "必要な箱数", send: "箱数", open: "使う" }),
    budget: budget({ table: "企画", project: "企画", area: "分野", cost: "費用（万円）", months: "人月", benefit: "年間効果（万円）", money: 5000, people: 14, site: "新サイト", base: "顧客データベース", kind: "マーケティング", go: "実施", names: ["予算", "人手", "新サイトの前提", "マーケティング"] }),
    routes: routes({ stops: "店", times: "所要分", stop: "店", crates: "箱数", closes: "受付終了（分）", depot: "倉庫", drive: "運転", load: "積荷", arrive: "到着" }),
  },
};
const RULES = {
  en: {
    shifts: ["Every day has the staff it needs", "Nobody works on a day marked “off”", "Nobody works more than their maximum"],
    delivery: ["Every shop gets the crates it needs", "No warehouse sends more than its capacity", "A warehouse that is used costs its fixed amount"],
    budget: ["At most 500 thousand dollars", "At most 14 people-months", "The new website needs the customer database", "At most two marketing projects"],
    routes: ["Every stop is visited once, by at most three vans", "A van holds 75 crates", "Unloading takes 6 minutes, and every stop is reached before it closes"],
  },
  ja: {
    shifts: ["各日に必要な人数がいる", "「休」の日には入れない", "最大日数を超えない"],
    delivery: ["どの店にも必要な箱数が届く", "倉庫の出荷能力を超えない", "使う倉庫には固定費がかかる"],
    budget: ["費用は 5,000 万円まで", "人手は 14 人月まで", "新サイトには顧客データベースが必要", "マーケティングは 2 件まで"],
    routes: ["3 台までの車で、各店を 1 回ずつ回る", "1 台に積めるのは 75 箱", "荷下ろしは 6 分。受付終了までに着く"],
  },
};
const UNITS = {
  en: { shifts: "$", delivery: "$", budget: "thousand dollars", routes: "minutes" },
  ja: { shifts: "円", delivery: "円", budget: "万円", routes: "分" },
};
export const prepared = (lang, id) => ({ recipe: RECIPES[lang][id], rules: RULES[lang][id], unit: UNITS[lang][id] });
