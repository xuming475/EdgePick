"""不访问公网。运行：python -m unittest discover -s tests -v"""

import asyncio
import socket
import ssl
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlsplit

import httpx
import uvicorn

import main
from ip_utils import MAX_ADDRESSES, expand_ips
from prober import HTTPS_HOSTS, Prober, Sample
from scanner import Options, Scanner, sort_key, summarize


class AddressTests(unittest.TestCase):
    def test_default_and_overlapping_prefixes(self):
        self.assertEqual(len(expand_ips()), 48)
        ips = expand_ips('104.16.0.1，104.16.0.2\n104.16.0.1', ['104.16.0.3/24', '104.16.0.0/25'])
        self.assertEqual(len(ips), 256)
        self.assertEqual(ips[:3], ['104.16.0.1', '104.16.0.2', '104.16.0.0'])
        self.assertEqual(ips[-1], '104.16.0.255')

    def test_ipv6_and_singletons(self):
        self.assertEqual(expand_ips(['2606:4700:0::1', '2606:4700::/127', '104.17.0.1/32']),
                         ['2606:4700::1', '2606:4700::', '104.17.0.1'])
        self.assertEqual(len(expand_ips('104.16.0.0/23')), MAX_ADDRESSES)

    def test_reject_invalid_or_excessive_ranges(self):
        for item in ['', '  ,;', 'bad-name', '127.0.0.1', '::1', '2606:4700::1%eth0',
                     '104.16.0.0/33', '0.0.0.0/0', '2606:4700::/32', '104.16.0.0/23,104.17.0.1']:
            with self.subTest(item=item), self.assertRaises(ValueError):
                expand_ips(item)

    def test_latency_and_failure_stats(self):
        partial = summarize('104.16.0.1', [Sample(10), Sample(20), Sample(error='超时')])
        failed = summarize('104.16.0.2', [Sample(error='超时')] * 3)
        good = summarize('104.16.0.3', [Sample(15)])
        self.assertEqual((partial.min_ms, partial.avg_ms, partial.max_ms, partial.loss_pct), (10, 15, 20, 33.3))
        self.assertEqual((failed.avg_ms, failed.available, failed.loss_pct, failed.error), (None, False, 100, '超时 ×3'))
        self.assertEqual(sorted([partial, failed, good], key=sort_key), [good, partial, failed])


class ProberTests(unittest.IsolatedAsyncioTestCase):
    async def test_tcp_real_loopback_and_close(self):
        # 只将本次模拟拨号重定向到回环端口，同时检查业务代码的目标端口。
        done = asyncio.Event()

        async def handle(reader, writer):
            await reader.read()
            writer.close()
            await writer.wait_closed()
            done.set()

        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        port = server.sockets[0].getsockname()[1]
        original = asyncio.open_connection

        async def connect(ip, target_port):
            self.assertEqual((ip, target_port), ('104.16.0.1', 443))
            return await original('127.0.0.1', port)

        async with server, Prober('tcp', HTTPS_HOSTS[0], 1) as prober:
            with patch('prober.asyncio.open_connection', connect):
                sample = await prober.measure('104.16.0.1')
            self.assertGreaterEqual(sample.ms, 0)
            await asyncio.wait_for(done.wait(), 2)

    async def test_https_pinned_address_sni_and_redirects(self):
        domain = HTTPS_HOSTS[0]
        async with Prober('https', domain, 1) as prober:
            session = prober.session
            self.assertTrue(session.connector.force_close)
            self.assertFalse(session.trust_env)
            for code in [200, 302, 403, 503]:
                ctx = MagicMock()
                ctx.__aenter__.return_value = SimpleNamespace(status=code)
                with patch.object(session, 'get', return_value=ctx) as get:
                    sample = await prober.measure('2606:4700::1')
                get.assert_called_once_with('https://[2606:4700::1]/', server_hostname=domain,
                                            headers={'Host': domain, 'Connection': 'close'},
                                            allow_redirects=False)
                self.assertEqual(sample.ms is not None, code < 400)
                if code >= 400:
                    self.assertEqual(sample.error, f'HTTP {code}')
        self.assertTrue(session.closed)

    async def test_network_exceptions(self):
        async with Prober('tcp', HTTPS_HOSTS[0], 1) as prober:
            for error, label in [(socket.gaierror(), 'DNS'), (TimeoutError(), '超时'),
                                 (ssl.SSLError(), 'TLS'), (ConnectionRefusedError(), '拒绝'),
                                 (OSError(), '网络')]:
                with patch.object(prober, '_tcp', AsyncMock(side_effect=error)):
                    self.assertIn(label, (await prober.measure('104.16.0.1')).error)

    async def test_timeout_enforced(self):
        async def stalled(_):
            await asyncio.Event().wait()
        async with Prober('tcp', HTTPS_HOSTS[0], 1) as prober:
            with patch('prober.TIMEOUT_SECONDS', .02), patch.object(prober, '_tcp', stalled):
                self.assertEqual((await asyncio.wait_for(prober.measure('104.16.0.1'), 1)).error, '超时')


class ScanTests(unittest.IsolatedAsyncioTestCase):
    async def test_pool_limit_and_repeated_measurements(self):
        active = peak = calls = 0
        paired = asyncio.Event()

        async def fake(_, ip):
            nonlocal active, peak, calls
            active += 1
            calls += 1
            peak = max(peak, active)
            if active == 2:
                paired.set()
            await paired.wait()
            active -= 1
            return Sample(40 - int(ip.split('.')[-1]))

        scanner = Scanner()
        with patch.object(Prober, 'measure', fake):
            scanner.start(expand_ips('104.16.0.0/30'), Options(concurrency=2, attempts=3))
            with self.assertRaises(RuntimeError):
                scanner.start([], Options())
            await asyncio.wait_for(scanner.task, 3)
        result = scanner.result()
        self.assertEqual((peak, calls, result['attempts_done'], result['completed']), (2, 12, 12, 4))
        self.assertEqual(result['results'][0]['ip'], '104.16.0.3')
        self.assertEqual(result['status'], 'completed')

    async def test_cancel_before_first_worker_and_restart(self):
        scanner = Scanner()
        with patch.object(Prober, 'measure', AsyncMock(return_value=Sample(1))):
            scanner.start(['104.16.0.1'], Options())
            await scanner.cancel()
            self.assertEqual(scanner.state, 'cancelled')
            scanner.start(['104.16.0.2'], Options(attempts=1))
            await scanner.task
        self.assertEqual(scanner.result()['results'][0]['ip'], '104.16.0.2')


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = main.create_app()
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url='http://127.0.0.1', transport=httpx.ASGITransport(app=app)))
        # 哪怕校验回归，也不允许 API 测试意外访问公网。
        patcher = patch.object(Prober, 'measure', AsyncMock(return_value=Sample(10)))
        self.measure = patcher.start()
        self.addAsyncCleanup(patcher.stop)

    async def test_preview_and_input_limits(self):
        preview = await self.client.post('/api/preview', json={'ips': '104.16.0.1', 'cidrs': ['104.16.0.0/24']})
        self.assertEqual(preview.json()['total'], 256)
        for invalid in [{'concurrency': 201}, {'attempts': 0}, {'attempts': True}, {'method': 'udp'},
                        {'ips': 'not-an-ip'}, {'domain': 'invalid.example'}, {'ips': []}, {'port': 80}]:
            with self.subTest(data=invalid):
                response = await self.client.post('/api/scan', json=invalid)
                self.assertEqual(response.status_code, 422)
                self.assertIsInstance(response.json()['detail'], str)
        self.measure.assert_not_called()

    async def test_origin_and_host(self):
        for headers, code in [({'origin': 'https://invalid.example'}, 403),
                              ({'host': 'invalid.example'}, 400), ({'content-type': 'text/plain'}, 415)]:
            response = await self.client.post('/api/scan', json={}, headers=headers)
            self.assertEqual(response.status_code, code)
        self.measure.assert_not_called()

    async def test_scan_progress_and_result(self):
        self.assertEqual((await self.client.get('/api/progress')).json()['status'], 'idle')
        self.measure.side_effect = [Sample(error='超时'), Sample(20), Sample(5)]
        response = await self.client.post('/api/scan', json={'cidrs': '104.16.0.0/32', 'ips': '104.16.0.0'})
        self.assertEqual(response.status_code, 202)
        data = response.json()
        self.assertEqual((data['total'], data['attempts_total'], data['options']['concurrency']), (1, 3, 200))
        query = '?scan_id=' + data['scan_id']
        async with asyncio.timeout(3):
            while (await self.client.get('/api/progress' + query)).json()['status'] == 'running':
                await asyncio.sleep(.02)
        result = (await self.client.get('/api/result' + query)).json()
        self.assertEqual((result['status'], result['completed']), ('completed', 1))
        self.assertNotIn('input', result)
        restored = (await self.client.get('/api/result?include_input=true')).json()
        self.assertEqual(restored['input'], '104.16.0.0\n104.16.0.0/32')
        row = result['results'][0]
        self.assertEqual((row['avg_ms'], row['loss_pct'], row['available']), (12.5, 33.3, True))

    async def test_busy_stale_id_and_partial_cancel(self):
        entered = asyncio.Event()

        async def measure(ip):
            if ip.endswith('.0'):
                return Sample(22)
            entered.set()
            await asyncio.Event().wait()

        self.measure.side_effect = measure
        data = {'ips': '104.16.0.0/31', 'concurrency': 1, 'attempts': 1}
        first = (await self.client.post('/api/scan', json=data)).json()
        await asyncio.wait_for(entered.wait(), 2)
        self.assertEqual((await self.client.post('/api/scan', json=data)).status_code, 409)
        self.assertEqual((await self.client.post('/api/cancel?scan_id=old', json={})).status_code, 409)
        cancelled = (await self.client.post('/api/cancel?scan_id=' + first['scan_id'], json={})).json()
        self.assertEqual((cancelled['completed'], cancelled['status']), (1, 'cancelled'))
        self.assertEqual(len((await self.client.get('/api/result')).json()['results']), 1)


class LocalServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_server_and_browser_url(self):
        # 用真实随机端口验证服务和所有前端资源，只替换浏览器打开动作。
        loop = asyncio.get_running_loop()
        opened = loop.create_future()
        servers = []
        server_type = uvicorn.Server

        def make_server(config):
            servers.append(server_type(config))
            return servers[-1]

        def open_url(url):
            loop.call_soon_threadsafe(opened.set_result, url)

        with patch('main.uvicorn.Server', make_server), patch('main.open_browser', open_url):
            task = asyncio.create_task(main.serve(auto_open=True))
            try:
                url = await asyncio.wait_for(opened, 5)
                self.assertEqual(urlsplit(url).hostname, '127.0.0.1')
                self.assertGreater(urlsplit(url).port, 0)
                async with httpx.AsyncClient(base_url=url, trust_env=False) as client:
                    for path in ['', 'static/style.css', 'static/mark.svg', 'static/edge.svg',
                                 'static/app.js', 'static/results.js', 'static/data.js', 'api/progress', 'api/config']:
                        response = await client.get(path)
                        self.assertEqual(response.status_code, 200, path)
                        self.assertIn("default-src 'self'", response.headers['content-security-policy'])
                        if path.endswith('.js'):
                            self.assertIn('javascript', response.headers['content-type'])
                    self.assertEqual((await client.post('api/preview', json={})).json()['total'], 48)
            finally:
                for server in servers:
                    server.should_exit = True
                await asyncio.wait_for(task, 5)
