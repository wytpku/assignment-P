import { frame } from './replay.mjs';
import { crossingOf, sameCrossing } from './crossing.mjs';
import { positiveRuns } from './history.mjs';
import { MAX_CAPACITY } from './input.mjs';

export function signed(x) {
  return x > 0 ? '+' + x : String(x);
}

export function runSummary(log) {
  if (!log.firstCross || log.firstCross === log.trace.ids.length) return null;
  const { starts, ends, sustained } = positiveRuns(log);
  if (sustained === starts[0]) return `第 ${sustained} 步起累计差一直为正。`;
  const final = sustained ? `第 ${sustained} 步起一直为正。` : '结束时没有保持正差。';
  return `累计差为正共 ${starts.length} 段。第 ${starts[0]} 步首次反超，第 ${ends[0]+1} 步追平。${final}`;
}

// A queue with a frame for every distinct page has cold misses only, so an
// anomaly a->b needs b < unique. Finding none up to K settles the question
// only if K >= unique-1. Otherwise say which capacities are still open.
export function unscanned({ pairs, maximum, original }) {
  const unique = original.trace.labels.length;
  if (pairs.length || maximum >= unique - 1) return '';
  const next = maximum < MAX_CAPACITY ? `可调大扫描上限，最多 ${MAX_CAPACITY}。` : '已到本工具的扫描上限。';
  return `记录有 ${unique} 种页，大于 ${maximum} 框的容量尚未检查，${next}`;
}

function describeSide(side) {
  const action = side.hit ? '中' : side.evicted === null ? '缺' : '缺−' + side.evicted;
  return `${action} [${side.queue.join(' ')}] (${side.faults})`;
}

export function* formatSteps(log) {
  yield '步\t原位\t页\t小队列（旧→新）\t大队列（旧→新）\tΔ';
  for (let i = 1; i <= log.trace.ids.length; ++i) {
    const { original, page, small, large, delta } = frame(log, i);
    yield [i, original, page, describeSide(small), describeSide(large), signed(delta)].join('\t');
  }
}

export function certainty(evidence) {
  if (evidence.target) {
    if (evidence.status === 'bound') return '保留原反超时已证最短，也达到无约束下界';
    if (evidence.status === 'exact') return '已证保留原反超条件下最短';
    if (evidence.status === 'single') return '再删任一项都无法保留原反超，未证条件下最短';
    return `已验证保留原反超，单删已检查 ${evidence.stats.checked}/${evidence.positions.length} 项`;
  }
  if (evidence.status === 'bound') return '已证全局最短，达到理论下界';
  if (evidence.status === 'exact') return '已证全局最短，已排除本输入中的所有更短解';
  if (evidence.status === 'single') return '已验证再删任一项都会失效，未证全局最短';
  return `仅验证有效，单删已检查 ${evidence.stats.checked}/${evidence.positions.length} 项`;
}

export function summary(result) {
  const { original, maximum, fifo, pairs, a, b, delta, evidence } = result;
  const pagesOf = (log) => Array.from(log.trace.ids, (id) => original.trace.labels[id]);
  return {
    schema: 'cachescope/1',
    goal: result.goal,
    pages: pagesOf(original),
    length: original.trace.ids.length,
    unique: original.trace.labels.length,
    maximum, fifo, lru: result.lru.misses, pairs, a, b, delta,
    bound: result.bound, explanation: result.explanation,
    firstSplit: original.firstSplit,
    firstGain: original.firstGain,
    firstCross: original.firstCross,
    evidence: evidence ? {
      status: evidence.status,
      event: evidence.event,
      floor: evidence.floor,
      stats: evidence.stats,
      search: evidence.search,
      greedy: {
        status: evidence.greedy.status,
        positions: Array.from(evidence.greedy.positions, (i) => i + 1),
      },
      positions: Array.from(evidence.positions, (i) => i + 1),
      pages: pagesOf(evidence.log),
      firstSplit: evidence.log.firstSplit,
      firstGain: evidence.log.firstGain,
      firstCross: evidence.log.firstCross,
      small: evidence.log.small.loads.length,
      large: evidence.log.large.loads.length,
      delta: evidence.delta,
      lru: evidence.lru.misses,
      explanation: evidence.explanation,
    } : null,
  };
}

function preview(values) {
  if (values.length <= 48) return values.join(' ');
  return values.slice(0, 24).join(' ') + ' … ' + values.slice(-12).join(' ') +
    `（共 ${values.length} 项，--json 可看完整记录）`;
}

export function* formatResult(result, steps = false) {
  const data = summary(result);
  const { length, unique, maximum, fifo, pairs, a, b, delta, firstSplit, firstGain, firstCross } = data;
  yield `原记录 ${length} 次访问，${unique} 个不同页。冷启动，全相联，等长页。`;
  yield `FIFO 缺页（容量 1…${maximum}） ${fifo.join(' ')}`;
  yield `LRU  缺页（同一容量范围） ${data.lru.join(' ')}`;
  const matches = pairs.map((p) => `${p.a}→${p.b}(+${p.delta})`);
  yield matches.length ? '扩容异常 ' + matches.join('、') : '扫描范围内无总缺页数上升的容量对。' + unscanned(result);
  yield `选定 ${a}→${b} 框，缺页 ${fifo[a - 1]}→${fifo[b - 1]}，Δ（大容量缺页 − 小容量缺页）= ${signed(delta)}。`;
  if (firstSplit) yield `首次命中结果不同在第 ${firstSplit} 步。`;
  if (firstGain) yield `首次仅大容量缺页在第 ${firstGain} 步。`;
  if (firstCross) {
    yield runSummary(result.original) ?? `第 ${firstCross} 步累计差首次为正。`;
    if (delta <= 0) yield '选定容量对没有总量异常。';
  }
  const { gains, losses, crossing } = result.explanation;
  yield `仅大容量缺页 ${gains} 次，仅小容量缺页 ${losses} 次。`;
  if (crossing) {
    yield `页 ${crossing.page} 在第 ${crossing.eviction} 步离开大队列，第 ${crossing.revisit} 步仍在小队列。`;
  }
  if (result.bound === null) yield '所选容量在此模型中不可能出现扩容异常。';
  else yield `该容量对在任意冷启动记录中至少需要 ${result.bound} 次访问才可能出现异常。`;
  if (data.evidence) {
    const { pages, positions, small, large, stats, search, floor, event } = data.evidence;
    const source = crossingOf(result.original, result.explanation);
    if (result.goal === 'crossing') {
      yield `固定首次反超。页 ${source.page} 的小侧装入、大侧装入、大侧逐出和重访原位为 ${source.smallLoad}、${source.largeLoad}、${source.eviction}、${source.revisit}。`;
      if (search.eventLower > result.bound) {
        yield `两侧装入步不同，保留该事件至少需要 ${search.eventLower} 项（见 docs/loads.md）。`;
      }
    } else if (!sameCrossing(event, source)) {
      yield `证据的首次反超事件已改变（页 ${event.page}，原第 ${event.revisit} 项）。用 --keep-crossing 可固定原事件。`;
    }
    if (search.overlap !== null) {
      yield `至少需要 ${b-a+1} 个配对页。其区间最多重合 ${search.overlap} 项，当前目标至少需要 ${search.lower} 项（见 docs/interval.md）。`;
    }
    yield `证据 ${length}→${pages.length} 项，重新冷启动缺页 ${small}→${large}。${certainty(result.evidence)}。`;
    yield `原下标（从 1 起） ${preview(positions)}`;
    yield `页号 ${preview(pages)}`;
    yield `贪心保留 ${search.upper} 项，删减试验 ${stats.trials} 次，重放 ${stats.references}/${stats.limit} 项。`;
    const route = search.anchors
      ? `从 ${search.anchors} 次重访尝试重建（${search.anchorOps} 次操作），` : '';
    const direct = search.direct ? `原位回溯 ${search.direct} 次，` : '';
    yield `搜索${route}${direct}尝试 ${search.plans} 个抽象动作序列，合计 ${search.states + search.bindings}/${search.limit} 次操作。`;
    if (search.stop === 'budget' || search.stop === 'depth') {
      const cause = search.stop === 'budget' ? '操作预算' : '深度上限';
      yield `搜索达到${cause}。当前目标下的最短长度仍在 [${floor}, ${pages.length}] 内。`;
    }
  }
  if (steps) {
    yield '原记录逐步回放（中为命中，缺−x 为缺页且淘汰 x，括号内为累计缺页）';
    yield* formatSteps(result.original);
    if (result.evidence && data.evidence.pages.length !== length) {
      yield '删减后从空队列重放（原位只表示出处）';
      yield* formatSteps(result.evidence.log);
    }
  }
}
