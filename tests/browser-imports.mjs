// Switching from a curated demonstration to an unrelated visitor's file.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

export async function checkImports({page, example, compare, done, input, shot, exported}) {
  const el = id => page.locator('#'+id);
  const val = id => el(id).inputValue();
  const pick = async name => {
    await el('pick').setInputFiles(input(name));
    await done();
  };
  const visibleError = async () => {
    await el('error').waitFor({state:'visible'});
    assert.ok(await el('export').isDisabled());
    return el('error').innerText();
  };

  await example('budget');
  await pick('classic');
  assert.equal(await val('mode'),'auto');
  await exported('classic','--max','32');
  await example('joint');
  await el('trace').fill(readFileSync(input('restore'),'utf8'));
  await el('trace').press('Control+Enter');
  await done();
  assert.equal(await val('search'),'250000');
  await exported('restore','--max','32');

  // Row-order transpose lives only on disk. No matrix annotations may
  // leak over from the tiled transpose demonstration.
  await example('transpose');
  await pick('row');
  assert.equal(await el('input-name').innerText(),'row.txt');
  assert.equal(await el('operation').textContent(),'');
  const row = await exported('row','--max','32');
  assert.deepEqual([row.a,row.b,row.delta],[30,31,12]);
  await compare();
  const pair = await exported('row','--max','32','--compare');
  const { free, fixed, extra } = pair.comparison.final;
  assert.deepEqual([free.upper,fixed.upper,...extra],[66,74,8,8]);
  await shot('imported');

  await el('maximum').fill('8');
  await pick('matrix');
  await exported('matrix','--max','8');
  assert.match(await el('takeaway').innerText(),/123 种页，大于 8 框的容量尚未检查/);
  await el('mode').selectOption('pair');
  await el('small').fill('2');
  await el('large').fill('5');
  await el('options').click();
  await el('search').fill('0');
  await el('limit').fill('21');
  await el('options').click();
  await pick('classic');
  await exported('classic','--pair','2','5','--search','0','--limit','21');
  await el('maximum').fill('');
  await el('pick').setInputFiles(input('row'));
  assert.match(await visibleError(),/扫描上限/);

  await example('classic');
  await el('options').click();
  await el('search').fill('-1');
  await el('options').click();
  await el('run').click();
  assert.match(await visibleError(),/搜索预算/);
  assert.equal(await el('options').getAttribute('aria-expanded'),'true');
  assert.equal(await page.evaluate(()=>document.activeElement.id),'search');
  await el('defaults').click();
  await el('options').click();
  const before = await val('trace');
  await el('pick').setInputFiles({name:'crlf.txt',mimeType:'text/plain',
    buffer:Buffer.from('0'+'\r\n'.repeat(1_000_000))});
  assert.match(await visibleError(),/2000000.*保留原内容/);
  assert.equal(await val('trace'),before);

  // Hold one read open, edit the input, then finish it. The newly typed
  // value must win even if the previous file was perfectly valid.
  await page.evaluate(() => {
    const real = File.prototype.arrayBuffer;
    File.prototype.arrayBuffer = function() {
      File.prototype.arrayBuffer = real;
      return new Promise(resolve => {
        window.finishFileRead = () => resolve(new TextEncoder().encode('5 5 5').buffer);
      });
    };
  });
  await el('pick').setInputFiles(input('restore'));
  await page.waitForFunction(() => Boolean(window.finishFileRead));
  await el('trace').fill('0，1，01');
  await page.evaluate(() => { window.finishFileRead(); delete window.finishFileRead; });
  await el('run').click();
  await done();
  assert.equal(await val('trace'),'0，1，01');
  assert.match(await el('meta').innerText(),/3 次访问 · 2 种页/);
  console.log('PASS file and paste defaults, row trace, explicit settings, UTF-8 length and delayed file reads');
}
