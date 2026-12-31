// 输入由后端标准化，将 IPv6 的 :: 补全后再按数值顺序比较。
function addressKey(ip) {
  if (!ip.includes(':')) return '4' + ip.split('.').map(n => n.padStart(3, '0')).join('');
  const [left, right = ''] = ip.split('::');
  const a = left ? left.split(':') : [], b = right ? right.split(':') : [];
  return '6' + [...a, ...Array(8 - a.length - b.length).fill('0'), ...b].map(n => n.padStart(4, '0')).join('');
}

export function ranked(results) {
  return results.map((r, i) => ({ ...r, rank: i + 1, addressKey: addressKey(r.ip) }));
}

export function ordered(rows, sortKey, direction) {
  const key = sortKey === 'ip' ? 'addressKey' : sortKey;
  return rows.slice().sort((a, b) => {
    const x = a[key], y = b[key];
    // 超时没有延迟，不把它当作 0；升序和降序都排在有效值后面。
    if (x == null || y == null) return Number(x == null) - Number(y == null) || a.rank - b.rank;
    return direction * ((x > y) - (x < y)) || a.rank - b.rank;
  });
}

export function status(row) {
  if (!row.available) return row.error?.startsWith('超时') ? '超时' : '不可用';
  return row.loss_pct ? '不稳定' : '可用';
}

export function selection(rows, limit, withLatency) {
  const best = rows.filter(r => r.available).slice(0, limit || rows.length);
  const text = best.map(r => withLatency ? `${r.ip}\t${r.avg_ms.toFixed(2)} ms` : r.ip).join('\n');
  return { text, count: best.length };
}

export function serialize(rows, csv) {
  // 只输出规范化地址、数值、固定状态和错误分类，不拼接输入原文。
  const values = [['排名', 'IP 地址', '平均延迟(ms)', '最小延迟(ms)', '最大延迟(ms)', '丢包率(%)', '状态', '失败详情']];
  for (const r of rows) {
    values.push([r.rank, r.ip, r.avg_ms, r.min_ms, r.max_ms, r.loss_pct, status(r), r.error]);
  }
  const encode = v => csv ? `"${String(v ?? '').replaceAll('"', '""')}"` : (v ?? '');
  const text = values.map(fields => fields.map(encode).join(csv ? ',' : '\t')).join('\r\n');
  // CSV 添加 BOM，便于 Excel 自动识别中文 UTF-8 内容。
  return (csv ? '\uFEFF' : '') + text;
}
