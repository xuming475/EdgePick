<p align="center">
  <img src="./static/mark.svg" width="76" height="76" alt="EdgePick 标志">
</p>

<h1 align="center">EdgePick · Cloudflare IP 优选</h1>

<p align="center">在自己的网络上比较 Cloudflare IP 的连接延迟与稳定性，复制或导出候选地址。</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#读懂结果">读懂结果</a> ·
  <a href="#本地-api">本地 API</a> ·
  <a href="#常见问题">常见问题</a> ·
  <a href="#开发与测试">开发与测试</a>
</p>

EdgePick 用 Python 在本机发起测量，在浏览器中实时展示结果。你可以比较 **TCP 握手时间**，也可以用 **HTTPS 请求**确认连接能否通过证书验证并收到响应。两种模式都不测下载带宽。

- **输入**：混合粘贴 IPv4、IPv6 和 CIDR 网段，自动展开、去重并预览地址数量。
- **测量**：可调整并发上限和重复次数，支持中途停止、刷新页面后继续查看进度。
- **结果**：按列排序、筛选可用地址、复制纯 IP 或带延迟的列表，导出 TXT / CSV。
- **界面**：支持浅色和深色主题。前端使用原生 JavaScript，无需 Node.js、构建步骤或外部 CDN。

## 快速开始

准备 **Python 3.11 或更高版本**和现代浏览器。在 GitHub 点击 **Code → Download ZIP** 并解压，或克隆仓库。打开终端，进入包含 [main.py](./main.py) 的目录。

### Windows

在 PowerShell 或命令提示符中执行：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

安装完成后，日常使用直接双击 [start.cmd](./start.cmd) 即可。脚本会优先使用项目中的 `.venv`，不会自动安装依赖。

### macOS / Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

以后只需执行最后一行。如果已激活装好依赖的虚拟环境，三个平台都可以直接运行 `python main.py`。

### 第一次测量

1. 服务启动后会尝试打开浏览器。如果没有自动打开，请访问终端打印的 `http://127.0.0.1:端口/`。每次启动都由系统分配空闲端口。
2. 保留默认的 **48 个地址**，或粘贴自己的 Cloudflare 地址，用逗号、空格或换行分隔。输入时只做校验，点击 **开始扫描** 才会连接目标。
3. 选择 **TCP 握手延迟** 或 **HTTPS 请求延迟**。默认每个 IP 测量 3 次。进度条按探测次数推进，右侧数字显示已完成全部探测的 IP 数与总数。
4. 点击表头切换排序，悬停在异常状态上查看失败原因。点击单个 IP 可直接复制；批量复制和导出规则见下文。

点击 **停止扫描** 会保留已完整测量的结果。关闭网页不会停止任务；在终端按 `Ctrl+C` 才会退出服务。只想启动服务而不打开浏览器，可加 `--no-browser`。

## 读懂结果

以下为**模拟数据**，用于说明排名规则，不是推荐地址或实测结果：

| IP 地址 | 平均延迟 | 最小延迟 | 最大延迟 | 丢包率 | 状态 |
| --- | ---: | ---: | ---: | ---: | --- |
| `104.16.0.1` | 18 ms | 16 ms | 20 ms | 33.3% | 不稳定 |
| `104.17.0.2` | 23 ms | 21 ms | 25 ms | 0% | 可用 |
| `172.64.0.3` | — | — | — | 100% | 超时 |

第一个地址的三次测量为 16 ms、20 ms 和一次超时。平均值只计算成功的两次，所以它仍排第一。如果更看重稳定性，可以优先复测第二个地址。

> [!NOTE]
> 表中的「丢包率」是**失败探测次数 ÷ 总探测次数**，包括超时、连接失败、TLS 错误和 HTTP 错误，并非 ICMP 或链路层丢包率。至少成功一次就会计入「可用」，因此「仅看可用」也会显示部分失败的地址。

- **排名**：按平均延迟升序，平均值相同时优先失败率更低的地址，再按 IP 数值排序。全部失败的地址没有延迟值，排在最后。低于 80 ms 的延迟标绿，失败率达到 30% 或超时标红。
- **复制**：「复制优选 IP」默认取平均延迟最低的前 10 个可用地址，不随表格重排。点击右侧箭头可选前 10、20、50 个或全部可用地址，并选择是否附带平均延迟。
- **导出**：按当前筛选和排序导出**所有分页**。TXT 用制表符分列，CSV 使用带 BOM 的 UTF-8 编码，方便在 Excel 中打开。

## 测量方式与范围

| 模式 | 计时范围 | 成功条件 |
| --- | --- | --- |
| TCP | 发起连接至 TCP 握手完成 | 能与目标 IP 的 443 端口建立连接 |
| HTTPS | 发起连接至收到 `GET /` 的 HTTP 响应头，包含 TCP 和 TLS 握手 | 通过证书验证，收到 2xx 或 3xx 响应；不跟随重定向 |

HTTPS 每次新建连接，直连指定 IP，不通过 DNS 重新选择目标。`Host`、TLS SNI 和证书校验使用同一个域名，可选 `www.cloudflare.com` 或 `speed.cloudflare.com`。测量不读取 HTTP 代理环境变量。

| 设置 | 默认值 | 限制 |
| --- | --- | --- |
| 候选地址 | 3 个 `/28`，共 48 个地址 | 每批去重后最多 512 个，仅限内置 Cloudflare 地址范围 |
| 并发连接上限 | 200 | 1–200；每秒最多发起约 40 次连接，排队时间不计入延迟 |
| 每个 IP 的探测次数 | 3 | 1–10 |
| 单次超时 | 4 秒 | 固定值 |

CIDR 按网络边界展开，包含首尾地址。例如 `104.16.0.0/24` 包含 256 个候选地址。内置范围是[离线清单](./ip_utils.py)，不会自动更新，维护时可与 [Cloudflare 公布的 IP 范围](https://www.cloudflare.com/ips/) 核对。

## 本地 API

使用终端打印的地址作为根 URL。所有 POST 请求都需要 `Content-Type: application/json`。同一时间只能运行一个任务。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/api/config` | 获取默认网段、可选域名和参数上限 |
| `POST` | `/api/preview` | 校验输入并返回去重后的 `total`，不发起网络测量 |
| `POST` | `/api/scan` | 启动任务，返回 HTTP `202`、`scan_id` 和初始进度 |
| `GET` | `/api/progress` | 查询任务状态、已完成地址数、探测次数和耗时 |
| `GET` | `/api/result` | 获取已完成的结果；加 `include_input=true` 可同时获取输入内容 |
| `POST` | `/api/cancel?scan_id=任务ID` | 取消指定任务，请求体为 `{}` |

<details>
<summary><strong>请求示例、轮询方式与返回字段</strong></summary>

向 `POST /api/scan` 提交以下 JSON：

```json
{
  "ips": "104.16.0.1,104.17.0.2",
  "cidrs": ["172.64.0.0/30"],
  "method": "https",
  "domain": "www.cloudflare.com",
  "concurrency": 4,
  "attempts": 3
}
```

`ips` 和 `cidrs` 均接受字符串或字符串数组。两项都省略或都为 `null` 时使用默认列表；显式传入空列表且没有其他地址时会报错。`method` 默认为 `tcp`。

1. 记录响应中的 `scan_id`，约每 400 ms 查询一次 `GET /api/progress?scan_id=任务ID`。
2. `completed / total` 表示地址进度，`attempts_done / attempts_total` 表示探测次数进度。`elapsed_ms` 为任务耗时。
3. `status` 为 `running` 时可查看部分结果。任务进入 `completed`、`cancelled` 或 `failed` 后，调用 `GET /api/result?scan_id=任务ID` 读取最终保留的 `results`。尚无任务时状态为 `idle`。

单行结果示例，与上表第一行对应：

```json
{
  "ip": "104.16.0.1",
  "avg_ms": 18.0,
  "min_ms": 16.0,
  "max_ms": 20.0,
  "loss_pct": 33.3,
  "available": true,
  "error": "超时 ×1"
}
```

全部失败时三个延迟字段均为 `null`。`loss_pct` 是 0–100 的百分数；无失败时 `error` 为 `null`。查询时省略 `scan_id` 会读取最近的任务。任务冲突或 ID 过期返回 `409`，请求格式或参数错误返回 `422`，POST 未使用 JSON 返回 `415`。

</details>

## 常见问题

**为什么 TCP 很快，HTTPS 却失败？**  
TCP 只验证连接能否建立。HTTPS 还要完成 TLS 握手、验证证书并收到有效响应。请查看状态提示或导出文件中的失败详情。

**为什么换一个网络，排名就变了？**  
测量反映运行程序的电脑在当时的网络路径。运营商、网络负载和时段都会影响结果；多个 Anycast 地址也可能到达同一个边缘节点。

**刷新页面后结果还在吗？**  
只要服务仍在运行，重新打开同一个本地地址即可恢复最近的任务。结果仅保存在进程内存中，新任务会覆盖旧任务，退出服务后结果会清空。需要保留时请先导出。

**可以用 GitHub Pages 直接运行吗？**  
不能。GitHub Pages 只能托管静态前端，实际测量依赖本机 Python 服务。请通过 `main.py` 启动，不要直接打开 HTML 文件。服务只监听 `127.0.0.1`，没有对外认证机制，请勿转发到公网。

## 开发与测试

后端使用 FastAPI、asyncio 和 aiohttp，前端由同一服务提供。各模块的入口如下：

| 文件或目录 | 职责 |
| --- | --- |
| [main.py](./main.py) | API、同源检查、随机端口和浏览器启动 |
| [ip_utils.py](./ip_utils.py) | 地址校验、CIDR 展开与去重 |
| [prober.py](./prober.py) | TCP 和 HTTPS 单次测量、异常分类 |
| [scanner.py](./scanner.py) | 异步调度、限速、进度、取消与统计 |
| [static/](./static/) | 单页界面、主题、轮询、排序和导出 |
| [tests/](./tests/) | 后端单元与回环集成测试、前端数据测试 |

在已激活的虚拟环境中运行 Python 测试：

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

测试使用模拟响应、进程内 API 和本机回环连接，不访问公网，也不会打开真实浏览器。可选用 Node.js 22.7+ 运行 `node tests/results.test.mjs`，验证排序、复制和导出逻辑，无需安装 npm 依赖。

提交问题时，请附上操作系统、Python 版本、探测方式、最小复现步骤和脱敏后的错误信息。

---

EdgePick 是独立的第三方工具，并非 Cloudflare 官方产品。工具不会修改系统 DNS、代理或 hosts 文件。请遵守所在网络和相关服务的使用规则。
