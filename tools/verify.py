#!/usr/bin/env python3
"""Recompute a CacheScope JSON report with the Python standard library.

No JavaScript, symbolic matching, greedy reduction or external service.
All positions in the input document count from one.
"""
import argparse
from collections import OrderedDict
from itertools import groupby
import json
from pathlib import Path
import re
import sys

if __package__:
    from .replay_check import (EXHAUSTIVE_LIMIT, accepts, check_lengths, details,
                               exhaustive, misses, original_event)
else:  # python3 tools/verify.py
    from replay_check import (EXHAUSTIVE_LIMIT, accepts, check_lengths, details,
                               exhaustive, misses, original_event)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def same(name, actual, expected):
    # Python would silently accept True == 1 and 3.0 == 3 here.
    require(json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True),
            f"{name} 与独立重算不一致")


def integer(x, low, high, name):
    require(type(x) is int and low <= x <= high, f"{name} 必须为 {low} 到 {high} 的整数")
    return x


def read_input(path):
    with path.open(encoding="utf-8", newline="") as stream:
        text = stream.read(2_000_001)
    require(len(text) <= 2_000_000, "原文件超过 2000000 个字符")
    # Python str.split also accepts NEXT LINE and four ASCII control
    # characters that ECMAScript does not classify as whitespace.
    require(not re.search("[\x1c-\x1f\x85]", text), "原文件分隔符无效")
    text = text.replace("\ufeff", " ").replace("，", ",")
    require(all(group.strip() for group in text.split(",")), "原文件含空字段")
    words = text.replace(",", " ").split()
    require(1 <= len(words) <= 100_000, "原文件应有 1 至 100000 项")
    require(all(re.fullmatch("[0-9]+", w) for w in words), "原文件应仅含十进制页号")
    digits = [w.lstrip("0") or "0" for w in words]
    require(all(len(w) <= 10 and int(w) <= 4_294_967_295 for w in digits), "原文件页号越界")
    return [int(w) for w in digits]


def object_fields(items):
    """Reject ambiguous reports instead of keeping the last duplicate."""
    fields = dict(items)
    require(len(items) == len(fields), "JSON 同一对象中有重复字段")
    return fields


def invalid_number(_):
    raise ValueError("JSON 不接受 NaN 或无穷数")


def check_replay(report, pages, a, b, maximum, label, seed=None):
    expected, small, large = details(pages, a, b, seed)
    expected["lru"] = [misses(pages, k, True) for k in range(1, maximum + 1)]
    for key, value in expected.items():
        same(f"{label}.{key}", report[key], value)
    return small, large


def selected(pages, positions):
    require(type(positions) is list and 0 < len(positions) <= len(pages), "保留位置数量错误")
    last, result = 0, []
    for i in positions:
        last = integer(i, last + 1, len(pages), "原下标（必须严格递增）")
        result.append(pages[i - 1])
    return result


def greedy_checks(e, pages, a, b, lower, target):
    greedy, stats = e["greedy"], e["stats"]
    kept = selected(pages, greedy["positions"])
    length = len(kept)
    require(accepts(kept, greedy["positions"], a, b, target), "贪心结果不满足目标")
    require(length >= lower, "贪心长度低于通用下界")
    limit = integer(stats["limit"], 0, 20_000_000, "删减预算")
    used = integer(stats["references"], 0, limit, "试验重放总访问数")
    checked = integer(stats["checked"], 0, length, "末轮单删检查数")
    seeded = integer(stats["seedLength"], length, len(pages), "起始候选长度")
    trials = integer(stats["trials"], checked, used, "重放试验次数")
    blocks = integer(stats["blocks"], 0, trials, "成功删块数")
    singles = integer(stats["singles"], 0, trials, "成功单删数")
    require(blocks + singles + checked <= trials and blocks + singles <= seeded - length,
            "删减次数超出可用试验次数或可删除项数")
    require(blocks or singles == seeded - length, "没有成功删块却缺少单删记录")
    require(trials * lower <= used <= trials * (seeded-1), "重放总量与试验次数不符")
    require(not checked or length > lower, "已达到通用下界却继续单删")
    require(checked * (length - 1) <= used, "单删检查超过重放总量")
    kind = "bound" if length == lower else "single" if checked == length else "partial"
    same("贪心状态", greedy["status"], kind)
    same("删减中断标记", stats["exhausted"], kind == "partial")
    if kind == "partial":
        require(limit-used < length-1, "试删余额仍足以检查任一非空删除")
    for i in range(checked):
        trial = kept[:i] + kept[i + 1:]
        at = greedy["positions"]
        require(not accepts(trial, at[:i] + at[i + 1:], a, b, target), f"贪心第 {i+1} 项实际可以删除")
    return kept, kind, checked


def possible_late_equality(pages, a, target):
    """Test both necessary alternatives using one-based source steps."""
    b, s = target["largeLoad"], target["smallLoad"]
    e, t = target["eviction"], target["revisit"]
    x, y = target["page"], pages[e-1]
    if len(set(pages[b:s-1]) - {x}) >= a and len(set(pages[e:t-1]) - {x,y}) >= 2:
        return True
    # For the second pattern work backward from the last available y.
    last = max((i for i in range(b-1) if pages[i] == y), default=0)
    visits = [i for i in range(last) if pages[i] == x]
    return bool(visits and visits[-1] - visits[0] > a)


def overlap_check(pages, a, b, initial):
    """Binary search the maximum overlap using range sums, not a heap."""
    threshold = 2*a + b + 6 - initial
    if threshold <= 0:
        return None
    runs = [p for p, _ in groupby(pages)]
    visits = {}
    for i, p in enumerate(runs[:-1], 1):
        visits.setdefault(p, []).append(i)
    intervals = []
    for times in visits.values():
        if len(times) < 3 or times[-1] - times[0] < b + 2:
            continue
        options = [j for j in times[1:-1] if j - times[0] > a
                   and j + b + 2 <= len(runs) and j + 2 <= times[-1]]
        if options:
            intervals.append((times[0], max(options)))
    require(len(intervals) >= b-a+1, "正差记录中的可配对页数不足")

    def possible(width):
        # [left,right] can cover a segment of this width beginning
        # anywhere in [left,right-width+1].
        diff = [0] * (len(runs) + 2)
        for left, right in intervals:
            if right - left + 1 >= width:
                diff[left] += 1
                diff[right - width + 2] -= 1
        active = 0
        for change in diff:
            active += change
            if active >= b-a+1:
                return True
        return False

    lo, hi = 0, threshold + 1
    while hi-lo > 1:
        mid = (lo+hi)//2
        if possible(mid):
            lo = mid
        else:
            hi = mid
    return lo if lo < threshold else None


def search_checks(search, count, a, b, large, target, lower, initial, upper, floor, length):
    """Check necessary accounting identities, without repeating the search."""
    same("搜索区间", [search["lower"], search["upper"]], [initial, upper])
    require(length <= upper, "证据比初始上界更长")
    budget = integer(search["limit"], 0, 2_000_000, "搜索预算")
    states = integer(search["states"], 0, budget, "展开次数")
    direct = integer(search["direct"], 0, states, "原位回溯次数")
    bindings = integer(search["bindings"], 0, budget - states, "匹配次数")
    anchors = integer(search["anchors"], 0, min(budget // 4, large), "重访尝试次数")
    rebuild = integer(search["anchorOps"], anchors, min(bindings, budget // 4), "重访重建操作数")
    plans = integer(search["plans"], 0, states - direct, "完整动作序列数")
    indexed = integer(search["indexed"], 0, count, "保留检索长度")
    regions = integer(search["regions"], 0, indexed, "区段数")
    if upper == initial or not budget:
        require(not (indexed or regions or bindings or states), "未启用搜索却有搜索记录")
    else:
        require(1 <= regions and regions * initial <= indexed, "检索区段与总长度不符")
        if target:
            same("保留原事件的检索范围", [regions, indexed], [1, target["revisit"]])
    require(bool(anchors) == bool(rebuild), "重访次数与重建操作数不符")
    if anchors:
        require(indexed >= 2 * initial, "重访尝试的检索区段过短")
        if target:
            permitted = (target["smallLoad"] == target["largeLoad"] or
                         (target["smallLoad"] > target["largeLoad"] and b == a + 1))
            require(anchors == 1 and permitted, "固定事件重访错误")
    require(floor - initial <= states, "排除的长度多于展开次数")
    require(plans or bindings == rebuild, "无完整动作序列却有额外匹配次数")
    if direct:
        require(floor > lower or floor > 32, "小规模通用取等层不会进行原位回溯")
    if length < upper:
        if not states:
            require(anchors and length == initial, "搜索未提供达到下界的重建结果")
        else:
            require((plans and bindings > rebuild) or direct >= length,
                    "搜索未提供可行的匹配记录")
    if search["stop"] == "budget":
        require(states + bindings == budget, "搜索预算未耗尽")


def verify_single(report, original=None):
    """Return notes and independent lower and upper bounds (or None)."""
    same("格式版本", report["schema"], "cachescope/1")
    goal = report["goal"]
    require(goal in ("anomaly", "crossing"), "未知的缩减目标")
    pages = report["pages"]
    require(type(pages) is list and 1 <= len(pages) <= 100_000, "页号数量无效")
    for p in pages:
        integer(p, 0, 4_294_967_295, "页号")
    if original is not None:
        same("原文件页号", pages, original)
    same("原长度", report["length"], len(pages))
    same("页号种数", report["unique"], len(set(pages)))
    maximum = integer(report["maximum"], 2, 128, "容量上限")
    a = integer(report["a"], 1, maximum - 1, "小容量")
    b = integer(report["b"], a + 1, maximum, "大容量")
    fifo = [misses(pages, k) for k in range(1, maximum + 1)]
    same("FIFO 曲线", report["fifo"], fifo)
    pairs = [dict(a=i + 1, b=j + 1, delta=fifo[j] - fifo[i])
             for j in range(maximum) for i in range(j) if fifo[j] > fifo[i]]
    pairs.sort(key=lambda d: (-d["delta"], d["b"] - d["a"], d["a"]))
    same("所有容量对", report["pairs"], pairs)
    seed = set()
    small, large = check_replay(report, pages, a, b, maximum, "原记录", seed)
    # Same theorem as docs/bound.md. Only tiny inputs get a formula-free proof.
    lower = None if b >= 2*a - 1 else max(a + 1, 2*(b - a + 1)) + (b - a + 1) + b + 2
    same("通用下界", report["bound"], lower)
    notes = [f"原记录 {len(pages)} 项，容量 {a}→{b}，FIFO {small}→{large}，"
             f"共 {len(pairs)} 对异常。已复算曲线和关键事件。"]
    e = report["evidence"]
    if large <= small:
        same("非正差不应附证据", e, None)
        return notes + ["所选容量对没有总量异常。"], None, None

    require(type(e) is dict and lower is not None, "正差必须给出证据和下界")
    indices = range(1, len(pages) + 1)
    target = original_event(report["explanation"]["crossing"], indices) if goal == "crossing" else None
    kept = selected(pages, e["positions"])
    same("证据页号", e["pages"], kept)
    left, right = check_replay(e, kept, a, b, maximum, "证据")
    require(right > left, "证据重放没有总量异常")
    same("证据缺页", [e["small"], e["large"]], [left, right])
    event = original_event(e["explanation"]["crossing"], e["positions"])
    same("证据事件原位", e["event"], event)
    if target:
        require(event == target and e["firstCross"] == len(kept), "未保留原记录首次反超事件")
        notes.append("目标为保留首次反超。两次装入、逐出和重访均在原位，后文的最短性仅针对这一目标。")
    greedy, kind, checked = greedy_checks(e, pages, a, b, lower, target)
    # Only the guided greedy phase is confined to this set. An exact
    # solution may recover a double hit or use a later source position.
    same("删除起点长度", e["stats"]["seedLength"], len(seed))
    require(seed.issuperset(e["greedy"]["positions"]), "贪心保留了删除起点之外的原位")
    length = len(kept)
    initial = lower
    if target and target["smallLoad"] > target["largeLoad"]:
        initial += 3 + int(not possible_late_equality(pages, a, target))
    elif target and target["smallLoad"] < target["largeLoad"]:
        initial += max(4, 2*b + 3 + (b-a+1) + 2 - lower)
    search = e["search"]
    same("装入次序下界", search["eventLower"], initial)
    prefix = pages[:target["revisit"]] if target else pages
    overlap = overlap_check(prefix, a, b, initial) if len(greedy) > initial else None
    same("配对区间重合长度", search["overlap"], overlap)
    if overlap is not None:
        initial = 2*a + b + 6 - overlap
        require(search["anchors"] == 0, "区间提高下界时不应尝试原重建")
        notes.append(f"用差分数组和二分复算配对区间最大公共长度 {overlap}，下界提高到 {initial} 项。")
    floor = integer(e["floor"], initial, length, "当前下界")
    search_checks(search, len(pages), a, b, large, target, lower, initial, len(greedy), floor, length)
    if length == len(greedy):
        same("同长时保留贪心位置", e["positions"], e["greedy"]["positions"])
    if floor < length:
        require(length == len(greedy), "截断时应保留贪心结果")
        require(search["stop"] in ("budget", "depth"), "截断原因错误")
        if search["stop"] == "depth":
            require(search["limit"] and floor > max(32, lower), "搜索未达到一般深度限制")
        expected = kind
    else:
        same("搜索结束原因", search["stop"], "found" if length < len(greedy) else "closed")
        expected = "bound" if length == lower else "exact"
    same("最短性声明", e["status"], expected)
    notes.append(f"贪心 {len(greedy)} 项，末轮单删复查 {checked} 项。"
                 f"证据 {length} 项，下标及页号吻合，冷启动 FIFO {left}→{right}。")

    if len(pages) <= EXHAUSTIVE_LIMIT:
        counts = exhaustive(pages, a, b, target, indices)
        optimum = min(counts)
        require(floor <= optimum <= length, "报告区间与穷举真值矛盾")
        notes.append(f"穷举 {2**len(pages)} 个下标子集，最短 {optimum} 项，"
                     f"最短解 {counts[optimum]} 个。")
        if len(greedy) < len(pages):
            sub = exhaustive(greedy, a, b, target, e["greedy"]["positions"])
            notes.append(f"只在贪心结果中重选，穷举得最短 {min(sub)} 项。")
        return notes, optimum, optimum
    if length == lower:
        return notes + ["证据达到通用下界，最短性依赖 docs/bound.md 的证明。"], lower, lower
    if length == initial and overlap is not None:
        return notes + ["证据达到配对区间下界，最短性依赖 docs/interval.md 的证明。"], initial, initial
    if length == initial:
        return notes + ["证据达到给定装入顺序的长度下界，条件最短性依赖 docs/loads.md 的证明。"], initial, initial
    low, high, runs, tried = check_lengths(pages, a, b, target, initial, length)
    require(floor <= high, "报告下界超过独立枚举找到的可行解长度")
    if tried:
        notes.append(f"从定理下界 {initial} 项起，在 {runs} 个连续段中独立检查了 {tried} 个组合。")
    if low == high:
        notes.append(f"结合下界和逐长度枚举，最短为 {low} 项。" +
                     ("报告中的证据还能缩短。" if high < length else ""))
    else:
        notes.append(f"未在额外枚举限额内确认最短，独立核验支持区间 [{low}, {high}]。")
    return notes, low, high


def gap_check(pages, event, a, b, bound):
    """Use one-based positions and the a-th distinct non-x first occurrence."""
    x = event["page"]
    B, S, E = (event[key] for key in ("largeLoad", "smallLoad", "eviction"))
    if S <= B:
        return None
    middle = set(pages[B:S-1]) - {x}
    if len(middle) >= a:
        return None
    usable = middle - {pages[E-1]}
    start = pages.index(x) + 1
    first = {}
    for i in range(start+1, B):
        if pages[i-1] != x:
            first.setdefault(pages[i-1], i)
    threshold = list(first.values())[a-1] if len(first) >= a else B
    old = next((j for j in range(threshold+1, B) if pages[j-1] == x), None)
    space = None if old is None else len(set(pages[old:S-1]) - {x})
    k = None
    if space is None or space < a:
        lower = bound + b + 3
    else:
        left, right = set(pages[old:B-1]), set(pages[S:E])
        k = len((left & right) - usable - {x})
        lower = 2*a + b + 5 - len(usable) + max(0, b-a+2-k)
    return dict(distinct=len(middle), width=len(usable), earliest=old, room=space,
                bridges=k, lower=lower)


def replay_cuts(pages, a, b, current, target, cuts, budget):
    """Replay successful local rounds without trusting the final positions."""
    for cut in cuts:
        require(type(cut) is list and len(cut) <= 2, "每轮最多主动删除两项")
        if cut:
            selected(pages, cut)  # strict order, integer values
        budget -= len(current)
        require(budget >= 0, "联合删除前缀处理数不足")
        keep = []
        left, right = OrderedDict(), OrderedDict()
        omitted = 0
        for i in current:
            p = pages[i-1]
            if p in left and p in right:
                continue
            if i in cut:
                omitted += 1
                continue
            keep.append(i)
            for q, capacity in [(left,a),(right,b)]:
                if p not in q:
                    if len(q) == capacity:
                        q.popitem(last=False)
                    q[p] = None
        require(omitted == len(cut) and len(keep) < len(current), "联合删除记录与当前证据不符")
        require(accepts(selected(pages,keep),keep,a,b,target), "联合删除中途丢失固定事件")
        current = keep
    return current


def verify_comparison(report, original=None):
    refined = report["schema"] == "cachescope/compare/2"
    free, fixed, comp = (report[key] for key in ("free", "fixed", "comparison"))
    same("第一份目标", free["goal"], "anomaly")
    free_notes, known_free, upper_free = verify_single(free, original)
    if known_free is None:
        same("非正差不得比较", [fixed, comp], [None, None])
        return free_notes, False

    pages, a, b = free["pages"], free["a"], free["b"]
    same("第二份目标", fixed["goal"], "crossing")
    fixed_notes, known_fixed, upper_fixed = verify_single(fixed, pages)
    for field in ("maximum", "a", "b"):
        same("同一容量设置", fixed[field], free[field])
    f, c = free["evidence"], fixed["evidence"]
    for kind in ("search", "stats"):
        same("两条单目标路线的预算", f[kind]["limit"], c[kind]["limit"])

    source = original_event(free["explanation"]["crossing"], range(1, len(pages)+1))
    gap = gap_check(pages, source, a, b, free["bound"])
    same("装入间隔", comp["gap"], gap)
    lf = f["floor"]
    lc = max(lf, c["floor"], gap["lower"] if gap else 0)
    require(lc <= upper_fixed, "比较下界与已核验的固定解矛盾")
    known_fixed = max(known_fixed, known_free, gap["lower"] if gap else 0)
    attempts = comp["attempts"]
    require(type(attempts) is list and len(attempts) <= 5, "额外候选数错误")
    pending = list(reversed(attempts))
    candidates = []

    def add(name, positions, pinned):
        word = selected(pages, positions)
        data, left, right = details(word, a, b)
        event = original_event(data["explanation"]["crossing"], positions)
        valid = event == source and data["firstCross"] == len(word)
        require(right > left, f"{name} 未复现总量异常")
        require(not pinned or valid, f"{name} 未保留原事件")
        require(len(word) >= max(lf, known_free), "自由下界超过已有解")
        require(not valid or len(word) >= max(lc, known_fixed), "固定下界超过已有解")
        candidates.append(dict(source=name, positions=positions, event=event,
                               small=left, large=right, fixed=valid))

    def best(pinned):
        # Shortest among all compatible candidates. A goal's own result
        # wins a tie, then follow the recorded order of the extra trials.
        wanted = "crossing" if pinned else "anomaly"
        return min((w for w in candidates if w["fixed"] or not pinned),
                   key=lambda w: (len(w["positions"]), w["source"] != wanted))

    def state():
        def bounds(lower, result):
            return dict(floor=lower, upper=len(result["positions"]), source=result["source"])

        left, right = bounds(lf, best(False)), bounds(lc, best(True))
        return dict(free=left, fixed=right,
                    extra=[max(0, lc - left["upper"]), right["upper"] - lf])

    add("anomaly", f["positions"], False)
    add("crossing", c["positions"], True)
    limit = f["search"]["limit"]
    rebuild = (limit and b >= 6 and b == a+1 and source["largeLoad"] < source["smallLoad"]
               and lc < len(best(True)["positions"]))
    ops = integer(comp["operations"], 0, limit, "额外重建操作数")
    require(bool(ops) == bool(rebuild), "重建前提与操作数不符")
    if pending and pending[-1]["source"] == "gap":
        item = pending.pop()
        require(rebuild and item["references"] is None and len(item["positions"]) < len(best(True)["positions"]),
                "额外间隔构造不符合条件")
        add("gap", item["positions"], True)
    if refined and len(f["greedy"]["positions"]) < len(best(True)["positions"]):
        add("anomaly-guided", f["greedy"]["positions"], False)
    same("重建与相互转用结果", comp["shared"], state())
    replay_limit = f["stats"]["limit"]
    skipped, spent = [], 0
    for pinned, label, end, e, lower in [
            (True, "crossing", source["revisit"], c, lc),
            (False, "anomaly", len(pages), f, lf)]:
        for method in ("blocks", "single"):
            if not replay_limit or len(best(pinned)["positions"]) == lower:
                break
            if method == "blocks" and end == e["stats"]["seedLength"]:
                continue
            name = label + "-" + method
            if refined and method == "single":
                # Independent summation over the mandatory trial lengths.
                required = sum(range(len(best(True)["positions"])-1, end))
                if required > replay_limit:
                    skipped.append(dict(source=name, minimum=required))
                    continue
            require(pending, "缺少额外删除结果")
            item = pending.pop()
            same("额外候选顺序", item["source"], name)
            pos = item["positions"]
            used = integer(item["references"], 0, replay_limit, "额外试删重放量")
            spent += used
            require(len(pos) == end or used >= len(pos), "额外试删重放量不足")
            if method == "single":
                require(used >= sum(range(len(pos), end)), "额外逐项试删重放量不足")
            if len(pos) == end and replay_limit >= end-1:
                # A block probe can cost less than end-1 and still leave
                # too little budget to try the next block.
                require(used >= (end-1 if method == "single" else free["bound"]),
                        "额外试删没有检查完整起点")
            add(name, pos, pinned)
    require(not pending, "有未说明的额外试验")
    if refined:
        same("跳过的逐项试验", comp["skipped"], skipped)
        same("联合删除前的区间", comp["preLocal"], state())
        before = best(True)["positions"]
        cap = 0 if len(before) == lc else min(replay_limit//8, 4*replay_limit-spent)
        local = comp["local"]
        same("联合删除预算", local["limit"], cap)
        refs = integer(local["references"], 0, cap, "联合删除前缀处理数")
        count = integer(local["improvements"], 0, len(before)-lc, "联合删除成功轮数")
        passes = integer(local["passes"], count, min(refs,2*count+2), "联合删除轮数")
        require(bool(passes) == bool(cap) == bool(refs), "联合删除轮数与预算不符")
        require(type(local["exhausted"]) is bool, "联合删除中断标记错误")
        require(type(local["cuts"]) is list and len(local["cuts"]) == count, "联合删除次数与记录不符")
        if count:
            after = comp["bestFixed"]["positions"]
            same("联合删除最终原位", after, replay_cuts(pages,a,b,before,source,local["cuts"],refs))
            require(passes >= count + sum(len(cut) == 2 for cut in local["cuts"]),
                    "联合删除轮数不足")
            add("local", after, True)
        remaining = len(best(True)["positions"]) - lc
        if local["exhausted"]:
            require(remaining and refs == cap, "联合删除中断与计费不符")
        elif cap and remaining:
            require(passes >= count+min(2,remaining), "联合删除结束过早")
    final = state()
    same("比较区间", comp["final"], final)
    same("自由证据与来源", comp["bestFree"], best(False))
    same("固定证据与来源", comp["bestFixed"], best(True))

    notes = ["第一份单目标报告"] + free_notes + ["第二份单目标报告"] + fixed_notes
    if gap:
        notes.append(f"独立统计装入间隔得到下界 {gap['lower']} 项，依赖 docs/gap.md 的证明。")
    uf, uc = final["free"]["upper"], final["fixed"]["upper"]
    notes.append(f"比较候选重放和来源一致。自由 {uf} 项，固定 {uc} 项。")
    shortest = known_free == uf and known_fixed == uc
    if shortest:
        notes.append(f"两种最短长度均已核实，保留原反超恰好多 {uc-uf} 项。")
    else:
        uf = min(uf, upper_free, upper_fixed)
        uc = min(uc, upper_fixed)
        if known_free == uf and known_fixed == uc:
            how = "穷举" if len(pages) <= EXHAUSTIVE_LIMIT else "独立核验"
            notes.append(f"{how}可知应多留 {uc-uf} 项。报告中至少一份证据还可缩短。")
        else:
            low, high = max(0, known_fixed-uf), uc-known_free
            notes.append(f"独立核验支持多留 [{low}, {high}] 项，未确认两份解都最短。")
    return notes, shortest


def verify(report, original=None):
    """A comparison passes --require-shortest only if BOTH optima are verified."""
    if report["schema"] in ("cachescope/compare/1", "cachescope/compare/2"):
        return verify_comparison(report, original)
    notes, bound, _ = verify_single(report, original)
    return notes, bound is not None and len(report["evidence"]["positions"]) == bound


def main():
    parser = argparse.ArgumentParser(description="独立核验 CacheScope JSON，可从标准输入读取。")
    parser.add_argument("report", help="报告路径或 -")
    parser.add_argument("--input", type=Path, help="同时比对一份原始页号文本")
    parser.add_argument("--require-shortest", action="store_true", help="没有独立确认最短证据也返回非零")
    # Redirected output on Windows uses the ANSI code page. An unprintable
    # note raises a ValueError, which must not count as a failed check.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = parser.parse_args()
    try:
        content = sys.stdin.read() if args.report == "-" else Path(args.report).read_text(encoding="utf-8")
        original = read_input(args.input) if args.input else None
        data = json.loads(content, object_pairs_hook=object_fields, parse_constant=invalid_number)
        notes, optimal = verify(data, original)
        print("已比对原文件。" if args.input else "仅核对 JSON 内嵌记录，未提供原文件。")
        print(*notes, sep="\n")
        if args.require_shortest and not optimal:
            print("未能独立确认所有目标都给出了最短证据。", file=sys.stderr)
            return 2
        return 0
    except (KeyError, TypeError, ValueError, OSError, RecursionError) as error:
        print("核验失败。", error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
