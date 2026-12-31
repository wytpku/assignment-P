import { inspectSelection } from '../src/analyze.mjs';
import { signed, unscanned } from '../src/format.mjs';
import { crossingOf, sameCrossing } from '../src/crossing.mjs';
import { $, put, show, node, button, number, kind } from './helpers.mjs';

export function makeViews(r) {
  const raw = { id: 'raw', title: '原始记录', log: r.original, explanation: r.explanation, lru: r.lru };
  const e = r.evidence;
  if (!e) return { raw };
  const final = { id: 'final', title: e.target ? '原事件证据' : '保留证据', ...e };
  if (e.positions.length === r.original.trace.ids.length) return { raw };
  if (e.greedy.positions.length === e.positions.length) return { raw, final };
  const greedy = { id: 'greedy', title: '贪心删减', ...e.greedy,
    ...inspectSelection(r, e.greedy.positions) };
  return { raw, greedy, final };
}

export function recoveredPositions(e) {
  const initial = new Set(e.greedy.positions);
  return e.positions.filter((i) => !initial.has(i));
}

function takeaway(r) {
  const e = r.evidence;
  if (!e) {
    const open = unscanned(r);
    if (r.original.firstCross) return `第 ${r.original.firstCross} 步曾经反超，结束时已恢复。当前容量对不提取证据。${open}`;
    if (r.bound === null) return `这对容量在当前模型下不会出现扩容异常。${open || '可改用 3 框与 4 框。'}`;
    if (r.pairs.length) return '当前容量对没有总量异常。可在缺页曲线下切换到检出的容量对。';
    return `扫描范围内没有扩容异常。${open || '改换记录，或手动指定两个容量逐步比较。'}`;
  }
  if (e.status === 'partial' || e.status === 'single') {
    const reason = !e.search.limit ? '已关闭精确搜索' :
      e.search.stop === 'depth' ? '达到深度上限' : '搜索预算用尽';
    return `${reason}，${e.target ? '此条件下的' : ''}最短长度仍在 ${e.floor}～${e.positions.length} 项之间。${e.status === 'partial' ? '单删未查完。' : '单删已查完。'}`;
  }
  if (e.target) return `保留原反超时，${e.positions.length} 项已证最短。` +
    (e.status === 'bound' ? '该长度也达到无约束下界。' : '所有更短的子集都无法保持这次反超。');
  if (e.positions.length === r.original.trace.ids.length) {
    return e.status === 'bound'
      ? `已证最短。原记录恰有 ${e.floor} 项，已达到这对容量的理论下界。`
      : `已证最短。理论下界是 ${r.bound} 项，已在本输入中排除所有短于 ${e.floor} 项的解。`;
  }
  const back = recoveredPositions(e);
  const start = e.greedy.status === 'single' ? `贪心保留的 ${e.search.upper} 项，再删任一项都失败。` : '';
  if (back.length === 1) return `${start}最短证据重新选回了`;
  if (back.length > 1) return `${start}最短证据重新用上了被删去的 ${back.length} 项。`;
  const saved = e.search.upper - e.positions.length;
  if (saved) return `${start}从原记录重新选取，可比贪心再少 ${saved} 项。`;
  return e.status === 'bound' ? `贪心已达到理论下界 ${e.floor} 项，无需继续搜索。`
    : `已排除本记录中的所有更短解。通用下界为 ${r.bound} 项。`;
}

function explainGoal(r, previous) {
  const e = r.evidence;
  const original = crossingOf(r.original,r.explanation);
  const showChoice = e && (e.target || !sameCrossing(e.event, original));
  show('event-goal', showChoice);
  if (!showChoice) return;
  const { page, smallLoad, largeLoad, eviction, revisit } = original;
  if (e.target) {
    const earlier = previous ? `自由复现为 ${previous} 项。` : '';
    const when = smallLoad === largeLoad ? `原第 ${smallLoad} 项同时装入两侧`
      : `原第 ${smallLoad} 项装入小侧，第 ${largeLoad} 项装入大侧`;
    put('event-text', `${earlier}固定页 ${page}，${when}，第 ${eviction} 项被大侧淘汰，第 ${revisit} 项重访。`);
    put('switch-goal', '恢复自由复现');
  } else {
    const e2 = e.event;
    const change = e2.revisit === revisit
      ? `页 ${page} 的装入或淘汰位置改变了。`
      : `原记录首次反超在第 ${revisit} 项（页 ${page}），证据改在原第 ${e2.revisit} 项（页 ${e2.page}）。`;
    put('event-text',change);
    put('switch-goal', '保留原反超');
  }
}

export function diagnosis(r, views, select, previous) {
  const { a, b, delta, original, evidence, fifo } = r;
  put('meta', `原记录 · ${number(original.trace.ids.length)} 次访问 · ${number(original.trace.labels.length)} 种页`);
  put('outcome', delta > 0 ? 'FIFO 扩容异常' : '当前容量对无异常');
  $('outcome').className = delta > 0 ? 'alert-tag' : 'quiet-tag';
  const phrase = delta > 0 ? '增至' : '降至';
  const heading = $('verdict');
  heading.replaceChildren(
    node('b', '', `${a} → ${b} 框`),
    node('span', '', delta === 0 ? '，原记录两边缺页均为 ' : `，原记录缺页从 ${number(fifo[a-1])} 次${phrase} `),
    node('b', delta > 0 ? 'positive' : '', number(fifo[b-1]) + ' 次'),
    node('span', 'delta-pill' + (delta > 0 ? ' up' : ''), 'Δ ' + signed(delta))
  );
  renderStages(views, select);
  show('compare-goals', Boolean(evidence));
  put('takeaway', takeaway(r));
  const back = evidence && recoveredPositions(evidence);
  if (!evidence?.target && back?.length === 1) {
    const at = back[0] + 1;
    $('takeaway').append(' ', button('原第 ' + at + ' 项', 'inline-step', () => select('raw',at)), '。');
  }
  put('inspect-label', evidence && views.final ? '对照删法' : '核验结果');
  explainGoal(r,previous);
}

export function renderStages(views, select) {
  const stages = $('stages');
  const all = Object.values(views);
  show('stages', all.length > 1);
  stages.classList.toggle('paired',Boolean(views.fixed));
  stages.classList.toggle('large-counts',views.raw.log.trace.ids.length >= 10000);
  stages.replaceChildren();
  for (const view of all) {
    if (!views.fixed && view.id !== 'raw') stages.append(node('span', 'stage-arrow', '→'));
    const stage = button('', 'stage', () => select(view.id));
    stage.id = 'stage-' + view.id;
    const left = node('span', 'stage-data');
    left.append(node('span', 'stage-name', view.title), node('strong', '', number(view.log.trace.ids.length)), ' 项');
    const right = node('span', 'stage-description');
    if (view.range) {
      const { floor, upper } = view.range;
      right.textContent = floor === upper ? '已证最短' : `最短 ${number(floor)}～${number(upper)} 项`;
    } else if (view.id === 'final') right.textContent = view.status === 'exact' && view.target
      ? '条件下最短' : kind(view.status);
    else if (view.id === 'greedy') right.textContent = view.status === 'single' ? '单删不可约' : '仅验有效';
    else right.textContent = '全部访问';
    stage.append(left, right);
    stages.append(stage);
  }
}
