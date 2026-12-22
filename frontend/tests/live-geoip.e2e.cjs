const assert = require('node:assert/strict')
const fs = require('node:fs')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright-core')

const testUrl = process.env.GEOGUARD_TEST_URL
if (!testUrl) throw new Error('Set GEOGUARD_TEST_URL to an isolated local GeoGuard instance, such as http://localhost:8081.')
const url = new URL(testUrl)
const defaultPorts = ['', '80', '443', '5173', '8000', '8001', '8080']
if (!['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) ||
    !['http:', 'https:'].includes(url.protocol) || defaultPorts.includes(url.port)) {
  throw new Error('Run only against an isolated local GeoGuard instance on a separate test port.')
}
const base = url.origin

const fakeGps = { latitude: 10.12345678, longitude: 106.98765432 }
const firstIp = '198.51.100.11'
const secondIp = '203.0.113.45'
const liveLabel = 'GeoIP thực (mạng backend)'
const simulatedFailure = 'Dịch vụ GeoIP đang bận. Vui lòng thử lại.'

function fixture(id, publicIp, expirationMs = 300000) {
  const now = Date.now()
  return {
    profile: {
      id: 'live:' + id,
      label: liveLabel,
      coordinates: { latitude: 21.021, longitude: 105.835 },
    },
    public_ip: publicIp,
    city: 'Thành phố thử nghiệm',
    region: 'Khu vực thử nghiệm',
    country: 'Việt Nam',
    isp: 'Nhà mạng thử nghiệm',
    asn: 64512,
    retrieved_at: new Date(now).toISOString(),
    expires_at: new Date(now + expirationMs).toISOString(),
  }
}

function localChrome() {
  if (process.env.GEOGUARD_CHROME_PATH) return process.env.GEOGUARD_CHROME_PATH
  return [
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
  ].find((candidate) => fs.existsSync(candidate))
}

async function selectTab(page, label) {
  await page.getByRole('tab', { name: label, exact: true }).click()
}

async function expectSelectedGeoIP(page, input, profileId, markerLabel) {
  await page.locator('.map-marker.geoip[title="' + markerLabel + '"]').waitFor()
  assert.equal(await input.inputValue(), profileId)
}

async function run() {
  const browser = await chromium.launch({ executablePath: localChrome() })
  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      permissions: ['geolocation'],
      geolocation: fakeGps,
    })
    const page = await context.newPage()
    page.setDefaultTimeout(12000)
    const pageErrors = []
    const writes = []
    const verifyBodies = []
    let lookupRequests = 0
    let directProviderRequests = 0
    page.on('pageerror', (error) => pageErrors.push(error.message))

    // The UI test never performs real lookups or writes to the database.
    await context.route('https://tile.openstreetmap.org/**', (route) => route.abort())
    await context.route('https://ipwho.is/**', (route) => {
      directProviderRequests++
      return route.abort()
    })
    await context.route('**/api/**', (route) => {
      const request = route.request()
      if (['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.fallback()
      writes.push(request.method() + ' ' + new URL(request.url()).pathname)
      return route.abort()
    })
    await context.route('**/api/geoip/live', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      lookupRequests++
      const fixtures = [
        () => fixture('first', firstIp),
        () => fixture('same-ip', firstIp),
        () => fixture('changed-ip', secondIp),
        null,
        () => fixture('short-lived', secondIp, 5000),
      ]
      const makeFixture = fixtures[lookupRequests - 1]
      if (!makeFixture) {
        return route.fulfill({ status: 502, json: { detail: simulatedFailure } })
      }
      return route.fulfill({ status: 200, json: makeFixture() })
    })
    await context.route('**/api/verify', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      verifyBodies.push(route.request().postDataJSON())
      return route.fulfill({ status: 201, json: {
        id: 90001,
        created_at: new Date().toISOString(),
        source_label: 'Thiết bị thật (trình duyệt) · ' + liveLabel,
        distance_m: 1500,
        radius_m: 100,
        accuracy_m: 10,
        status: 'Ngoài vùng',
        reason: 'Ca kiểm thử giao diện.',
        geoip_warning: 'GeoIP thực lệch trên 50 km.',
      } })
    })

    const initialStatus = await page.request.get(base + '/api/simulation/status')
    const initialHistory = await page.request.get(base + '/api/results')
    assert(initialStatus.ok() && initialHistory.ok(), 'Isolated test API unavailable')
    assert.equal((await initialStatus.json()).active, false, 'Stop the isolated test session before running')
    const historyBefore = await initialHistory.json()
    await page.goto(base)
    await page.locator('.map-marker.real').waitFor()
    await selectTab(page, 'So sánh')
    const panel = page.locator('section.live-geoip-panel')
    const sourceSelect = page.getByLabel('Chọn nguồn GeoIP để so sánh')
    await sourceSelect.locator('option[value="hanoi-vnpt"]').waitFor({ state: 'attached' })
    assert.equal(lookupRequests, 0, 'Opening the page or comparison must never start a real GeoIP lookup')
    assert.equal(await panel.locator('.live-geoip-result').count(), 0)

    const lookupButton = panel.getByRole('button', { name: 'Tra cứu GeoIP thực tế' })
    const useButton = panel.getByRole('button', { name: 'Dùng GeoIP thực tế để đánh giá' })
    const ipValue = panel.locator('.live-geoip-ip-value')
    const compareSource = page.locator('.comparison-source.geoip')

    await lookupButton.click()
    await ipValue.waitFor()
    assert.equal(lookupRequests, 1)
    assert.equal(await ipValue.textContent(), '198.51.•••.•••')
    assert(!(await panel.textContent()).includes(firstIp), 'Raw public IP must be hidden initially')
    assert.match(await panel.textContent(), /Nhà mạng thử nghiệm/)
    assert.match(await panel.textContent(), /AS64512/)
    await panel.getByRole('button', { name: 'Hiện địa chỉ IP' }).click()
    assert.equal(await ipValue.textContent(), firstIp)
    await panel.getByRole('button', { name: 'Ẩn địa chỉ IP' }).click()
    assert.equal(await ipValue.textContent(), '198.51.•••.•••')

    // Looking up a profile and selecting it for verification are separate actions.
    assert.equal(await sourceSelect.inputValue(), 'none')
    assert.equal(await page.locator('.map-marker.geoip').count(), 0)
    await useButton.click()
    await panel.locator('.live-geoip-selected').waitFor()
    await expectSelectedGeoIP(page, sourceSelect, 'live:first', 'GeoIP thực')
    assert.match(await compareSource.textContent(), /GeoIP thực/)
    assert.equal(await useButton.isDisabled(), true)

    await sourceSelect.selectOption('hanoi-vnpt')
    await expectSelectedGeoIP(page, sourceSelect, 'hanoi-vnpt', 'GeoIP mẫu')
    assert.match(await compareSource.textContent(), /GeoIP mẫu/)
    assert.equal(await panel.locator('.live-geoip-selected').count(), 0)
    assert.equal(lookupRequests, 1)

    await useButton.click()
    await selectTab(page, 'Kiểm thử')
    const verifySource = page.getByLabel('Nguồn GeoIP', { exact: true })
    assert.equal(await verifySource.inputValue(), 'live:first')
    await page.getByRole('button', { name: 'Tâm mẫu TP.HCM' }).click()
    const verification = page.waitForResponse((response) => response.url().endsWith('/api/verify') &&
      response.request().method() === 'POST')
    await page.getByRole('button', { name: 'Chỉ đánh giá vị trí hiện tại' }).click()
    assert.equal((await verification).status(), 201)
    await page.locator('.verification-result').waitFor()
    assert.equal(verifyBodies.length, 1)
    assert.equal(verifyBodies[0].geoip_profile_id, 'live:first')
    assert.deepEqual(verifyBodies[0].device, fakeGps)
    assert(!JSON.stringify(verifyBodies[0]).includes(firstIp), 'Verification must send an opaque profile ID only')

    await selectTab(page, 'So sánh')
    await lookupButton.click()
    await panel.locator('.live-geoip-change').getByText('IP chưa thay đổi', { exact: true }).waitFor()
    assert.equal(await ipValue.textContent(), '198.51.•••.•••')
    await expectSelectedGeoIP(page, sourceSelect, 'live:same-ip', 'GeoIP thực')

    await lookupButton.click()
    await panel.locator('.live-geoip-change').getByText('IP đã thay đổi', { exact: true }).waitFor()
    assert.equal(await ipValue.textContent(), '203.0.•••.•••')
    await expectSelectedGeoIP(page, sourceSelect, 'live:changed-ip', 'GeoIP thực')
    assert(!(await panel.textContent()).includes(firstIp), 'Previous IP must remain hidden')
    assert(!(await panel.textContent()).includes(secondIp), 'New IP must remain hidden')

    await lookupButton.click()
    await panel.getByRole('alert').filter({ hasText: simulatedFailure }).waitFor()
    assert.equal(await ipValue.textContent(), '203.0.•••.•••')
    await expectSelectedGeoIP(page, sourceSelect, 'live:changed-ip', 'GeoIP thực')
    assert.equal(lookupRequests, 4)

    await lookupButton.click()
    await panel.locator('.live-geoip-change').getByText('IP chưa thay đổi', { exact: true }).waitFor()
    await expectSelectedGeoIP(page, sourceSelect, 'live:short-lived', 'GeoIP thực')
    await panel.locator('.live-geoip-expired').waitFor({ timeout: 10000 })
    assert.equal(await useButton.isDisabled(), true)
    await page.locator('.map-marker.geoip').waitFor({ state: 'detached' })
    assert.equal(await sourceSelect.inputValue(), 'live:short-lived')
    assert.match(await sourceSelect.locator('option:checked').textContent(), /đã hết hạn/)

    await selectTab(page, 'Kiểm thử')
    const verifyButton = page.getByRole('button', { name: 'Chỉ đánh giá vị trí hiện tại' })
    if (await verifyButton.isEnabled()) {
      await verifyButton.click()
      await page.locator('.session-footer').getByRole('alert').filter({ hasText: 'GeoIP thực tế đã hết hạn' }).waitFor()
    }
    assert.equal(verifyBodies.length, 1, 'Expired GeoIP must block the verify POST')

    // The existing sample profile remains available after live data expires.
    await selectTab(page, 'So sánh')
    await sourceSelect.selectOption('hanoi-vnpt')
    await expectSelectedGeoIP(page, sourceSelect, 'hanoi-vnpt', 'GeoIP mẫu')
    await page.setViewportSize({ width: 390, height: 844 })
    const cardBounds = await panel.boundingBox()
    assert(cardBounds && cardBounds.width <= 390, 'GeoIP card must fit mobile width')

    assert.equal(lookupRequests, 5)
    assert.equal(directProviderRequests, 0, 'Browser must not request the external GeoIP provider directly')
    assert.deepEqual(writes, [], 'Unexpected mutating API request was blocked')
    const finalResults = await page.request.get(base + '/api/results')
    assert.deepEqual(await finalResults.json(), historyBefore, 'Test must preserve the isolated database')
    assert.deepEqual(pageErrors, [], 'Unexpected browser errors')
    console.log('PASS: live lookup click, masking, selection, sample compatibility, opaque verify ID, IP changes, failures, expiry, responsive layout, no database mutations.')
  } finally {
    await browser.close()
  }
}

run().catch((error) => {
  console.error(error)
  process.exitCode = 1
})