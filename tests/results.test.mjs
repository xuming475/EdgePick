// Node 22.7+ 可选，无 npm 依赖，不操作系统剪贴板。
import test from 'node:test';
import assert from 'node:assert/strict';
import { ranked, ordered, selection, serialize, status } from '../static/data.js';

const rows = ranked([
  { ip: '104.16.0.10', available: true, avg_ms: 13, min_ms: 12, max_ms: 14, loss_pct: 0 },
  { ip: '104.16.0.2', available: true, avg_ms: 35.1, min_ms: 35, max_ms: 35.2, loss_pct: 33.3, error: '超时 ×1' },
  { ip: '2606:4700::10', available: false, avg_ms: null, min_ms: null, max_ms: null, loss_pct: 100, error: '超时 ×3' },
  { ip: '2606:4700::f', available: false, avg_ms: null, min_ms: null, max_ms: null, loss_pct: 100, error: 'HTTP 503 ×3' },
]);

test('延迟双向排序：超时始终最后，状态准确', () => {
  assert.deepEqual(ordered(rows, 'avg_ms', -1).map(r => r.rank), [2, 1, 3, 4]);
  assert.deepEqual(ordered(rows, 'avg_ms', 1).map(r => r.rank), [1, 2, 3, 4]);
  assert.deepEqual(rows.map(status), ['可用', '不稳定', '超时', '不可用']);
});

test('地址按数值排序，不改变原始排名', () => {
  assert.deepEqual(ordered(rows, 'ip', 1).map(r => r.rank), [2, 1, 4, 3]);
  assert.deepEqual(rows.map(r => r.rank), [1, 2, 3, 4]);
});

test('复制数量、两种格式和失败剔除', () => {
  assert.deepEqual(selection(rows, 1, false), { text: '104.16.0.10', count: 1 });
  assert.deepEqual(selection(rows, 0, true), { text: '104.16.0.10\t13.00 ms\n104.16.0.2\t35.10 ms', count: 2 });
  assert.equal(selection(rows.slice(2), 10, false).count, 0);
});

test('TXT 和带 BOM 的 CSV 保留列顺序、失败原因与空值', () => {
  const csv = serialize(rows, true);
  assert.equal(csv.charCodeAt(0), 0xfeff);
  assert.equal(csv.split('\r\n').length, 5);
  assert.equal(csv.split('\r\n')[3], '"3","2606:4700::10","","","","100","超时","超时 ×3"');
  assert.equal(serialize(rows, false).split('\r\n')[1], '1\t104.16.0.10\t13\t12\t14\t0\t可用\t');
});
