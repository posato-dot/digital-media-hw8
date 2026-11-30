# -*- coding: utf-8 -*-
"""第08讲 提示词策略对比：可复现评分脚本
自动计算：条数、责任人与截止日期是否落到确定值、五要素齐全度、结构可解析性
人工判定：事实/归属是否准确（judge.json，逐条附理由）
"""
import json, re, csv, io, os

BASE = r"C:\Users\hp\WorkBuddy\我的文件\01_作业与项目_长期保留\第08讲_三种提示词策略对比"
OUT = r"C:\Users\hp\WorkBuddy\我的文件\03_底层代码_绝对勿删\第08讲_提示词对比"

gt = json.load(open(os.path.join(OUT, "groundtruth.json"), encoding="utf-8"))
judge = json.load(open(os.path.join(OUT, "judge.json"), encoding="utf-8"))

FILES = {
    "V1": "输出_v1_零样本.md",
    "V2": "输出_v2_角色格式约束.md",
    "V3": "输出_v3_思维链JSON.md",
    "V4": "输出_v4_加验收标准字段.md",
}

NAME = r"(张伟|李娜|王强|陈晨|赵磊|刘洋|周敏)"


def norm_date(s):
    return all_dates(s)[0] if all_dates(s) else None


def all_dates(s):
    out = []
    for m in re.finditer(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", s):
        out.append("%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3))))
    for m in re.finditer(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", s):
        d = "2026-%02d-%02d" % (int(m.group(1)), int(m.group(2)))
        if d not in out:
            out.append(d)
    return out


def parse_v1(txt):
    items, cur = [], None
    for line in txt.splitlines():
        if re.match(r"^\s*\d+\.\s", line):
            if cur:
                items.append(cur)
            cur = [line]
        elif cur is not None:
            cur.append(line)
    if cur:
        items.append(cur)
    out = []
    for block in items:
        t = "\n".join(block).strip()
        out.append({
            "text": t,
            "owner": bool(re.search(NAME, t)),
            "due": norm_date(t), "dues": all_dates(t),
            "priority": bool(re.search(r"\bP[0-2]\b", t)),
            "acceptance": False,
        })
    return out


def parse_v2(txt):
    rows = [l for l in txt.splitlines() if l.strip().startswith("|")]
    rows = [r for r in rows if not re.match(r"^\|[\s\-:|]+\|$", r.strip())]
    rows = rows[1:]  # 表头
    out = []
    for r in rows:
        cells = [c.strip() for c in r.strip().strip("|").split("|")]
        if len(cells) < 5:
            continue
        t = " | ".join(cells)
        out.append({
            "text": t,
            "owner": bool(cells[2]),
            "due": norm_date(cells[3]), "dues": all_dates(cells[3]),
            "priority": bool(re.search(r"\bP[0-2]\b", t)),
            "acceptance": bool(cells[4]),
        })
    return out


def parse_json_out(txt):
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, re.S)
    raw = m.group(1) if m else txt[txt.find("{"):txt.rfind("}") + 1]
    data = json.loads(raw)
    out = []
    for it in data["todos"]:
        t = " ".join(str(v) for v in it.values())
        out.append({
            "text": t,
            "owner": bool(it.get("owner")),
            "due": norm_date(str(it.get("due", ""))), "dues": all_dates(str(it.get("due", ""))),
            "priority": bool(re.search(r"P[0-2]", str(it.get("priority", "")))),
            "acceptance": bool(it.get("acceptance")),
        })
    return out, len(data["todos"])


def score(ver):
    txt = open(os.path.join(BASE, FILES[ver]), encoding="utf-8").read()
    parseable = True
    if ver == "V1":
        items, n = parse_v1(txt), None
        parseable = False  # 散文列表，字段不可直接消费
    elif ver == "V2":
        items, n = parse_v2(txt), None
    else:
        try:
            items, n = parse_json_out(txt)
        except Exception:
            items, n = [], None
            parseable = False

    n = len(items)
    # 完整性：每条 ground truth 找到唯一最佳匹配
    matched, used = {}, set()
    for g in gt["items"]:
        best, best_hit = None, 0
        for i, it in enumerate(items):
            if i in used:
                continue
            hit = sum(1 for k in g["keywords"] if k in it["text"])
            if hit > best_hit:
                best, best_hit = i, hit
        if best is not None and best_hit >= 2:
            matched[g["id"]] = best
            used.add(best)

    completeness = 8 * len(matched)
    # 干扰项误入：把团建/已完成/请假/停电当待办
    noise_kw = ["团建", "脱敏", "请假", "停电"]
    noise = sum(1 for it in items if any(k in it["text"] for k in noise_kw))
    completeness -= 4 * noise
    completeness = max(0, completeness)

    details, acc = [], 0
    for g in gt["items"]:
        if g["id"] not in matched:
            details.append((g["id"], "未覆盖", 0, 0, 0))
            continue
        it = items[matched[g["id"]]]
        own_ok = g["owner"] in it["text"]
        due_ok = g["due"] in (it.get("dues") or [])
        fact = judge[ver][g["id"]]["fact"]
        acc += 2 * own_ok + 2 * due_ok + fact
        details.append((g["id"], "已覆盖", 2 if own_ok else 0, 2 if due_ok else 0, fact))

    elems = sum(it["owner"] + bool(it["due"]) + it["priority"] + it["acceptance"] + 1 for it in items)
    fmt = 5 * (1 if n == 5 else 0) + 10 * min(elems, 25) / 25 + (10 if parseable else 0)
    fmt = round(fmt, 1)
    return {
        "ver": ver, "count": n, "parseable": parseable, "elems": elems,
        "complete": completeness, "accuracy": acc, "format": fmt,
        "total": round(completeness + acc + fmt),
        "details": details, "noise": noise,
    }


rows = [score(v) for v in FILES]

print("=" * 78)
print("第08讲 三种提示词策略对比 · 评分结果（完整性40 / 准确性35 / 格式25）")
print("=" * 78)
print("%-4s %-7s %-9s %-9s %-9s %-8s %s" % ("版本", "条数", "完整性", "准确性", "格式", "总分", "可解析"))
for r in rows:
    print("%-4s %-7d %-9d %-9d %-9s %-8d %s" % (
        r["ver"], r["count"], r["complete"], r["accuracy"], r["format"], r["total"],
        "是" if r["parseable"] else "否"))
print("-" * 78)
for r in rows:
    miss = [d[0] for d in r["details"] if d[1] == "未覆盖"]
    print("%s 逐条：%s%s" % (r["ver"],
          "  ".join("%s[责任%s/时间%s/事实%s]" % (d[0], d[2], d[3], d[4]) for d in r["details"]),
          ("   漏：" + ",".join(miss)) if miss else ""))

with open(os.path.join(OUT, "评分明细.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(["版本", "条数", "完整性(40)", "准确性(35)", "格式(25)", "总分", "结构可解析"])
    for r in rows:
        w.writerow([r["ver"], r["count"], r["complete"], r["accuracy"], r["format"], r["total"],
                    "是" if r["parseable"] else "否"])
    w.writerow([])
    w.writerow(["版本", "待办", "责任人得分(2)", "截止时间得分(2)", "事实得分(3)"])
    for r in rows:
        for d in r["details"]:
            w.writerow([r["ver"], d[0], d[2], d[3], d[4]])

print("\n已写出：评分明细.csv")
