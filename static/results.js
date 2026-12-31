// 表格视图可以任意排序；复制优选始终使用后端的原始延迟排名。
import { ordered, ranked, selection, serialize, status } from './data.js';

const $ = id => document.getElementById(id);
const PAGE_SIZE = 20;
const columns = [
  ['rank', '排名'], ['ip', 'IP 地址'], ['avg_ms', '平均延迟'], ['min_ms', '最小延迟'],
  ['max_ms', '最大延迟'], ['loss_pct', '丢包率'], ['available', '可用状态'],
];
let rows = [], visible = [], page = 1, running = false;
let sortKey = 'avg_ms', direction = 1, toastTimer;

export function notify(message) {
  clearTimeout(toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3000);
}

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  use.setAttribute('href', `#i-${name}`);
  svg.setAttribute('aria-hidden', 'true');
  svg.append(use);
  return svg;
}

for (const [key, title] of columns) {
  const th = document.createElement('th');
  const button = document.createElement('button');
  th.scope = 'col';
  button.type = 'button';
  button.append(title, icon('sort'));
  button.addEventListener('click', () => {
    direction = sortKey === key ? -direction : (key === 'available' ? -1 : 1);
    sortKey = key;
    page = 1;
    render();
  });
  th.append(button);
  $('columns').append(th);
}

function addRow(row) {
  const tr = $('rows').insertRow();
  tr.insertCell().textContent = row.rank;
  const copy = document.createElement('button');
  copy.type = 'button';
  copy.title = '复制此 IP';
  copy.append(row.ip, icon('copy'));
  copy.addEventListener('click', () => copyText(row.ip, `已复制 ${row.ip}`));
  tr.insertCell().append(copy);
  for (const value of [row.avg_ms, row.min_ms, row.max_ms]) {
    const cell = tr.insertCell();
    cell.textContent = value == null ? '—' : `${value.toFixed(2)} ms`;
    cell.className = value == null ? 'bad' : (value < 80 ? 'good' : '');
  }
  const loss = tr.insertCell();
  loss.textContent = `${row.loss_pct}%`;
  if (row.loss_pct >= 30) loss.className = 'bad';
  const badge = document.createElement('span');
  badge.className = 'state ' + (!row.available ? 'failed' : row.loss_pct ? 'partial' : '');
  badge.textContent = status(row);
  if (row.error) {
    badge.title = row.error;
    badge.setAttribute('aria-label', `${status(row)}：${row.error}`);
  }
  tr.insertCell().append(badge);
}

function render() {
  const available = rows.filter(r => r.available);
  visible = ordered($('onlyAvailable').checked ? available : rows, sortKey, direction);
  $('summary').textContent = rows.length ? `${available.length} / ${rows.length} 可用` : '';
  $('copy').disabled = $('copyOptions').disabled = !available.length;
  $('export').disabled = !visible.length;
  columns.forEach(([key], index) => {
    const th = $('columns').children[index];
    const active = key === sortKey;
    th.setAttribute('aria-sort', active ? (direction > 0 ? 'ascending' : 'descending') : 'none');
    th.querySelector('use').setAttribute('href', active ? '#i-up' : '#i-sort');
  });

  const pages = Math.max(1, Math.ceil(visible.length / PAGE_SIZE));
  page = Math.min(page, pages);
  const start = (page - 1) * PAGE_SIZE;
  $('rows').replaceChildren();
  visible.slice(start, start + PAGE_SIZE).forEach(addRow);
  $('pagination').hidden = pages === 1;
  $('prev').disabled = page === 1;
  $('next').disabled = page === pages;
  $('page').textContent = `${page} / ${pages}`;
  $('range').textContent = `共 ${visible.length} 条`;
  $('empty').hidden = visible.length > 0;
  $('empty').classList.toggle('busy', running);
  const [title, hint] = rows.length ? ['暂无可用地址', '关闭「仅看可用」可查看失败详情'] :
    running ? ['正在探测节点', '每个 IP 完成全部探测后，结果会自动出现在这里'] :
    ['暂无扫描结果', '点击「开始扫描」，结果将按平均延迟从低到高排列'];
  $('empty').querySelector('strong').textContent = title;
  $('empty').querySelector('p').textContent = hint;
}

export function showResults(results, isRunning, reset = false) {
  if (reset) {
    sortKey = 'avg_ms'; direction = 1; page = 1;
    $('onlyAvailable').checked = false;
    closeMenus();
  }
  rows = ranked(results);
  running = isRunning;
  render();
}

const panels = [$('copyOptions'), $('export')];
function closeMenus(except = null) {
  for (const button of panels) {
    if (button === except) continue;
    $(button.getAttribute('aria-controls')).hidden = true;
    button.setAttribute('aria-expanded', 'false');
  }
}
for (const button of panels) {
  button.addEventListener('click', () => {
    closeMenus(button);
    const panel = $(button.getAttribute('aria-controls'));
    panel.hidden = !panel.hidden;
    button.setAttribute('aria-expanded', String(!panel.hidden));
  });
}
document.addEventListener('click', event => { if (!event.target.closest('.tool')) closeMenus(); });
document.addEventListener('keydown', event => { if (event.key === 'Escape') closeMenus(); });
$('prev').onclick = () => { page--; render(); };
$('next').onclick = () => { page++; render(); };
$('onlyAvailable').onchange = () => { page = 1; render(); };

async function copyText(text, message) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // 某些浏览器禁用异步剪贴板，退回到当前页面的临时选区。
    const el = document.createElement('textarea');
    el.value = text;
    document.body.append(el);
    try {
      el.focus({ preventScroll: true });
      el.select();
      if (!document.execCommand('copy')) throw new Error();
    } catch {
      notify('无法复制，请允许剪贴板访问或导出 TXT');
      return;
    } finally {
      el.remove();
    }
  }
  notify(message);
}

function copyBest(withLatency) {
  closeMenus();
  const { text, count } = selection(rows, Number($('copyLimit').value), withLatency);
  if (count) copyText(text, `已复制 ${count} 个优选 IP${withLatency ? '及平均延迟' : ''}`);
}
$('copyLimit').onchange = () => {
  const amount = Number($('copyLimit').value);
  $('copy').title = amount ? `复制平均延迟最低的前 ${amount} 个可用 IP` : '复制全部可用 IP';
};
$('copy').onclick = $('copyPure').onclick = () => copyBest(false);
$('copyStats').onclick = () => copyBest(true);

function download(ext) {
  closeMenus();
  const csv = ext === 'csv';
  const blob = new Blob([serialize(visible, csv)], { type: `text/${csv ? 'csv' : 'plain'};charset=utf-8` });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `EdgePick-${new Date().toISOString().slice(0, 19).replaceAll(':', '-')}.${ext}`;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
$('txt').onclick = () => download('txt');
$('csv').onclick = () => download('csv');
render();
