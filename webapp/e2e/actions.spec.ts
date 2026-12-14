import { buttonState, expect, initData, openIn, press, test } from './telegram'

const field = (name: string) => `#field-${name}`

test('harajat: ikki marta bosilsa ham bitta yozuv', async ({ page }) => {
  const sent: string[] = []
  page.on('request', (request) => request.method() === 'POST' && request.url().endsWith('/expenses') && sent.push(request.url()))
  await openIn(page, '/finance')
  await page.getByRole('button', { name: "Qo'shish" }).click()
  await page.getByRole('dialog').getByText('Chiqim').click()
  await expect.poll(() => buttonState(page, 'MainButton')).toEqual({ text: "Qo'shish", visible: true })
  await press(page, 'MainButton')
  await expect(page.getByText("To'ldirish kerak").first()).toBeVisible()
  await page.locator(field('amount')).fill('1234000')
  await expect(page.locator(field('amount'))).toHaveValue(/^1\s234\s000$/)
  await page.locator(field('category')).selectOption('transport')
  await page.locator(field('description')).fill('E2E sinov')
  await press(page, 'MainButton')
  await press(page, 'MainButton')
  await expect(page.getByText('E2E sinov')).toHaveCount(1)
  expect(sent).toHaveLength(1)
  expect((await buttonState(page, 'MainButton')).visible).toBe(false)

  // tahrirlash va o'chirish
  await page.getByText('E2E sinov').click()
  await page.locator(field('amount')).fill('50000')
  await press(page, 'MainButton')
  await expect(page.getByRole('link', { name: /E2E sinov/ })).toContainText(/50\s000/)
  await page.getByText('E2E sinov').click()
  await page.getByRole('button', { name: "O'chirish" }).click()
  await expect(page.getByRole('heading', { name: 'Moliya' })).toBeVisible()
  await expect(page.getByText('E2E sinov')).toHaveCount(0)
})

test('aloqa uzilib qayta yuborilsa, ikkinchi yozuv paydo bo‘lmaydi', { tag: '@errors' }, async ({ page }) => {
  await openIn(page, '/tasks/new')
  await page.locator(field('title')).fill('Uzilgan vazifa')
  // Server yozadi, lekin javobi telefonga yetib kelmaydi
  await page.route('**/api/tasks', async (route) => { await route.fetch(); await route.abort() }, { times: 1 })
  await press(page, 'MainButton')
  await expect(page.getByText("Internetga ulanib bo'lmadi")).toBeVisible()
  await expect(page.locator(field('title'))).toHaveValue('Uzilgan vazifa')
  await press(page, 'MainButton')
  await expect(page.getByRole('link', { name: 'Uzilgan vazifa' })).toHaveCount(1)
})

test("o'xshash mijoz: mavjudini tanlash", { tag: '@errors' }, async ({ page }) => {
  await openIn(page, '/projects/new')
  await page.locator(field('client_name')).fill('Shirin')
  await page.locator(field('type')).selectOption("to'y")
  await page.locator(field('title')).fill('E2E loyiha')
  await page.locator(field('price')).fill('4000000')
  await press(page, 'MainButton')
  await page.getByRole('dialog').getByText('Shirin Bakery').click()
  await expect(page.getByRole('heading', { name: 'Loyihalar' })).toBeVisible()
  await page.getByRole('link', { name: /E2E loyiha/ }).click()
  await expect(page.getByRole('heading', { name: 'E2E loyiha' })).toBeVisible()
  await expect(page.getByRole('link', { name: /Shirin Bakery/ })).toHaveCount(1)

  // loyihaga to'lov: narxdan ortig'i ogohlantiradi
  await page.getByRole('tab', { name: 'Pul' }).click()
  await page.getByRole('link', { name: "+ Qo'shish" }).first().click()
  await page.locator(field('amount')).fill('5000000')
  await press(page, 'MainButton')
  await expect(page.getByText(/Narxdan ortiq to'landi: 1\s000\s000/)).toBeVisible()

  // loyihani o'chirsa, uning sahifasiga emas, ro'yxatga qaytadi
  await page.getByRole('link', { name: 'Tahrirlash' }).click()
  await page.getByRole('button', { name: "O'chirish" }).click()
  await expect(page.getByRole('heading', { name: 'Loyihalar' })).toBeVisible()
  expect(await page.evaluate(() => (window as any).asked)).toContain("to'lov")
  await expect(page.getByText('E2E loyiha')).toHaveCount(0)
})

test('boshqa joyda o‘zgargan yozuv ustidan yozilmaydi', { tag: '@errors' }, async ({ page, request }) => {
  await openIn(page, '/clients/2/edit')
  await expect(page.locator(field('name'))).not.toHaveValue('')
  const { token } = await (await request.post('/api/auth/telegram', { data: { init_data: initData(1) } })).json()
  const reply = await request.patch('/api/clients/2', { headers: { Authorization: `Bearer ${token}` }, data: { notes: 'botdan yozildi' } })
  expect(reply.ok()).toBe(true)
  await page.locator(field('notes')).fill('ilovadan')
  await press(page, 'MainButton')
  await expect(page.locator(field('notes'))).toHaveValue('botdan yozildi')
})

test('doskada surish va tugma bilan ko‘chirish', async ({ page }) => {
  await openIn(page, '/projects?view=board')
  const card = page.locator('[data-project="17"]')
  await card.scrollIntoViewIfNeeded()
  const from = (await card.boundingBox())!
  const target = (await page.getByRole('region', { name: "s'yomka kutilmoqda" }).boundingBox())!
  await page.mouse.move(from.x + 40, from.y + 20)
  await page.mouse.down()
  await page.mouse.move(from.x + 80, from.y + 30, { steps: 5 })
  await page.mouse.move(target.x + 40, target.y + 60, { steps: 10 })
  await page.mouse.up()
  await expect(page.getByRole('region', { name: "s'yomka kutilmoqda" }).locator('[data-project="17"]')).toBeVisible()
  await expect(card).toHaveCount(1)
  await card.getByRole('button', { name: /Ko'chirish/ }).click()
  await page.getByRole('dialog').getByText('Yangi', { exact: true }).click()
  await expect(page.getByRole('region', { name: 'yangi' }).locator('[data-project="17"]')).toBeVisible()
  await page.reload()
  await expect(page.getByRole('region', { name: 'yangi' }).locator('[data-project="17"]')).toBeVisible()
})

test('vazifa belgilanadi, orqaga tugmasi, sozlama saqlanadi', async ({ page }) => {
  await openIn(page, '/calendar?tab=tasks')
  await page.getByRole('checkbox', { name: 'Musiqa tanlash' }).click()
  await expect(page.getByText('Musiqa tanlash')).toHaveCount(0)
  expect((await buttonState(page, 'BackButton')).visible).toBe(false)
  await page.getByRole('link', { name: "Ko'proq" }).click()
  await page.getByRole('link', { name: 'Sozlamalar' }).click()
  await expect.poll(async () => (await buttonState(page, 'BackButton')).visible).toBe(true)
  await page.locator(field('brief_time')).fill('07:30')
  await press(page, 'MainButton')
  await expect(page.getByText('Saqlandi')).toBeVisible()
  await press(page, 'BackButton')
  await expect(page.getByRole('heading', { name: "Ko'proq" })).toBeVisible()
})

test("o'chirilgan bo'lim ilovadan yashirinadi va qayta yoqiladi", async ({ page }) => {
  await openIn(page, '/settings', { user: 2 })
  await page.getByRole('checkbox', { name: 'Texnika' }).uncheck()
  await page.getByRole('checkbox', { name: 'Pul va hisobotlar' }).uncheck()
  await page.locator(field('language')).selectOption('ru')
  await page.screenshot({ path: 'test-results/ekranlar/bolimlar.png', fullPage: true })
  await press(page, 'MainButton')
  await expect(page.getByText('Saqlandi')).toBeVisible()
  await page.goto('/more')
  await expect(page.getByRole('link', { name: 'Fayllar' })).toBeVisible()
  for (const name of ['Texnika', 'Hisobotlar', 'Moliya']) await expect(page.getByRole('link', { name })).toHaveCount(0)
  await page.goto('/finance?tab=debts') // eski xabardagi tugma
  await expect(page.getByText("Bu bo'lim o'chirilgan")).toBeVisible()
  await page.getByRole('button', { name: 'Sozlamalarni ochish' }).click()
  await expect(page.locator(field('language'))).toHaveValue('ru')
  await page.getByRole('checkbox', { name: 'Pul va hisobotlar' }).check()
  await press(page, 'MainButton')
  await expect(page.getByText('Saqlandi')).toBeVisible()
  await page.goto('/finance')
  await expect(page.getByText('Kirim').first()).toBeVisible()
})

test('qarz eslatmasi, shablon va eksport', async ({ page }) => {
  await openIn(page, '/finance?tab=debts')
  await page.getByRole('button', { name: 'Eslatma xabari' }).first().click()
  await page.getByRole('button', { name: 'Botga yuborish' }).click()
  await expect(page.getByText('Bot chatiga yuborildi')).toBeVisible()
  await page.goto('/templates')
  await page.getByRole('button', { name: "To'ldirib nusxalash" }).last().click()
  await page.getByRole('dialog').getByRole('combobox').selectOption({ label: "Aziz akaning to'yi" })
  await expect(page.getByRole('dialog')).toContainText('Assalomu alaykum, Aziz aka!')
  await page.goto('/reports')
  await page.getByRole('button', { name: "Jadval ko'rinishi" }).click()
  await expect(page.getByRole('table')).toBeVisible()
  await page.getByRole('button', { name: 'Excel' }).click()
  await expect(page.getByText('Bot chatiga yuborildi')).toBeVisible()
})

test('havola to‘g‘ri ekranni ochadi', async ({ page }) => {
  await openIn(page, '/', { start: 'project_12' })
  await expect(page.getByRole('heading', { name: "Aziz akaning to'yi" })).toBeVisible()
  await press(page, 'BackButton')
  await expect(page.getByRole('heading', { name: 'Loyihalar' })).toBeVisible()
})

test('boshqa foydalanuvchi begona yozuvni ko‘rmaydi', { tag: '@errors' }, async ({ page }) => {
  await openIn(page, '/projects/12', { user: 2 })
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByText('Aziz')).toHaveCount(0)
  await page.getByRole('link', { name: 'Bugun' }).click()
  await expect(page.getByText("Bugun rejada hech narsa yo'q")).toBeVisible()
})

for (const [name, data] of [['ruxsatsiz odam', initData(99)], ['soxta imzo', initData(1, 'boshqa:token')]])
  test(`${name} kira olmaydi`, { tag: '@errors' }, async ({ page }) => {
    await openIn(page, '/', { data })
    await expect(page.getByRole('heading', { name: "Kirib bo'lmadi" })).toBeVisible()
    await expect(page.getByRole('navigation')).toHaveCount(0)
  })

test('Telegram tashqarisida faqat yo‘l-yo‘riq', async ({ page }) => {
  await openIn(page, '/', { data: '' })
  await expect(page.getByText('Ilova Telegram ichida ishlaydi')).toBeVisible()
})
