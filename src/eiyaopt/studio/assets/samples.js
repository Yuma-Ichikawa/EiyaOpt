// Small files to try the autopilot with. They look like what people have on their desks.
const csv = rows => rows.map(r => r.join(",")).join("\n");

const EN = [
  { id: "shifts", symbol: "people", title: "Shift plan", goal: "Plan next week. Every day needs the staff in “need”. Nobody works on a day marked “off” or more than their maximum. Keep the wages low. The table “today” shows the plan we use now.",
    files: { "staff.csv": csv([["name", "wage per day", "max days", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], ["Ann", 160, 5, "", "", "", "", "", "off", "off"], ["Ben", 140, 5, "", "off", "", "", "", "", ""], ["Cho", 120, 4, "off", "", "", "", "", "", ""], ["Dan", 110, 3, "", "", "off", "off", "", "", ""], ["Eva", 150, 5, "", "", "", "", "off", "", ""], ["Finn", 105, 4, "", "", "", "", "", "off", ""]]),
      "need.csv": csv([["day", "need"], ["Mon", 3], ["Tue", 3], ["Wed", 3], ["Thu", 3], ["Fri", 4], ["Sat", 4], ["Sun", 3]]),
      "today.csv": csv([["name", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], ["Ann", "x", "x", "x", "x", "x", "", ""], ["Ben", "", "", "x", "x", "x", "x", "x"], ["Cho", "", "x", "", "", "x", "x", "x"], ["Dan", "", "", "", "", "", "x", "x"], ["Eva", "x", "x", "x", "x", "", "x", ""], ["Finn", "x", "", "", "", "x", "", ""]]) } },
  { id: "delivery", symbol: "truck", title: "Deliveries", goal: "Decide which warehouse supplies which shop, at the lowest cost. A shop can get its crates from several warehouses. A warehouse that is used costs its fixed amount per week.",
    files: { "warehouses.csv": csv([["warehouse", "capacity", "fixed cost"], ["North", 180, 900], ["Harbour", 220, 1300], ["East", 150, 700], ["Airport", 200, 1500]]),
      "freight per crate.csv": csv([["shop", "crates needed", "North", "Harbour", "East", "Airport"], ["Old Town", 60, 4, 7, 9, 6], ["Station", 45, 6, 3, 8, 5], ["Market", 70, 8, 4, 5, 7], ["Campus", 35, 5, 9, 3, 4], ["Riverside", 50, 9, 5, 4, 8], ["Hilltop", 40, 3, 8, 7, 5]]) } },
  { id: "budget", symbol: "bag", title: "Budget", goal: "We have 500 thousand dollars and 14 people-months. Pick the projects with the highest yearly benefit. The new website needs the customer database. At most two marketing projects.",
    files: { "projects.csv": csv([["project", "area", "cost (thousand)", "people-months", "yearly benefit (thousand)"], ["Customer database", "IT", 120, 4, 90], ["New website", "IT", 90, 3, 130], ["Trade fair", "Marketing", 60, 1, 55], ["Loyalty programme", "Marketing", 80, 2, 95], ["Radio campaign", "Marketing", 110, 1, 105], ["Warehouse robots", "Operations", 260, 5, 240], ["Solar roof", "Operations", 150, 2, 100], ["Route planning", "Operations", 70, 2, 88]]) } },
];
const JA = [
  { id: "shifts", symbol: "people", title: "シフト表", goal: "来週のシフトを組みたい。各日に「必要人数」が要る。「休」の日と最大日数は守る。人件費をなるべく安く。「現在」の表が、今の勤務表。",
    files: { "スタッフ.csv": csv([["名前", "日給", "最大日数", "月", "火", "水", "木", "金", "土", "日"], ["青木", 16000, 5, "", "", "", "", "", "休", "休"], ["石田", 14000, 5, "", "休", "", "", "", "", ""], ["上田", 12000, 4, "休", "", "", "", "", "", ""], ["江口", 11000, 3, "", "", "休", "休", "", "", ""], ["大野", 15000, 5, "", "", "", "", "休", "", ""], ["加藤", 10500, 4, "", "", "", "", "", "休", ""]]),
      "必要人数.csv": csv([["曜日", "必要人数"], ["月", 3], ["火", 3], ["水", 3], ["木", 3], ["金", 4], ["土", 4], ["日", 3]]),
      "現在.csv": csv([["名前", "月", "火", "水", "木", "金", "土", "日"], ["青木", "○", "○", "○", "○", "○", "", ""], ["石田", "", "", "○", "○", "○", "○", "○"], ["上田", "", "○", "", "", "○", "○", "○"], ["江口", "", "", "", "", "", "○", "○"], ["大野", "○", "○", "○", "○", "", "○", ""], ["加藤", "○", "", "", "", "○", "", ""]]) } },
  { id: "delivery", symbol: "truck", title: "配送", goal: "どの倉庫からどの店に送るかを、費用の合計が最も安くなるように決めたい。1 つの店に複数の倉庫から送ってもよい。使う倉庫には週ごとの固定費がかかる。",
    files: { "倉庫.csv": csv([["倉庫", "出荷能力", "固定費"], ["北", 180, 90000], ["港", 220, 130000], ["東", 150, 70000], ["空港", 200, 150000]]),
      "1箱あたりの運賃.csv": csv([["店", "必要な箱数", "北", "港", "東", "空港"], ["旧市街", 60, 400, 700, 900, 600], ["駅前", 45, 600, 300, 800, 500], ["市場", 70, 800, 400, 500, 700], ["大学", 35, 500, 900, 300, 400], ["川沿い", 50, 900, 500, 400, 800], ["丘の上", 40, 300, 800, 700, 500]]) } },
  { id: "budget", symbol: "bag", title: "予算配分", goal: "予算は 5,000 万円、使える人手は 14 人月。年間の効果が最も大きくなる企画を選びたい。新サイトには顧客データベースが必要。マーケティングは 2 件まで。",
    files: { "企画.csv": csv([["企画", "分野", "費用（万円）", "人月", "年間効果（万円）"], ["顧客データベース", "IT", 1200, 4, 900], ["新サイト", "IT", 900, 3, 1300], ["展示会", "マーケティング", 600, 1, 550], ["会員制度", "マーケティング", 800, 2, 950], ["ラジオ広告", "マーケティング", 1100, 1, 1050], ["倉庫ロボット", "業務", 2600, 5, 2400], ["太陽光パネル", "業務", 1500, 2, 1000], ["配送計画", "業務", 700, 2, 880]]) } },
];
export const samples = lang => (lang === "ja" ? JA : EN);
