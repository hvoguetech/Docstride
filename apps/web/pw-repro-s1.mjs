import { chromium } from 'playwright';

const TOKEN = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJleHAiOjE3ODkyMTY0MjYsInN1YiI6IjY3MTBkMWE4LTc2NTgtNDViYi05MjVkLTc3NGI5ZDRmNjk1OCIsInR5cGUiOiJhY2Nlc3MifQ.x38aI2epEm0zQiVDzTDQq8siRnwiEYqygQl44l-YNC8';
const SLUG = 'sdasdsa-s-workspace';
const DOC = '5b989829-170e-4964-a06c-6419e56921ac'; // "Start here" — live v3 (reverted to v1)
const URL = `http://localhost:3000/workspaces/${SLUG}/docs/${DOC}`;
const OUT = 'C:/Users/nihal/AppData/Local/Temp/claude/C--Users-nihal-Downloads-Revora-Dev/fb5bdd38-bba9-4a2c-9946-2dc2a7dc8768/scratchpad';
const log = (...a) => console.log(...a);

const browser = await chromium.launch({ headless: true });
const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
await ctx.addCookies([{ name: 'authToken', value: TOKEN, domain: 'localhost', path: '/', httpOnly: true, sameSite: 'Lax' }]);
await ctx.addInitScript((t) => { try { localStorage.setItem('authToken', t); } catch {} }, TOKEN);
const page = await ctx.newPage();
const toasts = [];
// sonner toasts
page.on('console', () => {});
await page.exposeFunction('__noop', () => {});

await page.goto(URL, { waitUntil: 'domcontentloaded', timeout: 45000 });
await page.waitForSelector('.doc-editor', { timeout: 20000 });
await page.waitForTimeout(1500);

const pillText = async () => (await page.locator('button[title="Open a version"], button[title^="Previewing"]').first().textContent().catch(() => '(no pill)'));
log('STEP 0 — initial pill:', JSON.stringify(await pillText()));
await page.screenshot({ path: `${OUT}/s1-0-initial.png` });

// STEP 1: open the version list
await page.locator('button[title="Open a version"], button[title^="Previewing"]').first().click();
await page.waitForTimeout(600);
await page.screenshot({ path: `${OUT}/s1-1-versionlist.png` });
const openBtns = await page.locator('button[title^="Open version"]').count();
log('STEP 1 — version list open; "Open version N" buttons:', openBtns);
const openTitles = await page.locator('button[title^="Open version"]').evaluateAll((els) => els.map((e) => e.getAttribute('title')));
log('   available:', JSON.stringify(openTitles));

// STEP 2: click Open on v1
const v1btn = page.locator('button[title="Open version 1"]');
if (await v1btn.count() === 0) { log('!! No "Open version 1" button — aborting'); await browser.close(); process.exit(1); }
await v1btn.click();
await page.waitForTimeout(1500);
log('STEP 2 — clicked Open v1; pill now:', JSON.stringify(await pillText()));
const banner = await page.locator('text=/Viewing version/').first().textContent().catch(() => '(no banner)');
log('   preview banner:', JSON.stringify(banner));
await page.screenshot({ path: `${OUT}/s1-2-opened-v1.png` });

// capture editor content before edit
const before = await page.locator('.doc-editor').innerText();
log('   editor text length before edit:', before.length);

// STEP 3: edit the editor — type a unique marker at the end
await page.locator('.doc-editor').click();
await page.keyboard.press('Control+End');
const MARK = ' ZZMARKER_' + '78910';
await page.keyboard.type(MARK, { delay: 20 });
await page.waitForTimeout(400);
const after = await page.locator('.doc-editor').innerText();
log('STEP 3 — typed marker; editor len before/after:', before.length, after.length, '| marker present:', after.includes('ZZMARKER_78910'));
await page.screenshot({ path: `${OUT}/s1-3-edited.png` });

// wait for autosave debounce (1200ms) so "Publish" enables via hasUnpublished (or it is enabled via preview)
await page.waitForTimeout(1600);
const publishTop = page.locator('button:has-text("Publish")').first();
log('   top Publish disabled?', await publishTop.isDisabled().catch(() => 'n/a'));

// STEP 4: click Publish -> confirm
await publishTop.click();
await page.waitForTimeout(500);
await page.screenshot({ path: `${OUT}/s1-4-publish-popover.png` });
const confirm = page.locator('button:has-text("Publish v")').first();
const hasConfirm = await confirm.count();
log('STEP 4 — confirm "Publish v.." button present:', hasConfirm);
if (hasConfirm) { await confirm.click(); }
await page.waitForTimeout(2000);

// capture any toast text
const toastText = await page.locator('[data-sonner-toast], li[role="status"], .sonner-toast').allTextContents().catch(() => []);
log('STEP 5 — toast(s):', JSON.stringify(toastText));
log('   pill after publish:', JSON.stringify(await pillText()));
const bannerAfter = await page.locator('text=/Viewing version/').count();
log('   preview banner still present?', bannerAfter > 0);
const editorAfter = await page.locator('.doc-editor').innerText();
log('   marker still in editor after publish?', editorAfter.includes('ZZMARKER_78910'));
await page.screenshot({ path: `${OUT}/s1-5-after-publish.png` });

await browser.close();
log('DONE');
