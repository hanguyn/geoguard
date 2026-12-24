const assert = require('node:assert/strict')
const fs = require('node:fs')
const crypto = require('node:crypto')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright-core')

const testUrl = process.env.GEOGUARD_TEST_URL
if (!testUrl) throw new Error('Set GEOGUARD_TEST_URL to a fresh, isolated Network Lab (for example http://localhost:8081).')
const url = new URL(testUrl)
const mainPorts = ['', '80', '443', '5173', '8000', '8001', '8080']
if (!['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) ||
    !['http:', 'https:'].includes(url.protocol) || mainPorts.includes(url.port) ||
    url.username || url.password) {
  throw new Error('Run only on an isolated local test port, never against the main GeoGuard app.')
}
const base = url.origin
const api = base + '/api/network'
const credentials = (role) => ({
  username: `network-e2e-${role}`,
  password: crypto.randomBytes(24).toString('base64url'),
})

function installedChrome() {
  if (process.env.GEOGUARD_CHROME_PATH) return process.env.GEOGUARD_CHROME_PATH
  return [
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
  ].find((name) => fs.existsSync(name))
}

function responseFor(page, path, method, timeout = 40000) {
  return page.waitForResponse((response) => new URL(response.url()).pathname === '/api/network' + path &&
    response.request().method() === method, { timeout })
}

async function clickApi(page, target, path, method = 'POST', code = 200) {
  // Start listening before the click. Use a combined await so rejected responses
  // cannot become unhandled rejections if Playwright fails to click.
  const [response] = await Promise.all([responseFor(page, path, method), target.click()])
  assert.equal(response.status(), code, `${method} ${path} should return HTTP ${code}`)
  return code === 204 ? null : response.json()
}

function nav(page, tab) {
  return page.getByRole('navigation', { name: 'Network modules' }).getByRole('button', { name: tab, exact: true })
}

async function selectTab(page, tab) {
  await nav(page, tab).click()
  await page.locator('.net-main').getByRole('heading', { name: tab, exact: true }).waitFor()
}

async function waitText(locator, text, timeout = 15000) {
  await locator.getByText(text, { exact: false }).first().waitFor({ timeout })
}

async function waitDisabled(locator) {
  // Locator assertions without depending on @playwright/test.
  await locator.waitFor({ state: 'visible' })
  await locator.evaluate((element) => {
    if (!element.disabled) throw new Error('Expected control to be disabled')
  })
}

async function waitNetworkState(page, state) {
  await page.locator(`.net-connection .net-chip.${state}`).waitFor({ timeout: 30000 })
}

function authHeaders(token) { return { Authorization: 'Bearer ' + token } }

async function run() {
  const browser = await chromium.launch({ executablePath: installedChrome() })
  const admin = credentials('admin')
  const viewer = credentials('viewer')
  const pageErrors = []
  let adminToken = null
  let testStarted = false

  try {
    const context = await browser.newContext({ viewport: { width: 1360, height: 900 } })
    await context.addInitScript(() => {
      navigator.geolocation.getCurrentPosition = (_, reject) => reject({
        code: 1, PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3,
      })
    })
    // No external map service is needed for testing the application controls.
    await context.route('https://tile.openstreetmap.org/**', (route) => route.abort())
    const page = await context.newPage()
    page.setDefaultTimeout(20000)
    page.on('pageerror', (error) => pageErrors.push(error.message))

    // Refuse to modify a previously initialized instance or a nonempty app.
    const [initialAuth, history, simulation] = await Promise.all([
      page.request.get(api + '/auth/status'),
      page.request.get(base + '/api/results'),
      page.request.get(base + '/api/simulation/status'),
    ])
    assert(initialAuth.ok() && history.ok() && simulation.ok(), 'Isolated test instance is not ready')
    assert.equal((await initialAuth.json()).configured, false, 'Refusing to bootstrap an already configured instance')
    assert.deepEqual(await history.json(), [], 'Refusing to run with existing attendance history')
    assert.equal((await simulation.json()).active, false, 'Refusing to run with an active attendance simulation')
    testStarted = true

    await page.goto(base)
    await page.getByRole('button', { name: 'Mạng & VPN', exact: true }).click()
    await page.getByRole('heading', { name: 'Thiết lập quản trị viên' }).waitFor()
    const authForm = page.locator('.net-auth-card')
    await authForm.getByLabel('Tên đăng nhập', { exact: true }).fill(admin.username)
    await authForm.getByLabel('Mật khẩu', { exact: true }).fill(admin.password)
    const login = await clickApi(page, authForm.getByRole('button', { name: 'Tạo quản trị viên', exact: true }), '/auth/bootstrap', 'POST', 201)
    assert.equal(login.user.username, admin.username)
    assert.equal(login.user.role, 'admin')
    assert(typeof login.token === 'string' && login.token.length > 20, 'Expected opaque auth session')
    adminToken = login.token
    assert.equal(await page.evaluate((token) => JSON.stringify(localStorage).includes(token) || JSON.stringify(sessionStorage).includes(token), adminToken), false, 'Auth token must not be stored in browser storage')

    await page.locator('.net-main').waitFor()
    await page.locator('.net-account').getByText(admin.username + ' · admin', { exact: true }).waitFor()
    await waitNetworkState(page, 'disconnected')
    const disconnected = await page.request.get(api + '/status', { headers: authHeaders(adminToken) })
    assert.equal(disconnected.status(), 200)
    const disconnectedState = await disconnected.json()
    assert.equal(disconnectedState.available, true, 'Expected actual agent, not missing infrastructure')
    assert.deepEqual([...disconnectedState.configured_gateway_ids].sort(), ['lab-01', 'lab-02', 'lab-03'], 'Expected all three WireGuard peers')

    const reportUrl = api + '/benchmarks/export-csv'
    const anonymousReport = await page.request.get(reportUrl)
    assert.equal(anonymousReport.status(), 401, 'Anonymous users must not download benchmark results')
    const initialHistory = await page.request.get(api + '/benchmarks', { headers: authHeaders(adminToken) })
    assert.deepEqual(await initialHistory.json(), [], 'Expected an empty benchmark history on a fresh test database')
    const disconnectedBenchmark = await page.request.post(api + '/benchmark', {
      headers: authHeaders(adminToken), data: { gateway_id: 'lab-01' },
    })
    assert.equal(disconnectedBenchmark.status(), 409, 'A disconnected tunnel must not produce a measurement')
    const routing = page.locator('.net-card').filter({ has: page.getByRole('heading', { name: 'Chọn Gateway phù hợp' }) })
    const region = routing.locator('select')
    await region.selectOption('LAB')
    const recommendButton = routing.getByRole('button', { name: 'Tìm Gateway', exact: true })
    const connectButton = routing.getByRole('button', { name: 'Kết nối', exact: true })
    // The agent collects its first real health sample asynchronously. Retry the
    // operation while the freshly started lab is collecting that measurement.
    let recommendation
    for (let attempt = 0; attempt < 24; attempt++) {
      recommendation = await clickApi(page, recommendButton, '/routing/recommend')
      if (recommendation.selected_gateway_id === 'lab-01' && recommendation.candidates.filter((entry) => entry.eligible).length === 3) break
      await page.waitForTimeout(1000)
    }
    assert.equal(recommendation.selected_gateway_id, 'lab-01', 'No eligible measured lab gateway')
    const candidate = recommendation.candidates.find(({ gateway_id }) => gateway_id === 'lab-01')
    assert(candidate && candidate.eligible && Number.isFinite(candidate.score), 'Expected real scored candidate')
    assert.deepEqual(recommendation.candidates.filter((entry) => entry.eligible).map((entry) => entry.gateway_id).sort(), ['lab-01', 'lab-02', 'lab-03'])
    await routing.getByRole('button', { name: 'Chọn lab-02', exact: true }).waitFor()
    await waitText(routing.locator('.net-recommendation'), 'Đề xuất: lab-01')

    const connected = await clickApi(page, connectButton, '/connect')
    assert.equal(connected.available, true)
    assert.equal(connected.state, 'connected')
    assert.equal(connected.gateway_id, 'lab-01')
    assert(connected.handshake_at && Number.isFinite(Date.parse(connected.handshake_at)), 'Expected real WireGuard handshake timestamp')
    assert(connected.rx_bytes > 0 && connected.tx_bytes > 0, 'Expected actual WireGuard transmit and receive counters')
    await waitNetworkState(page, 'connected')
    await waitText(page.locator('.net-connection'), 'lab-01')
    console.log('PASS: all three LAB gateways, weighted recommendation, real WireGuard handshake and traffic counters')

    await selectTab(page, 'Security')
    const evidencePanel = page.locator('.security-card')
    const report = await clickApi(page, evidencePanel.getByRole('button', { name: 'Kiểm tra cấu hình & tuyến', exact: true }), '/security/verify', 'GET')
    assert.equal(report.available, true)
    assert.equal(report.gateway_id, 'lab-01')
    assert(report.checked_at, 'Missing checked_at on agent evidence')
    for (const name of ['route', 'tunnel_probe', 'dns', 'ipv6', 'kill_switch']) {
      assert.equal(report.checks[name]?.status, 'pass', `Expected measured PASS for ${name}`)
    }
    assert.equal(report.checks.public_ip?.status, 'unknown', 'Public lookup must not run implicitly')
    assert.equal(report.checks.webrtc?.status, 'unknown', 'Browser WebRTC must remain unmeasured')
    await evidencePanel.locator('.net-evidence').waitFor()
    await waitText(evidencePanel, 'Kill switch')
    console.log('PASS: real route, tunnel, DNS, IPv6 and kill-switch checks; external IP/WebRTC states are truthful')

    await selectTab(page, 'Monitoring')
    await page.getByRole('heading', { name: 'Telemetry hiện tại' }).waitFor()
    const benchmark = page.locator('.net-benchmark')
    await benchmark.getByRole('heading', { name: 'Đo tốc độ tunnel bằng iPerf3', exact: true }).waitFor()
    const benchmarkButton = benchmark.getByRole('button', { name: 'Chạy iPerf3', exact: true })
    const csvButton = benchmark.getByRole('button', { name: 'Xuất CSV iPerf3', exact: true })
    await waitDisabled(csvButton)
    const sample = await clickApi(page, benchmarkButton, '/benchmark', 'POST', 201)
    assert.equal(sample.gateway_id, 'lab-01')
    assert(sample.id > 0 && sample.duration_ms > 0 && Date.parse(sample.measured_at))
    for (const field of ['upload_mbps', 'download_mbps']) {
      assert(Number.isFinite(sample[field]) && sample[field] > 0, 'Expected actual TCP throughput')
    }
    for (const field of ['upload_retransmits', 'download_retransmits']) {
      assert(Number.isInteger(sample[field]) && sample[field] >= 0, 'Expected a retransmission count')
    }
    await waitText(benchmark.locator('.net-benchmark-history'), 'lab-01')
    const [download] = await Promise.all([page.waitForEvent('download'), csvButton.click()])
    assert.equal(download.suggestedFilename(), 'geoguard-iperf3.csv')
    const parts = []
    for await (const part of await download.createReadStream()) parts.push(part)
    const file = Buffer.concat(parts)
    assert.deepEqual([...file.subarray(0, 3)], [0xef, 0xbb, 0xbf], 'CSV should include the UTF-8 BOM')
    const [header, row] = file.subarray(3).toString('utf8').trim().split(/\r?\n/)
    assert.equal(header, 'Mã phép đo,Gateway,Thời gian UTC,Upload (Mbps),Download (Mbps),Thời lượng (ms),Gửi lại upload,Gửi lại download')
    const columns = row.split(',')
    assert.equal(columns.length, 8)
    assert.equal(Number(columns[0]), sample.id)
    assert.equal(columns[1], sample.gateway_id)
    assert.equal(Date.parse(columns[2]), Date.parse(sample.measured_at))
    assert.deepEqual(columns.slice(3).map(Number), [sample.upload_mbps, sample.download_mbps,
      sample.duration_ms, sample.upload_retransmits, sample.download_retransmits])
    console.log('PASS: authenticated tunnel benchmark, real upload/download, saved history and privacy-safe CSV')
    const measurements = await page.request.get(api + '/metrics', { headers: authHeaders(adminToken) })
    assert.equal(measurements.status(), 200)
    const metrics = await measurements.json()
    assert(Number.isFinite(metrics.latency_ms), 'No latency sample from agent')
    assert(Number.isFinite(metrics.packet_loss_pct), 'No packet loss sample from agent')
    assert(metrics.monitored_at, 'Missing monitoring timestamp')
    const sessionRecords = await page.request.get(api + '/sessions', { headers: authHeaders(adminToken) })
    assert.equal(sessionRecords.status(), 200)
    assert((await sessionRecords.json()).some((record) => record.gateway_id === 'lab-01' && record.state === 'connected'))
    await waitText(page.locator('.net-card.net-full'), 'lab-01')
    for (const heading of ['So sánh Gateway', 'Độ trễ theo Gateway (ms)', 'Mất gói theo Gateway (%)', 'Throughput tunnel (Mbps)', 'Tài nguyên CPU / RAM (%)', 'Lịch sử chuyển Gateway']) {
      await page.getByRole('heading', { name: heading, exact: true }).waitFor()
    }
    await page.getByRole('img', { name: 'Biểu đồ Độ trễ theo Gateway (ms) theo thời gian', exact: true }).waitFor({ timeout: 30000 })
    const peers = await page.request.get(api + '/monitoring/gateways/history?limit=100', { headers: authHeaders(adminToken) })
    assert.equal(peers.status(), 200)
    assert(Array.isArray(await peers.json()), 'Expected persisted per-gateway monitoring samples')
    const events = await page.request.get(api + '/failover/events', { headers: authHeaders(adminToken) })
    assert.equal(events.status(), 200)
    assert(Array.isArray(await events.json()), 'Expected failover history feed')
    console.log('PASS: measured monitoring, per-gateway history, failover timeline and recorded session')

    await selectTab(page, 'VPN')
    // Exercise the opt-in multi-peer failover policy. Native outage and fail-closed
    // behavior are covered by the dedicated multi_gateway_acceptance.py test.
    const recovery = page.getByRole('checkbox', { name: 'Tự động khôi phục kết nối', exact: true })
    await recovery.waitFor()
    const initial = await page.request.get(api + '/recovery', { headers: authHeaders(adminToken) })
    assert.equal(initial.status(), 200)
    const currentPolicy = await initial.json()
    assert.equal(currentPolicy.available, true)
    if (!currentPolicy.enabled) {
      const enabled = await clickApi(page, recovery, '/recovery')
      assert.equal(enabled.enabled, true)
    }
    await page.locator('.net-recovery-toggle input:checked').waitFor()
    const disabled = await clickApi(page, recovery, '/recovery')
    assert.equal(disabled.enabled, false)
    await page.locator('.net-recovery-toggle input:not(:checked)').waitFor()
    console.log('PASS: explicit recovery ON/OFF policy')
    // Switch to a second real provisioned peer from the ranking UI.
    await routing.getByRole('button', { name: 'Chọn lab-02', exact: true }).click()
    const switched = await clickApi(page, routing.getByRole('button', { name: 'Kết nối lại', exact: true }), '/reconnect')
    assert.equal(switched.state, 'connected')
    assert.equal(switched.gateway_id, 'lab-02')
    assert(switched.handshake_at && switched.rx_bytes > 0 && switched.tx_bytes > 0)
    await waitText(page.locator('.net-connection'), 'lab-02')
    await selectTab(page, 'Security')
    assert.equal(await page.locator('.net-evidence').count(), 0, 'Previous gateway security evidence survived a switch')
    await selectTab(page, 'VPN')
    console.log('PASS: manual gateway switch and stale verification cleared')
    const policy = await clickApi(page, recovery, '/recovery')
    assert.equal(policy.armed, true)
    await selectTab(page, 'Monitoring')
    const demo = page.locator('.net-lab-demo')
    await demo.getByRole('heading', { name: 'Thử chuyển Gateway khi mất kết nối', exact: true }).waitFor()
    const startDemo = demo.getByRole('button', { name: 'Mô phỏng sự cố 60 giây', exact: true })
    const outage = await clickApi(page, startDemo, '/lab/outage')
    assert.equal(outage.active, true)
    assert.equal(outage.gateway_id, 'lab-02')
    assert.equal(Date.parse(outage.expires_at) - Date.parse(outage.started_at), 60000)
    await demo.locator('.net-lab-countdown').waitFor()
    const historyRow = page.locator('.net-failover-history tbody tr').filter({ hasText: 'lab-02' })
    await historyRow.locator('.net-chip.success').waitFor({ timeout: 65000 })
    const recovered = await (await page.request.get(api + '/status', { headers: authHeaders(adminToken) })).json()
    assert.equal(recovered.state, 'connected')
    assert.notEqual(recovered.gateway_id, 'lab-02')
    assert(recovered.checks.kill_switch_active && recovered.handshake_at)
    await waitText(demo.locator('.net-lab-result'), recovered.gateway_id)
    await waitDisabled(benchmarkButton)
    const restore = demo.getByRole('button', { name: 'Khôi phục Gateway', exact: true })
    const restored = await clickApi(page, restore, '/lab/restore')
    assert.equal(restored.active, false)
    await demo.locator('.net-lab-countdown').waitFor({ state: 'hidden' })
    await selectTab(page, 'VPN')
    await waitText(page.locator('.net-connection'), recovered.gateway_id)
    console.log('PASS: controlled isolated fault, automatic peer change, failover evidence and early restoration')
    const disconnect = await clickApi(page, page.getByRole('button', { name: 'Ngắt phiên', exact: true }), '/disconnect')
    assert.equal(disconnect.state, 'disconnected')
    assert.equal(disconnect.gateway_id, null)
    await waitNetworkState(page, 'disconnected')

    // A new JP inventory record remains planned; no simulated healthy remote
    // gateway can be recommended as an executable WireGuard endpoint.
    await selectTab(page, 'Gateways')
    const manager = page.locator('.net-card').filter({ has: page.getByRole('heading', { name: 'Đăng ký Gateway' }) })
    await manager.getByPlaceholder('jp-01').fill('jp-qa-01')
    await manager.getByPlaceholder('Tokyo VPS').fill('Tokyo QA planned')
    await manager.getByLabel('Khu vực', { exact: true }).fill('JP')
    await manager.getByLabel('Mã quốc gia', { exact: true }).fill('JP')
    await manager.getByLabel('Thành phố', { exact: true }).fill('Tokyo')
    await manager.getByLabel('Vĩ độ', { exact: true }).fill('35.68')
    await manager.getByLabel('Kinh độ', { exact: true }).fill('139.76')
    const registered = await clickApi(page, manager.getByRole('button', { name: 'Đăng ký Gateway', exact: true }), '/gateways', 'POST', 201)
    assert.equal(registered.id, 'jp-qa-01')
    assert.equal(registered.status, 'planned')
    assert.equal(registered.available, false)
    await waitText(page.locator('.net-gateway-list'), 'Tokyo QA planned')
    await selectTab(page, 'VPN')
    await routing.locator('select').selectOption('JP')
    const japan = await clickApi(page, recommendButton, '/routing/recommend')
    assert.equal(japan.selected_gateway_id, null)
    const planned = japan.candidates.find((entry) => entry.gateway_id === 'jp-qa-01')
    assert(planned && !planned.eligible, 'Unprovisioned gateway must not be eligible')
    await waitText(routing.locator('.net-recommendation'), 'Chưa có Gateway đủ điều kiện tại vùng này')
    await waitDisabled(connectButton)
    console.log('PASS: remote JP registration remains planned and cannot connect')

    // Create a test viewer through the actual admin interface, then verify that
    // the client disables operations and the server rejects a direct request.
    await selectTab(page, 'Accounts')
    const account = page.locator('.net-card').filter({ has: page.getByRole('heading', { name: 'Quản lý tài khoản' }) })
    await account.getByLabel('Tên đăng nhập', { exact: true }).fill(viewer.username)
    await account.getByLabel('Mật khẩu mới', { exact: true }).fill(viewer.password)
    await account.locator('form select').selectOption('viewer')
    const created = await clickApi(page, account.getByRole('button', { name: 'Tạo tài khoản', exact: true }), '/auth/users', 'POST', 201)
    assert.equal(created.role, 'viewer')
    await waitText(account.locator('.net-user-list'), viewer.username)
    const auditPanel = page.locator('.net-card').filter({ has: page.getByRole('heading', { name: 'Nhật ký quản trị và kết nối' }) })
    await waitText(auditPanel, 'network.connect')
    await waitText(auditPanel, 'network.disconnect')
    await waitText(auditPanel, 'network.gateway.create')
    await clickApi(page, page.getByRole('button', { name: 'Đăng xuất', exact: true }), '/auth/logout', 'POST', 204)
    await page.getByRole('heading', { name: 'Đăng nhập Control Plane' }).waitFor()
    await authForm.getByLabel('Tên đăng nhập', { exact: true }).fill(viewer.username)
    await authForm.getByLabel('Mật khẩu', { exact: true }).fill(viewer.password)
    const viewerLogin = await clickApi(page, authForm.getByRole('button', { name: 'Đăng nhập', exact: true }), '/auth/login')
    assert.equal(viewerLogin.user.role, 'viewer')
    await selectTab(page, 'VPN')
    await routing.locator('select').selectOption('LAB')
    const viewerRecommendation = await clickApi(page, recommendButton, '/routing/recommend')
    assert.equal(viewerRecommendation.selected_gateway_id, 'lab-01')
    await waitDisabled(connectButton)
    const denied = await page.request.post(api + '/connect', {
      headers: authHeaders(viewerLogin.token), data: { gateway_id: 'lab-01' },
    })
    assert.equal(denied.status(), 403, 'Viewer must not connect even through a direct API request')
    await waitDisabled(page.getByRole('checkbox', { name: 'Tự động khôi phục kết nối', exact: true }))
    const recoveryDenied = await page.request.post(api + '/recovery', {
      headers: authHeaders(viewerLogin.token), data: { enabled: true },
    })
    assert.equal(recoveryDenied.status(), 403, 'Viewer must not enable automatic recovery via API')
    const verificationDenied = await page.request.get(api + '/security/verify', { headers: authHeaders(viewerLogin.token) })
    assert.equal(verificationDenied.status(), 403, 'Viewer must not perform active security checks via API')
    const deniedBenchmark = await page.request.post(api + '/benchmark', {
      headers: authHeaders(viewerLogin.token), data: { gateway_id: 'lab-01' },
    })
    assert.equal(deniedBenchmark.status(), 403, 'Viewer must not generate measurement traffic')
    for (const path of ['outage', 'restore']) {
      const deniedDemo = await page.request.post(api + '/lab/' + path, {
        headers: authHeaders(viewerLogin.token), data: path === 'outage' ? { gateway_id: 'lab-01' } : {},
      })
      assert.equal(deniedDemo.status(), 403, 'Viewer must not change lab network conditions')
    }
    await selectTab(page, 'Monitoring')
    await waitText(benchmark.locator('.net-benchmark-history'), 'lab-01')
    await waitDisabled(benchmarkButton)
    const viewerCsv = await page.request.get(reportUrl, { headers: authHeaders(viewerLogin.token) })
    assert.equal(viewerCsv.status(), 200, 'Viewer may export saved measurements')
    assert.equal(viewerCsv.headers()['cache-control'], 'no-store')
    await selectTab(page, 'Accounts')
    await page.getByRole('heading', { name: 'Quyền tài khoản' }).waitFor()
    console.log('PASS: viewer UI restrictions, server-side RBAC, and account management')

    await page.setViewportSize({ width: 390, height: 844 })
    const consoleBounds = await page.locator('.network-console').boundingBox()
    assert(consoleBounds && consoleBounds.width <= 390, 'Network console should fit a mobile viewport')

    // Revoke the active viewer from a separate admin session. The browser must
    // detect the real HTTP 401 on its normal background poll and clear its UI.
    // No browser request interception or fake clock is used for the revocation.
    const anotherAdmin = await page.request.post(api + '/auth/login', { data: admin })
    assert.equal(anotherAdmin.status(), 200)
    adminToken = (await anotherAdmin.json()).token
    const [unauthorized, revoked] = await Promise.all([
      page.waitForResponse((response) => {
        const pathname = new URL(response.url()).pathname
        return pathname.startsWith('/api/network/') && response.status() === 401 &&
          response.request().headers().authorization === 'Bearer ' + viewerLogin.token
      }, { timeout: 20000 }),
      page.request.patch(api + '/auth/users/' + created.id, {
        headers: authHeaders(adminToken), data: { active: false },
      }),
    ])
    assert.equal(revoked.status(), 200)
    assert.equal((await revoked.json()).active, false)
    assert.equal(unauthorized.status(), 401)
    await page.getByRole('heading', { name: 'Đăng nhập Control Plane' }).waitFor()
    await page.locator('.net-main').waitFor({ state: 'detached' })
    assert.equal(await page.locator('.net-account').count(), 0, 'Revoked user remains visible')
    console.log('PASS: background polling clears the authenticated console after server-side session revocation')

    await page.getByRole('button', { name: 'Định vị & Điểm danh' }).click()
    await page.getByRole('button', { name: 'Mạng & VPN', exact: true }).waitFor()
    assert.deepEqual(await (await page.request.get(base + '/api/results')).json(), [], 'Network lab mutated attendance history')
    assert.deepEqual(pageErrors, [], 'Unexpected browser JavaScript errors')
    console.log('PASS: GeoGuard frontend Network Lab acceptance')
  } finally {
    // The test leaves its isolated auth and audit records for investigation.
    // Only disconnect on failures after a successful bootstrap, and only via
    // the confirmed isolated port. Never reset or delete user databases.
    if (testStarted && adminToken) {
      const cleanup = await browser.newContext()
      try {
        const response = await cleanup.request.get(api + '/status', { headers: authHeaders(adminToken) })
        if (response.ok() && (await response.json()).state !== 'disconnected') {
          await cleanup.request.post(api + '/disconnect', { headers: authHeaders(adminToken) })
        }
      } catch { /* best-effort cleanup of this test lab */ }
      await cleanup.close()
    }
    await browser.close()
  }
}

run().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
