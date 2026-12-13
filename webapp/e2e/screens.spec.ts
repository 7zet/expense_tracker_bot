/** Har bir ekran yorug' va qorong'i mavzuda ochiladi; rasmlar test-results/ekranlar ga yoziladi. */
import { expect, openIn, test } from './telegram'

const SCREENS: [string, string, string][] = [
  ['bugun', '/', "S'yomkalar|Deadline'lar"], ['loyihalar', '/projects', 'Dr Avis: dekabr Reels'], ['doska', '/projects?view=board', 'Montajda'],
  ['moliya', '/finance', 'Kirim'], ['qarzlar', '/finance?tab=debts', 'Eslatma xabari'], ['kalendar', '/calendar', 'Deadline'],
  ['hafta', '/calendar?tab=week', 'bugun'], ['vazifalar', '/calendar?tab=tasks', 'Portfolioni yangilash'], ['koproq', '/more', 'Sozlamalar'],
  ['mijozlar', '/clients', 'Nodira opa'], ['mijoz', '/clients/1', "Jami to'lagan"], ['loyiha', '/projects/12', 'Aziz aka'],
  ['texnika', '/equipment', 'Sony FX30'], ['checklist', '/equipment?tab=checklist', 'Tayyorgarlik'], ['fayllar', '/files', 'Samsung T7'],
  ['shablonlar', '/templates', 'Tasdiq'], ['hisobot', '/reports', 'Harajat toifalari'], ['sozlamalar', '/settings', 'Vaqt zonasi'],
  ['yangi-loyiha', '/projects/new', 'Mijoz'], ['harajat', '/finance/expense/new', 'Kategoriya'],
]

for (const dark of [false, true])
  for (const [name, path, text] of SCREENS)
    test(`${name} ${dark ? "qorong'i" : "yorug'"}`, async ({ page }) => {
      await openIn(page, path, { dark })
      await expect(page.locator('main').getByText(new RegExp(text)).first()).toBeVisible()
      await page.waitForLoadState('networkidle')
      await expect(page.getByRole('alert')).toHaveCount(0)
      await page.screenshot({ path: `test-results/ekranlar/${name}${dark ? '-qorongi' : ''}.png` })
    })
