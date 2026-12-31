import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';

function run(args, input = '') {
  return spawnSync(process.execPath, ['cli.mjs', ...args], {
    cwd: fileURLToPath(new URL('../', import.meta.url)), input, encoding: 'utf8',
  });
}

test('CLI reads files and standard input, JSON and text agree', () => {
  const example = run(['examples/classic.txt', '--steps']);
  assert.equal(example.status, 0);
  assert.match(example.stdout, /9→10/);
  assert.match(example.stdout, /12\t12\t5\t中 \[5 3 4\]/);
  const answer = run(['-', '--json', '--pair', '1', '9'], '0 1 0');
  assert.equal(answer.status, 0);
  const json = JSON.parse(answer.stdout);
  assert.deepEqual([json.length, json.a, json.b, json.delta], [3,1,9,-1]);
});

test('CLI diagnoses invalid requests on stderr', () => {
  for (const args of [[], ['missing.txt'], ['-', '--wrong'], ['-', '--max', '1'],
    ['-', '--pair', '2'], ['-', '--json', '--steps'], ['-', '--pair', '2', '2']]) {
    const result = run(args, '0');
    assert.notEqual(result.status, 0);
    assert.equal(result.stdout, '');
    assert.match(result.stderr, /用法/);
  }
  assert.match(run(['examples']).stderr, /路径是目录/);
  assert.match(run(['-'], Buffer.from([0xe4,0xb8])).stderr, /UTF-8/);
});

test('closing a long step stream early is an ordinary consumer action', async () => {
  const child = spawn(process.execPath,
    ['cli.mjs', 'examples/matrix.txt','--max','24','--steps'],
    { cwd:fileURLToPath(new URL('../', import.meta.url)), stdio:['ignore','pipe','pipe'] });
  const closed = once(child,'close');
  let errors = '';
  child.stderr.on('data', data => { errors += data; });
  const [chunk] = await once(child.stdout, 'data');
  assert.match(chunk.toString(), /11988/);
  child.stdout.destroy();
  const [status] = await closed;
  assert.equal(errors,'');
  assert.equal(status,0);
});

test('unbundled row trace demonstrates the two distinct page sets in the gap bound', () => {
  const result = run(['examples/row.txt','--max','32','--compare']);
  assert.equal(result.status,0);
  assert.match(result.stdout,/30→31 框，缺页 382→394/);
  assert.match(result.stdout,/恰好多留 8 项/);
  assert.match(result.stdout,/两次装入之间至多有 24 种可用页，另有 1 种页在间隔前后都出现/);
  // The default scan stops at 8 frames and must not read as "no anomaly".
  for (const args of [[],['--compare']]) {
    assert.match(run(['examples/row.txt',...args]).stdout,/176 种页，大于 8 框的容量尚未检查/);
    assert.doesNotMatch(run(['examples/tie.txt',...args]).stdout,/尚未检查/);
  }
  // With u pages, scanning to u-1 frames is already complete.
  const cycle = Array.from({length:30},(_,i) => i%10).join(' ');
  assert.match(run(['-','--max','8'],cycle).stdout,/大于 8 框的容量尚未检查/);
  assert.doesNotMatch(run(['-','--max','9'],cycle).stdout,/尚未检查/);
});

test('CLI distinguishes a new crossing from the constrained optimum', () => {
  const normal = run(['examples/crossing.txt']);
  assert.equal(normal.status,0);
  assert.match(normal.stdout,/事件已改变/);
  const fixed = run(['examples/crossing.txt','--keep-crossing']);
  assert.equal(fixed.status,0);
  assert.match(fixed.stdout,/18→15 项/);
  assert.match(fixed.stdout,/保留原反超条件下最短/);
  assert.doesNotMatch(fixed.stdout,/全局最短/);
});

test('comparison shows a verified cost or an interval and exports both original reports', () => {
  const file = 'examples/crossing.txt';
  const steps = run([file,'--compare','--steps']);
  assert.equal(steps.status,0);
  assert.match(steps.stdout,/恰好多留 3 项/);
  assert.equal(steps.stdout.match(/步\t原位/g)?.length,3);
  const open = run([file,'--compare','--search','0','--json']);
  assert.equal(open.status,0);
  const data = JSON.parse(open.stdout);
  assert.equal(data.schema,'cachescope/compare/2');
  assert.deepEqual(data.comparison.final.extra,[0,3]);
  assert.equal(data.comparison.bestFixed.positions.at(-1),18);
  assert.deepEqual(data.free,JSON.parse(run([file,'--search','0','--json']).stdout));
  assert.notEqual(run([file,'--compare','--keep-crossing']).status,0);
  const none = run(['examples/tie.txt','--compare']);
  assert.match(none.stdout,/无法比较/);
});
