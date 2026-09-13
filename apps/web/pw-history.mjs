import { chromium } from 'playwright';
const TOKEN = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJleHAiOjE3ODkyMTY0MjYsInN1YiI6IjY3MTBkMWE4LTc2NTgtNDViYi05MjVkLTc3NGI5ZDRmNjk1OCIsInR5cGUiOiJhY2Nlc3MifQ.x38aI2epEm0zQiVDzTDQq8siRnwiEYqygQl44l-YNC8';
const SLUG = 'sdasdsa-s-workspace';
const DOC = '0f847dff-d315-4b96-bbaf-53c48ce15bc9'; // Writing with the AI assistant (rich history v1..v11)
const URL = `http://localhost:3000/workspaces/${SLUG}/docs/${DOC}`;
const OUT = 'C:/Users/nihal/AppData/Local/Temp/claude/C--Users-nihal-Downloads-Revora-Dev/fb5bdd38-bba9-4a2c-9946-2dc2a7dc8768/scratchpad';
const log = (...a) => console.log(...a);

const browser = await chromium.launch({ headless: true });
const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
await ctx.addCookies([{ name: 'authToken', value: TOKEN, domain: 'localhost', path: '/', httpOnly: true, sameSite: 'Lax' }]);
await ctx.addInitScript((t) => { try { localStorage.setItem('authToken', t); } catch {} }, TOKEN);
const page = await ctx.newPage();
await page.goto(URL, { waitUntil: 'domcontentloaded', timeout: 45000 });
await page.waitForSelector('.doc-editor', { timeout: 20000 });
await page.waitForTimeout(1500);

// open History
await page.locator('button:has-text("History")').first().click();
await page.waitForTimeout(1200);
await page.screenshot({ path: `${OUT}/hist-1-open.png` });

// The popover auto-opens to the current version's detail. Dump its text.
const popover = page.locator('[role="dialog"], [data-radix-popper-content-wrapper]').last();
const detailText = await popover.innerText().catch(() => '(no popover text)');
log('=== HISTORY DETAIL (auto-opened, current version) ===');
log(detailText.slice(0, 1200));

// Click "All versions" back link if present
const allVersions = page.locator('button:has-text("All versions")');
if (await allVersions.count()) {
  await allVersions.first().click();
  await page.waitForTimeout(600);
  const listText = await popover.innerText().catch(() => '');
  log('\n=== ALL VERSIONS LIST ===');
  log(listText.slice(0, 1500));
  await page.screenshot({ path: `${OUT}/hist-2-list.png` });

  // Click each version row and capture the diff summary (vs vN, +/-, and whether "No text changes")
  const rows = page.locator('ul li button').filter({ hasText: /v?\d|Updated|Getting|Edited|Reverted/ });
  const n = await rows.count();
  log(`\nrows found: ${n}`);
  for (let i = 0; i < Math.min(n, 12); i++) {
    const r = page.locator('ul li').nth(i).locator('button').first();
    const label = (await r.textContent().catch(() => '')).replace(/\s+/g, ' ').trim().slice(0, 50);
    await r.click().catch(() => {});
    await page.waitForTimeout(700);
    const txt = await popover.innerText().catch(() => '');
    // extract the "vs vN" + counts + first diff lines
    const vsMatch = txt.match(/vs v\d+|first version/);
    const noChange = /No text changes/.test(txt);
    const counts = (txt.match(/[+−-]\d+/g) || []).slice(0, 4).join(' ');
    log(`  [row ${i}] "${label}" -> ${vsMatch ? vsMatch[0] : '?'} | counts:${counts || '-'} | noChange:${noChange}`);
    // back to list
    const back = page.locator('button:has-text("All versions")');
    if (await back.count()) { await back.first().click(); await page.waitForTimeout(400); }
  }
}
await browser.close();
log('DONE');
