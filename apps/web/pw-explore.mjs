import { chromium } from 'playwright';

const TOKEN = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ 9.eyJleHAiOjE3ODkyMTY0MjYsInN1YiI6IjY3MTBkMWE4LTc2NTgtNDViYi05MjVkLTc3NGI5ZDRmNjk1OCIsInR5cGUiOiJhY2Nlc3MifQ.x38aI2epEm0zQiVDzTDQq8siRnwiEYqygQl44l-YNC8'.replace(/\s+/g,'');
const SLUG = 'sdasdsa-s-workspace';
const DOC = '0f847dff-d315-4b96-bbaf-53c48ce15bc9';
const URL = `http://localhost:3000/workspaces/${SLUG}/docs/${DOC}`;
const OUT = 'C:/Users/nihal/AppData/Local/Temp/claude/C--Users-nihal-Downloads-Revora-Dev/fb5bdd38-bba9-4a2c-9946-2dc2a7dc8768/scratchpad';

const browser = await chromium.launch({ headless: true });
const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
await ctx.addCookies([{ name: 'authToken', value: TOKEN, domain: 'localhost', path: '/', httpOnly: true, sameSite: 'Lax' }]);
await ctx.addInitScript((t) => { try { localStorage.setItem('authToken', t); } catch {} }, TOKEN);
const page = await ctx.newPage();
const errs = [];
page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') errs.push(`[${m.type()}] ${m.text()}`); });
page.on('pageerror', (e) => errs.push(`[pageerror] ${e.message}`));

await page.goto(URL, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch((e) => console.log('goto:', e.message));
await page.waitForTimeout(3500);
console.log('FINAL URL:', page.url());
console.log('TITLE:', await page.title());
const editorCount = await page.locator('.doc-editor').count();
console.log('editor(.doc-editor) count:', editorCount);
const bodyText = (await page.locator('body').innerText().catch(() => '')).slice(0, 300);
console.log('BODY (first 300):', JSON.stringify(bodyText));
await page.screenshot({ path: `${OUT}/explore-1.png`, fullPage: false });
console.log('--- console errors/warnings ---');
console.log(errs.slice(0, 30).join('\n') || '(none)');
await browser.close();
