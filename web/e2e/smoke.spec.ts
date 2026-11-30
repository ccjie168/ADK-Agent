import { expect, test, type Page } from "@playwright/test";

async function login(page: Page) {
  await page.goto("/");
  await page.getByLabel("Bearer token").fill("demo-token");
  await page.getByRole("button", { name: "使用 token 登录" }).click();
  await expect(page.getByRole("heading", { name: "总览" })).toBeVisible();
}

test.describe("console smoke", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("总览渲染指标卡", async ({ page }) => {
    await expect(page.getByRole("heading", { name: "总览" })).toBeVisible();
    await expect(page.locator(".stat-card").first()).toBeVisible();
  });

  test("审批页渲染", async ({ page }) => {
    await page.goto("/#/approvals");
    await expect(page.getByRole("heading", { name: "审批" })).toBeVisible();
  });

  test("场景页渲染", async ({ page }) => {
    await page.goto("/#/scenarios");
    await expect(page.getByRole("heading", { name: "场景" })).toBeVisible();
  });

  test("设置页与主题切换", async ({ page }) => {
    await page.goto("/#/settings");
    await expect(page.getByRole("heading", { name: "设置" })).toBeVisible();
    await page.getByRole("button", { name: "深色", exact: true }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  });
});

test.describe("mobile", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("390 宽度显示底部导航且无横向溢出", async ({ page }) => {
    await login(page);
    await expect(page.locator(".bottom-nav")).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  });
});
