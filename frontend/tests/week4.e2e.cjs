const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

function loadPlaywright() {
  if (process.env.PLAYWRIGHT_MODULE) return require(process.env.PLAYWRIGHT_MODULE)
  try {
    return require('playwright-core')
  } catch {
    return require(path.join(__dirname, '../../venv/browser-qa/node_modules/playwright-core'))
  }
}

const testUrl = process.env.GEOGUARD_TEST_URL
if (!testUrl) throw new Error('Set GEOGUARD_TEST_URL to a fresh, isolated GeoGuard test instance.')
const url = new URL(testUrl)
const normalPorts = ['', '80', '443', '5173', '8000', '8001', '8080']
if (!['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) ||
    !['http:', 'https:'].includes(url.protocol) || normalPorts.includes(url.port)) {
  throw new Error('Use a local, isolated test port such as 8081, never the main GeoGuard instance.')
}
const base = url.origin

const fakeGps = { latitude: 10.12345678, longitude: 106.98765432 }
const cases = [
  ['TC02', 'Trong vùng', false],
  ['TC04', 'Cần xác minh', false],
  ['TC03', 'Ngoài vùng', false],
  ['TC01', 'Ngoài vùng', false],
  ['TC06', 'Trong vùng', true],
  ['TC14', 'Cần xác minh', false],
]
const expectedRows = []

function addResult(result, status, warning) {
  assert.equal(result.status, status, 'Unexpected geofence verdict')
  assert.equal(Boolean(result.geoip_warning), warning, 'Unexpected GeoIP warning')
  expectedRows.push(result)
}

function localChrome() {
  if (process.env.GEOGUARD_CHROME_PATH) return process.env.GEOGUARD_CHROME_PATH
  const candidates = [
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
  ]
  return candidates.find((candidate) => fs.existsSync(candidate))
}

const { chromium } = loadPlaywright()

async function check() {
  const browser = await chromium.launch({ executablePath: localChrome() })
  const denied = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const errors = []
  const page = await denied.newPage()
  page.setDefaultTimeout(10000)
  page.on('pageerror', (error) => errors.push(error.message))
  try {
    // Protect real history. Do not reset or delete nonempty databases.
    const initialResults = await page.request.get(base + '/api/results')
    const initialStatus = await page.request.get(base + '/api/simulation/status')
    assert(initialResults.ok() && initialStatus.ok(), 'Test API not ready')
    assert.deepEqual(await initialResults.json(), [], 'Test history must be empty before running')
    assert.equal((await initialStatus.json()).active, false, 'Test session must be stopped')

    // TC05/TC11: permission denial must not silently turn a manual origin into true GPS.
    await denied.addInitScript(() => {
      navigator.geolocation.getCurrentPosition = (_, reject) => reject({
        code: 1, PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3,
      })
    })
    // The acceptance suite tests GeoGuard, not the external tile provider.
    await denied.route('https://tile.openstreetmap.org/**', (route) => route.abort())
    await page.goto(base)
    await selectTab(page, 'Vị trí gốc')
    const origin = page.locator('section[aria-labelledby="device-title"]')
    await origin.getByRole('alert').filter({ hasText: 'Quyền vị trí bị từ chối' }).waitFor()
    await origin.getByLabel('Dữ liệu mẫu').selectOption('Mẫu Hà Nội')
    await origin.getByText('Mẫu Hà Nội', { exact: true }).first().waitFor()
    assert.equal(await page.locator('.map-marker.real').count(), 0)
    assert.equal(await page.locator('.map-marker.device').count(), 1)
    await selectTab(page, 'So sánh')
    await page.locator('.comparison-source.real').getByText('Chưa nhận được GPS trình duyệt').waitFor()
    await page.locator('.comparison-source.geoip').getByText('Không dùng GeoIP').waitFor()
    assert.equal(await page.locator('.map-marker.geoip').count(), 0)

    await selectTab(page, 'Dashboard')
    await page.locator('.dashboard-empty').waitFor()
    assert.equal(await page.locator('.dashboard-metrics').count(), 0)

    // TC01–04, TC06, TC14: the interactive defense cases use the actual verify API.
    for (const [id, status, warning] of cases) {
      const result = await runCase(page, id)
      addResult(result, status, warning)
    }

    // Run TC06 once more to inspect the map and compare its enabled source.
    addResult(await runCase(page, 'TC06'), 'Trong vùng', true)
    await selectTab(page, 'So sánh')
    await page.locator('.comparison-source.simulation').getByText('Đang có hiệu lực').waitFor()
    await page.locator('.map-marker.geoip').waitFor()
    assert.match(await pairDistance(page, 2), /\d.*km/)
    assert.equal(await pairDistance(page, 0), 'Chưa đủ dữ liệu')
    await page.getByRole('button', { name: 'Xem tất cả vị trí' }).click()
    const geoip = await page.locator('.map-marker.geoip').boundingBox()
    assert(geoip && geoip.x >= 0 && geoip.x < 1440 && geoip.y >= 0 && geoip.y < 900)

    // TC15: wait for the real backend TTL; never fake the age or backend result.
    if (process.env.GEOGUARD_SKIP_TTL !== '1') {
      await chooseCase(page, 'TC15')
      const startResponse = waitForApi(page, '/api/simulation/start')
      await page.getByRole('button', { name: 'Bắt đầu kịch bản' }).click()
      const session = await (await startResponse).json()
      const expiry = page.getByRole('button', { name: 'Đánh giá dữ liệu hết hạn' })
      await expiry.waitFor()
      assert.equal(await expiry.isDisabled(), true)
      const verification = waitForApi(page, '/api/verify', 75000)
      await expiry.click({ timeout: 75000 })
      const result = await (await verification).json()
      assert(Date.parse(result.created_at) - Date.parse(session.started_at) > 60000)
      assert.match(result.reason, /vượt TTL/)
      addResult(result, 'Cần xác minh', false)
      await page.locator('.demo-outcome[data-pass="true"]').waitFor()
    } else {
      console.log('SKIP: browser TTL countdown only; backend TTL unit tests should still be run.')
    }

    // TC07: stop from the defense case and verify no active point remains.
    await stopCase(page, 'Đang chờ vị trí mới')
    await selectTab(page, 'So sánh')
    await page.locator('.comparison-source.simulation').getByText('Điểm nháp', { exact: false }).waitFor()
    await selectTab(page, 'Kiểm thử')
    await page.locator('.live-summary').getByText('Đang chờ vị trí mới...').waitFor()

    // TC09: compare visible totals and distribution to the cases this test created.
    await selectTab(page, 'Dashboard')
    await checkDashboard(page)
    await page.getByLabel('Phạm vi thống kê').selectOption('recent')
    await checkDashboard(page, expectedRows.slice(-10))
    await page.getByLabel('Phạm vi thống kê').selectOption('all')

    // TC08: a refresh failure retains the last data; disconnected verification is disabled.
    await page.route('**/api/**', (route) => route.abort())
    await page.locator('.dashboard').getByRole('button', { name: 'Tải lại' }).click()
    await page.locator('.dashboard .notice').filter({ hasText: 'Không tải được thống kê' }).waitFor()
    await checkDashboard(page)
    await page.locator('.session-footer').getByRole('alert')
      .filter({ hasText: 'Không kết nối được backend' }).waitFor()
    assert.equal(await page.getByRole('button', { name: 'Chạy & đánh giá' }).isDisabled(), true)
    await selectTab(page, 'Lịch sử')
    assert.equal(await page.locator('.history-list li').count(), expectedRows.length)
    await page.unroute('**/api/**')
    await page.waitForFunction(() => !document.querySelector('.session-footer [role="alert"]'))

    // A separate browser context supplies a known synthetic position through the
    // browser geolocation API, preserving the distinction from manual origin.
    const granted = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      geolocation: fakeGps,
      permissions: ['geolocation'],
    })
    await granted.route('https://tile.openstreetmap.org/**', (route) => route.abort())
    const realPage = await granted.newPage()
    realPage.setDefaultTimeout(10000)
    realPage.on('pageerror', (error) => errors.push(error.message))
    await realPage.goto(base)
    await realPage.locator('.map-marker.real').waitFor()
    await selectTab(realPage, 'Vị trí gốc')
    await realPage.locator('.device-readout').getByText('Vị trí thực tế từ trình duyệt').waitFor()
    await realPage.getByLabel('Dữ liệu mẫu').selectOption('Mẫu Thủ Đức')
    await realPage.locator('.map-marker.device:not(.real)').waitFor()
    assert.equal(await realPage.locator('.map-marker.real').count(), 1)

    // TC10: all three graphical sources and pair distances are available.
    addResult(await runCase(realPage, 'TC06'), 'Trong vùng', true)
    await selectTab(realPage, 'So sánh')
    await realPage.locator('.comparison-source.real').getByText('Vị trí từ trình duyệt').waitFor()
    await realPage.locator('.map-marker.geoip').waitFor()
    assert.equal(await realPage.locator('.map-marker.real').count(), 1)
    for (let index = 0; index < 3; index++) {
      assert.match(await pairDistance(realPage, index), /\d.*(?:m|km)/)
    }
    await stopCase(realPage, 'Thiết bị thật')
    await selectTab(realPage, 'Kiểm thử')
    await realPage.locator('.live-summary').getByText('Thiết bị thật').waitFor()
    const realVerification = waitForApi(realPage, '/api/verify')
    await realPage.getByRole('button', { name: 'Chỉ đánh giá vị trí hiện tại' }).click()
    const realResult = await (await realVerification).json()
    assert.match(realResult.source_label, /Thiết bị thật/)
    addResult(realResult, 'Ngoài vùng', false)

    // Verify the ordinary workflow too, and distinguish the recent 10-row scope.
    await realPage.getByRole('button', { name: 'Sát biên 95 m' }).click()
    const quickVerification = waitForApi(realPage, '/api/verify')
    await realPage.getByRole('button', { name: 'Chạy & đánh giá' }).click()
    addResult(await (await quickVerification).json(), 'Cần xác minh', false)
    await realPage.locator('.verification-result[role="status"][data-status="Cần xác minh"]').waitFor()
    const quickStop = waitForApi(realPage, '/api/simulation/stop')
    await realPage.getByRole('button', { name: 'Dừng', exact: true }).click()
    assert.equal((await quickStop).status(), 200)
    await selectTab(realPage, 'Dashboard')
    await checkDashboard(realPage)
    await realPage.getByLabel('Phạm vi thống kê').selectOption('recent')
    await checkDashboard(realPage, expectedRows.slice(-10))
    await realPage.getByLabel('Phạm vi thống kê').selectOption('all')

    // A page reload must still show all history, and the mobile footer stays usable.
    await realPage.reload()
    await selectTab(realPage, 'Lịch sử')
    await realPage.locator('.history-list li').nth(expectedRows.length - 1).waitFor()
    assert.equal(await realPage.locator('.history-list li').count(), expectedRows.length)
    const allRows = await (await realPage.request.get(base + '/api/results')).json()
    assert.deepEqual(allRows.map((row) => row.id).sort((a, b) => a - b),
      expectedRows.map((row) => row.id).sort((a, b) => a - b),
      'Unexpected records; do not modify server history')

    const downloadPromise = realPage.waitForEvent('download')
    await realPage.getByRole('link', { name: 'Xuất CSV' }).click()
    const download = await downloadPromise
    assert.equal(download.suggestedFilename(), 'geoguard-results.csv')
    const buffers = []
    for await (const chunk of await download.createReadStream()) buffers.push(chunk)
    const csvBytes = Buffer.concat(buffers)
    assert.equal(csvBytes.subarray(0, 3).toString('hex'), 'efbbbf')
    const csvText = csvBytes.subarray(3).toString('utf-8')
    assert(csvText.startsWith('Mã ca thử,Nguồn dữ liệu có nhãn,Thời gian,Khoảng cách d (m),Sai số giả định a (m),Kết quả xét vùng,Cảnh báo GeoIP,Giải thích'))
    assert(!csvText.includes(String(fakeGps.latitude)) && !csvText.includes(String(fakeGps.longitude)))
    assert(!csvText.includes('device_latitude') && !csvText.includes('device_longitude'))

    await realPage.setViewportSize({ width: 390, height: 844 })
    const footer = await realPage.locator('.session-footer').boundingBox()
    assert(footer && footer.y + footer.height <= 845)
    assert.equal(await realPage.getByRole('button', { name: 'Chạy & đánh giá' }).isVisible(), true)
    await realPage.getByRole('button', { name: 'Thu gọn bảng điều khiển' }).click()
    assert.equal(await realPage.getByRole('button', { name: 'Chạy & đánh giá' }).isVisible(), true)
    await realPage.getByRole('button', { name: 'Mở bảng điều khiển' }).click()

    // Delete only if this was freshly isolated and all records were created here.
    const beforeDelete = await (await realPage.request.get(base + '/api/results')).json()
    assert.deepEqual(beforeDelete.map((row) => row.id).sort((a, b) => a - b),
      expectedRows.map((row) => row.id).sort((a, b) => a - b),
      'Unexpected records; do not delete any history')
    realPage.once('dialog', (dialog) => dialog.accept())
    await realPage.getByRole('button', { name: 'Xóa lịch sử' }).click()
    await realPage.getByText('Chưa có kết quả đánh giá.', { exact: true }).waitFor()
    await selectTab(realPage, 'Dashboard')
    await realPage.locator('.dashboard-empty').waitFor()
    assert.deepEqual(await (await realPage.request.get(base + '/api/results')).json(), [])
    assert.deepEqual(errors, [])
    console.log('PASS: demo verdicts, GPS deny/grant/manual origin, comparison, dashboard counts and offline retention, stop, history, CSV privacy, delete, responsive footer.')
  } finally {
    await browser.close()
  }
}

async function selectTab(page, name) {
  await page.getByRole('tab', { name, exact: true }).click()
}

async function chooseCase(page, id) {
  await selectTab(page, 'Demo')
  await page.getByRole('button', { name: new RegExp('^' + id + '\\s') }).click()
}

function waitForApi(page, endpoint, timeout = 10000) {
  return page.waitForResponse((response) =>
    new URL(response.url()).pathname === endpoint && response.request().method() === 'POST',
  { timeout })
}

async function runCase(page, id) {
  await chooseCase(page, id)
  const verifyResponse = waitForApi(page, '/api/verify')
  await page.getByRole('button', { name: 'Chạy kịch bản' }).click()
  const response = await verifyResponse
  assert.equal(response.status(), 201)
  const result = await response.json()
  await page.locator('.demo-outcome[data-pass="true"]').waitFor()
  return result
}

async function stopCase(page, source) {
  await chooseCase(page, 'TC07')
  const start = waitForApi(page, '/api/simulation/start')
  await page.getByRole('button', { name: 'Bắt đầu kịch bản' }).click()
  assert.equal((await start).status(), 200)
  const stop = waitForApi(page, '/api/simulation/stop')
  await page.getByRole('button', { name: 'Dừng và kiểm tra' }).click()
  assert.equal((await stop).status(), 200)
  await page.locator('.demo-outcome[data-pass="true"]').getByText(source, { exact: false }).waitFor()
}

async function pairDistance(page, index) {
  const text = await page.locator('.comparison-distances dd').nth(index).textContent()
  return text.trim()
}

async function checkDashboard(page, records = expectedRows) {
  const count = (status) => records.filter((row) => row.status === status).length
  const dashboard = page.locator('.dashboard')
  const total = dashboard.locator('.dashboard-metrics .dashboard-metric').first().locator('strong')
  const warnings = dashboard.locator('.dashboard-warning strong')
  const counts = records.filter((row) => Boolean(row.geoip_warning)).length
  // Wait for data, rather than asserting against a previous snapshot mid-refresh.
  await dashboard.waitFor()
  await total.filter({ hasText: new RegExp('^' + records.length + '$') }).waitFor()
  assert.equal(Number((await total.textContent()).trim()), records.length)
  assert.equal(Number((await warnings.textContent()).trim().split(/\s/)[0]), counts)
  for (const [tone, status] of [['inside', 'Trong vùng'], ['outside', 'Ngoài vùng'], ['review', 'Cần xác minh']]) {
    const value = dashboard.locator('[data-tone="' + tone + '"] strong')
    assert.equal(Number((await value.textContent()).trim().split(/\s/)[0]), count(status))
  }
  assert.equal(await dashboard.locator('.dashboard-distances dd').count(), 4)
}

check().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
