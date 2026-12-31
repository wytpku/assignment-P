import { summary, formatSteps, runSummary, signed, unscanned } from './format.mjs';
import { replay } from './replay.mjs';
import { subsequence } from './input.mjs';

export const methodNames = {
  anomaly: '自由目标原解', crossing: '固定目标原解', gap: '装入间隔重建',
  'anomaly-guided': '自由中间解', local: '联合删除',
  'anomaly-blocks': '自由分块', 'anomaly-single': '自由逐项',
  'crossing-blocks': '固定分块', 'crossing-single': '固定逐项',
};

export function comparisonSummary({ free, fixed, comparison }) {
  const external = item => ({ ...item, positions: Array.from(item.positions, p => p+1) });
  return {
    schema: 'cachescope/compare/2',
    free: summary(free),
    fixed: fixed && summary(fixed),
    comparison: comparison && {
      ...comparison,
      local: { ...comparison.local, cuts: comparison.local.cuts.map(row => row.map(i => i+1)) },
      attempts: comparison.attempts.map(external),
      bestFree: external(comparison.bestFree),
      bestFixed: external(comparison.bestFixed),
    },
  };
}

export function lengthLabel({ floor, upper }) {
  return floor === upper ? `已证最短 ${floor} 项` : `最短长度在 [${floor}, ${upper}] 项内`;
}

function extraLabel([low, high]) {
  if (low === high) return low === 0 ? '保留原反超无需多留访问。' :
    `保留原反超恰好多留 ${low} 项。`;
  return `保留原反超至少多留 ${low} 项，至多多留 ${high} 项。`;
}

function list(values) {
  return values.length <= 48 ? values.join(' ') :
    values.slice(0,24).join(' ') + ' … ' + values.slice(-12).join(' ') + '（--json 可看完整记录）';
}

export function* formatComparison({ free, fixed, comparison }, steps = false) {
  const { a, b, delta, fifo, original } = free;
  yield `原记录 ${original.trace.ids.length} 项，冷启动 FIFO ${a}→${b} 框，缺页 ${fifo[a-1]}→${fifo[b-1]}，Δ = ${signed(delta)}。`;
  const runs = runSummary(original);
  if (runs) yield runs;
  if (!comparison) {
    yield '所选容量对没有总量异常，无法比较两种目标。' + unscanned(free);
    if (steps) yield* formatSteps(original);
    return;
  }
  const { final, bestFree, bestFixed, attempts, gap, operations } = comparison;
  const event = fixed.evidence.target;
  yield `固定页 ${event.page} 的原位，小侧装入 ${event.smallLoad}，大侧装入 ${event.largeLoad}，逐出 ${event.eviction}，首次反超 ${event.revisit}。`;
  yield extraLabel(final.extra);
  if (gap && gap.lower > fixed.evidence.floor) {
    const why = gap.bridges === null ? '大侧装入无可配对的旧小侧装入' :
      `两次装入之间至多有 ${gap.width} 种可用页，另有 ${gap.bridges} 种页在间隔前后都出现`;
    yield `根据装入间隔，${why}，固定目标至少 ${gap.lower} 项（docs/gap.md）。`;
  }
  if (steps) {
    yield '原记录逐步回放（括号内为累计缺页）';
    yield* formatSteps(original);
  }
  for (const [goal, name, best, range] of [
    [free, '仅复现异常', bestFree, final.free],
    [fixed, '保留原反超', bestFixed, final.fixed],
  ]) {
    const { positions, small, large, event, source } = best;
    const e = goal.evidence;
    yield `${name} · ${lengthLabel(range)}。单独求解 [${e.floor}, ${e.positions.length}]，采用${methodNames[source]}。`;
    yield `证据 ${positions.length} 项，重新冷启动缺页 ${small}→${large}，页 ${event.page} 首次反超于原第 ${event.revisit} 项。`;
    yield '原下标（从 1 起） ' + list(Array.from(positions, p => p+1));
    yield '页号 ' + list(Array.from(positions, p => original.trace.labels[original.trace.ids[p]]));
    yield `单独求解试删重放 ${e.stats.references}/${e.stats.limit} 项，搜索 ${e.search.states+e.search.bindings}/${e.search.limit} 次。`;
    if (steps) yield* formatSteps(replay(subsequence(original.trace, positions), a, b));
  }
  yield `额外装入间隔重建 ${operations}/${fixed.evidence.search.limit} 次。`;
  for (const trial of attempts) {
    if (trial.references !== null) {
      yield `额外${methodNames[trial.source]}重放 ${trial.references}/${free.evidence.stats.limit} 项，得到 ${trial.positions.length} 项。`;
    }
  }
  for (const item of comparison.skipped) {
    yield `跳过${methodNames[item.source]}，要缩短至少需重放 ${item.minimum} 项，超过单份预算。`;
  }
  const local = comparison.local;
  if (local.limit) {
    yield `利用试删余额联合删除，检查 ${local.references}/${local.limit} 个前缀位置，成功 ${local.improvements} 轮。`;
  }
}
