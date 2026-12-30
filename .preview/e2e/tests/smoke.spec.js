// The critical path on the demo data from backend/app/preview/seed.py: sign in, see the planned
// week, add a menu item and find it again. The data persists between runs, so tests only read the
// seeded fixtures and create uniquely named items; they never count rows.
import { test, expect } from '@playwright/test'

// Keep in step with DEMO_USERNAME / DEMO_PASSWORD / DEMO_CALENDAR in backend/app/preview/seed.py
const DEMO_USERNAME = 'demo'
const DEMO_PASSWORD = 'mealplanner-demo'
const DEMO_CALENDAR = 'Demo week'

async function signIn(page) {
  await page.goto('/login')
  await page.getByRole('textbox', { name: 'Username' }).fill(DEMO_USERNAME)
  await page.getByRole('textbox', { name: 'Password' }).fill(DEMO_PASSWORD)
  await page.getByRole('button', { name: 'Sign In' }).click()
  // A fresh browser has not seen the tutorial, so the dashboard always opens it
  const tutorial = page.getByRole('dialog', { name: 'Getting Started' })
  await expect(tutorial).toBeVisible()
  await tutorial.getByRole('button', { name: 'Skip Tutorial' }).click()
  await expect(tutorial).toBeHidden()
}

test('the app loads and asks to sign in', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveURL(/\/login$/)
  await expect(page.getByRole('heading', { name: 'Sign In' })).toBeVisible()
})

test('a wrong password does not sign in', async ({ page }) => {
  await page.goto('/login')
  await page.getByRole('textbox', { name: 'Username' }).fill(DEMO_USERNAME)
  await page.getByRole('textbox', { name: 'Password' }).fill('not-the-password')
  const refused = page.waitForResponse(
    (r) => r.url().endsWith('/api/v1/auth/login') && r.status() === 401
  )
  await page.getByRole('button', { name: 'Sign In' }).click()
  await refused
  // (The app reloads /login on a 401, so the error message is not shown: a known bug.)
  await expect(page.getByRole('heading', { name: 'Sign In' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeHidden()
})

test('the demo user signs in and sees the dashboard', async ({ page }) => {
  await signIn(page)
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByText('demo@example.com • Admin')).toBeVisible()
})

test('the seeded calendar opens', async ({ page }) => {
  await signIn(page)
  await page.getByRole('link', { name: 'Calendar', exact: true }).click()
  await expect(page.getByRole('heading', { name: DEMO_CALENDAR })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'dinner', exact: true })).toBeVisible()
})

test('a new menu item can be added and found', async ({ page }) => {
  const title = `E2E stew ${Date.now()}-${Math.floor(Math.random() * 1e6)}`
  await signIn(page)
  await page.getByRole('link', { name: 'Menu Items' }).click()
  await expect(page.getByRole('heading', { name: 'Menu Items' })).toBeVisible()

  await page.getByRole('button', { name: 'Add Menu Item' }).click()
  const form = page.getByRole('dialog', { name: 'Create Menu Item' })
  await form.getByRole('textbox', { name: 'Menu Item Title' }).fill(title)
  await form.getByRole('button', { name: 'Create' }).click()
  await expect(form).toBeHidden()

  await page.getByRole('textbox', { name: 'Search menu items...' }).fill(title)
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page.getByText(title, { exact: true })).toBeVisible()
})
