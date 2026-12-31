import { notify, showResults } from './results.js';

const $ = id => document.getElementById(id);
const inputHint = $('inputHint').textContent;
let config, current, previewTimer, pollTimer;
let candidateCount = 0, previewVersion = 0, pending = true, lastCount = 0;

function theme(mode) {
  document.documentElement.dataset.theme = mode;
  const dark = mode === 'dark';
  $('theme').querySelector('use').setAttribute('href', dark ? '#i-sun' : '#i-moon');
  $('theme').setAttribute('aria-label', dark ? '切换浅色模式' : '切换深色模式');
  try { localStorage.setItem('theme', mode); } catch { /* 禁用存储时仍可切换 */ }
}
let initialTheme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
try { initialTheme = localStorage.getItem('theme') || initialTheme; } catch { /* 使用系统主题 */ }
theme(initialTheme);
$('theme').onclick = () => theme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
$('help').onclick = () => $('guide').showModal();
$('reconnect').onclick = () => location.reload();

function connection(online) {
  $('connection').className = `connection ${online ? 'online' : 'offline'}`;
  $('connection').querySelector('span').textContent = online ? '本地服务在线' : '连接中断';
  $('notice').hidden = online;
  $('notice').querySelector('span').textContent = '无法连接本地服务，请确认终端中的程序仍在运行。';
}

async function api(path, body) {
  const abort = new AbortController();
  const timeout = setTimeout(() => abort.abort(), 6000);
  try {
    const response = await fetch(`/api/${path}`, {
      signal: abort.signal,
      ...(body === undefined ? {} : {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      }),
    });
    const data = await response.json();
    connection(true);
    if (!response.ok) throw Object.assign(new Error(data.detail || '请求失败'), { status: response.status });
    return data;
  } catch (error) {
    if (error.status) throw error;
    connection(false);
    throw new Error('本地服务没有响应');
  } finally {
    clearTimeout(timeout);
  }
}

const running = () => current?.status === 'running';
function updateControls() {
  const busy = running();
  $('settings').disabled = pending || busy || !config;
  $('action').disabled = pending || (!busy && !candidateCount);
  $('action').classList.toggle('stop', busy);
  $('action').querySelector('use').setAttribute('href', busy ? '#i-stop' : '#i-play');
  $('action').querySelector('span').textContent = pending ? '请稍候…' : (busy ? '停止扫描' : '开始扫描');
  $('domainBox').hidden = $('method').value !== 'https';
  for (const button of document.querySelectorAll('[data-step]')) {
    const input = button.parentElement.querySelector('input');
    button.disabled = input.value !== '' && (button.dataset.step === '1'
      ? input.valueAsNumber >= Number(input.max) : input.valueAsNumber <= Number(input.min));
  }
}

function drawProgress(job) {
  const active = job?.status === 'running';
  const seconds = ((job?.elapsed_ms || 0) / 1000).toFixed(1);
  const labels = { completed: '扫描完成', cancelled: '已停止', failed: '扫描异常' };
  let title = '等待扫描';
  if (active) title = `扫描中 · ${job.attempts_done} / ${job.attempts_total} 次探测`;
  else if (job?.scan_id) title = `${labels[job.status]} · 用时 ${seconds} 秒`;
  $('activity').textContent = title;
  $('activity').classList.toggle('running', active);
  $('completed').textContent = job?.completed || 0;
  $('total').textContent = job?.total ?? candidateCount;
  $('progress').max = job?.attempts_total || 1;
  $('progress').value = job?.attempts_done || 0;
}

function hint(error = '') {
  $('ips').setAttribute('aria-invalid', String(!!error));
  $('inputHint').classList.toggle('error', !!error);
  $('inputHint').textContent = error || inputHint;
  $('addressCount').textContent = `${candidateCount} 个 IP`;
}

// 使用后端的同一套地址规则。快速粘贴或连续修改时，旧预览无权覆盖新输入。
async function preview() {
  const version = ++previewVersion;
  const ips = $('ips').value;
  candidateCount = 0;
  try {
    const data = ips.trim() ? await api('preview', { ips }) : { total: 0 };
    if (version !== previewVersion) return;
    candidateCount = data.total;
    hint();
  } catch (error) {
    if (version === previewVersion) hint(error.message);
  } finally {
    if (version === previewVersion) {
      if (!running()) drawProgress(null);
      updateControls();
    }
  }
}

function changeTargets(delay = 240) {
  clearTimeout(previewTimer);
  previewVersion++;
  candidateCount = 0;
  hint();
  $('addressCount').textContent = '计算中…';
  updateControls();
  previewTimer = setTimeout(preview, delay);
}
$('ips').oninput = () => changeTargets();
$('reset').onclick = () => {
  $('ips').value = config.cidrs.join('\n');
  changeTargets(0);
};
$('method').onchange = updateControls;
for (const stepper of document.querySelectorAll('.stepper')) {
  const input = stepper.querySelector('input');
  input.oninput = updateControls;
  for (const button of stepper.querySelectorAll('button')) {
    button.onclick = () => { input.stepUp(Number(button.dataset.step)); updateControls(); };
  }
}

function setOptions(options) {
  for (const [id, value] of Object.entries(options)) $(id).value = value;
}

function applySnapshot(data, reset = false) {
  current = data;
  drawProgress(data);
  if (data.results) {
    lastCount = data.completed;
    showResults(data.results, running(), reset);
  }
  if (data.error) notify(data.error);
  updateControls();
}

function schedulePoll(delay = 400) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(poll, delay);
}

// 一次只发一轮请求；完成数量不变时无需重复下载整张结果表。
async function poll() {
  const id = current.scan_id;
  try {
    let data = await api(`progress?scan_id=${id}`);
    if (data.completed !== lastCount || data.status !== 'running') {
      data = await api(`result?scan_id=${id}`);
    }
    if (id !== current.scan_id) return;
    applySnapshot(data);
    if (running()) schedulePoll();
  } catch (error) {
    if (error.status === 409) {
      try { return await attach(); } catch { /* 下一次轮询重试 */ }
    }
    schedulePoll(1800);
  }
}

async function attach() {
  const data = await api('result?include_input=true');
  if (!data.scan_id) return preview();
  clearTimeout(previewTimer);
  previewVersion++;
  setOptions(data.options);
  $('ips').value = data.input;
  candidateCount = data.total;
  hint();
  applySnapshot(data, true);
  if (running()) schedulePoll();
}

$('scanForm').onsubmit = async event => {
  event.preventDefault();
  if (pending || (!running() && !candidateCount)) return;
  pending = true;
  updateControls();
  try {
    if (running()) {
      await api(`cancel?scan_id=${current.scan_id}`, {});
      // 正常轮询会取回已完整测量的结果，不展示只完成一部分的 IP。
      return;
    }
    const input = $('ips').value;
    const data = await api('scan', {
      ips: input, method: $('method').value, domain: $('domain').value,
      concurrency: $('concurrency').valueAsNumber, attempts: $('attempts').valueAsNumber,
    });
    applySnapshot({ ...data, results: [] }, true);
    schedulePoll(150);
  } catch (error) {
    notify(error.message);
    if (error.status === 409) await attach().catch(err => notify(err.message));
  } finally {
    pending = false;
    updateControls();
  }
};

async function init() {
  config = await api('config');
  $('ips').maxLength = config.max_input;
  $('ips').value = config.cidrs.join('\n');
  $('concurrency').max = config.max_concurrency;
  $('attempts').max = config.max_attempts;
  for (const host of config.domains) $('domain').add(new Option(host, host));
  setOptions(config.defaults);
  $('guideLimits').textContent = `仅接受内置 Cloudflare 范围内的 IP。CIDR 包含首尾地址，自动合并重复项，每批最多 ${config.max_addresses} 个。并发数是在途连接上限，每秒最多发起约 ${config.starts_per_second} 次连接，单次超时 ${config.timeout} 秒。`;
  await attach();
}
init().catch(error => notify(error.message)).finally(() => {
  pending = false;
  updateControls();
});
