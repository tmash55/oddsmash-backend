/*
  Quick local runner:
  - Set DRAFT_URL or DRAFT_ID and optional EMAIL/PASSWORD below
  - Run: node nfl/pipedream/Sleeper/local_sleeper.js
*/

const fs = require('fs');
const puppeteer = require('puppeteer');

// ======= CONFIG =======
const DRAFT_URL = 'https://sleeper.com/draft/nfl/1259539187615408128?ftue=commish';
const DRAFT_ID = '';
const EMAIL = 'tyler.maschoff@gmail.com';
const PASSWORD = 'Twolvessaints55!';
const HEADLESS = true;
const SCREENSHOT_PATH = 'local_sleeper.png';
const JSON_OUT = 'local_sleeper_players.json';
const CSV_OUT = 'local_sleeper_players.csv';
// =======================

function extractDraftId(urlOrId) {
  if (!urlOrId) return null;
  const input = String(urlOrId).trim();
  if (/^\d{6,}$/.test(input)) return input;
  try {
    const u = new URL(input);
    const path = u.pathname || '';
    let m = path.match(/(\d{6,})/);
    if (m) return m[1];
    m = path.match(/draft\/(?:[a-z]+\/)?([A-Za-z0-9]+)/i);
    if (m) return m[1];
  } catch {}
  const m2 = input.match(/(\d{6,})/);
  return m2 ? m2[1] : null;
}

const delay = (ms) => new Promise((r) => setTimeout(r, ms));

async function clickLoginDirect(page) {
  // Navigate directly to login page to avoid brittle button lookups
  await page.goto('https://sleeper.com/login', { waitUntil: 'domcontentloaded', timeout: 120000 });
  await delay(800);
  // Try to accept cookies on login page too
  try {
    const accept = await page.$('#onetrust-accept-btn-handler');
    if (accept) { await accept.click(); await delay(500); }
  } catch {}
}

async function performLogin(page, email, password) {
  if (!email || !password) return false;
  try {
    await clickLoginDirect(page);
    // Step 1: email entry
    await page.waitForSelector('input[type="email"], input[name="email"], input[autocomplete="username"]', { timeout: 20000 });
    const emailSel = await page.$('input[type="email"], input[name="email"], input[autocomplete="username"]');
    await emailSel.click({ clickCount: 3 });
    await emailSel.type(email, { delay: 15 });

    // Click Continue
    let continueBtn = await page.$('button[type="submit"]');
    if (!continueBtn) {
      const btns = await page.$$('button');
      for (const b of btns) {
        const txt = (await b.evaluate(el => (el.textContent || '').trim())).toUpperCase();
        if (/CONTINUE/.test(txt)) { continueBtn = b; break; }
      }
    }
    if (continueBtn) {
      try { await continueBtn.click({ delay: 20 }); } catch {}
    }
    await delay(800);

    // Step 2: password entry
    await page.waitForSelector('input[type="password"], input[name="password"], input[autocomplete="current-password"]', { timeout: 20000 });
    const passSel = await page.$('input[type="password"], input[name="password"], input[autocomplete="current-password"]');
    await passSel.type(password, { delay: 15 });

    // Click Login/Sign In
    let submit = await page.$('button[type="submit"]');
    if (!submit) {
      const btns2 = await page.$$('button');
      for (const b of btns2) {
        const txt = (await b.evaluate(el => (el.textContent || '').trim())).toUpperCase();
        if (/(LOG\s*IN|SIGN\s*IN)/.test(txt)) { submit = b; break; }
      }
    }
    if (submit) {
      try { await submit.click({ delay: 20 }); } catch {}
    }

    // Wait for avatar or redirect indicates login
    try {
      await page.waitForFunction(
        () => !!document.querySelector('img[alt*="avatar" i], [data-testid*="avatar" i]') || /sleeper\.com\/$/i.test(location.href),
        { timeout: 20000 },
      );
      console.log('✅ Logged in');
      return true;
    } catch {
      console.log('⚠️ Login not confirmed');
    }
  } catch (e) {
    console.log('⚠️ Login flow error:', e?.message || e);
  }
  return false;
}

async function scrollUntilStable(page, rowSelector, containerSelectors) {
  const count = await page.evaluate(async (sel, containers) => {
    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
    const cands = [
      ...containers.map(s => document.querySelector(s)).filter(Boolean),
      document.scrollingElement || document.documentElement,
    ];
    const container = cands[0];
    let last = -1;
    let stable = 0;
    for (let i = 0; i < 60; i++) {
      container.scrollTo({ top: container.scrollHeight, behavior: 'auto' });
      await sleep(600);
      const rows = document.querySelectorAll(sel).length;
      if (rows === last) {
        stable += 1;
        if (stable >= 3) break;
      } else {
        stable = 0;
      }
      last = rows;
    }
    return document.querySelectorAll(sel).length;
  }, rowSelector, containerSelectors);
  return count;
}

async function main() {
  const draftId = extractDraftId(DRAFT_ID || DRAFT_URL);
  if (!draftId) {
    console.error('❌ Provide a valid DRAFT_URL or DRAFT_ID at the top of this file.');
    process.exit(1);
  }

  const browser = await puppeteer.launch({ headless: HEADLESS, defaultViewport: { width: 1366, height: 900 } });
  const page = await browser.newPage();
  await page.setUserAgent('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36');

  // Go home and try login (optional)
  await page.goto('https://sleeper.com/', { waitUntil: 'domcontentloaded', timeout: 120000 });
  await delay(800);
  if (EMAIL && PASSWORD) {
    await performLogin(page, EMAIL, PASSWORD);
  } else {
    console.log('ℹ️ Skipping login (no EMAIL/PASSWORD set)');
  }

  // Open draft room
  const routes = [
    `https://sleeper.com/draft/nfl/${draftId}`,
    `https://sleeper.com/draft/nfl/mock/${draftId}`,
    `https://sleeper.com/mock/draft/${draftId}`,
    `https://sleeper.com/mock/nfl/draft/${draftId}`,
  ];
  let openUrl = null;
  for (const url of routes) {
    try {
      console.log('🧭 Opening draft room:', url);
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
      await delay(1000);
      openUrl = url;
      break;
    } catch {}
  }
  if (!openUrl) {
    console.error('❌ Could not open draft room.');
    await browser.close();
    process.exit(1);
  }

  // Accept cookies
  try {
    const accept = await page.$('#onetrust-accept-btn-handler');
    if (accept) { await accept.click(); await delay(500); }
  } catch {}

  // Join draft if available (robust selectors, coordinate fallback)
  try {
    let clicked = false;
    const tryClick = async (handle) => {
      if (!handle) return false;
      try {
        await handle.evaluate((el) => el.scrollIntoView({ block: 'center', inline: 'center' }));
      } catch {}
      try {
        await handle.click({ delay: 20 });
        return true;
      } catch {}
      // Fallback: click by coordinates
      try {
        const box = await handle.boundingBox();
        if (box) {
          await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
          await page.mouse.down();
          await page.mouse.up();
          return true;
        }
      } catch {}
      return false;
    };

    // 1) Common CSS candidates
    const cssCandidates = [
      'button[data-testid="join-draft"]',
      'div.form-elements.button > button',
      'div.action-buttons button',
      'button.join-draft',
    ];
    for (const sel of cssCandidates) {
      const h = await page.$(sel);
      if (await tryClick(h)) { clicked = true; break; }
    }

    // 2) Any button with matching innerText
    if (!clicked) {
      const btns = await page.$$('button');
      for (const btn of btns) {
        const txt = (await btn.evaluate(el => (el.textContent || '').trim())).toUpperCase();
        if (/JOIN\s+DRAFT/.test(txt)) {
          if (await tryClick(btn)) { clicked = true; break; }
        }
      }
    }

    if (clicked) {
      await delay(1500);
      console.log('🟢 Clicked Join Draft');
    } else {
      console.log('⚠️ Join Draft button not found');
    }
  } catch (e) {
    console.log('⚠️ Error clicking Join Draft:', e?.message || e);
  }

  // If we still appear unauthenticated, prompt to try with credentials
  try {
    const unauth = await page.$('.draftboard-page-unauth');
    if (unauth) {
      console.log('⚠️ Page indicates unauth state after Join. If button does nothing, try setting EMAIL/PASSWORD or run headful to inspect.');
    }
  } catch {}

  // Wait for player rows using several fallbacks
  const rowSelectors = [
    'div.PlayerGrid__Player-sc-1f5gwyh-1',
    '[data-testid="player-row"]',
    '[class*="PlayerGrid__Player"]',
    'div.player-grid div.player-row',
  ];
  let rowSelector = null;
  for (const sel of rowSelectors) {
    try {
      await page.waitForSelector(sel, { timeout: 15000 });
      rowSelector = sel;
      break;
    } catch {}
  }
  if (!rowSelector) {
    console.error('❌ Player grid not found');
    await page.screenshot({ path: SCREENSHOT_PATH, fullPage: true });
    await browser.close();
    process.exit(1);
  }

  // Scroll to load
  const containers = [
    '[data-testid="player-list"]',
    '[class*="player-list" i]',
    '[class*="PlayerGrid" i]',
  ];
  const visible = await scrollUntilStable(page, rowSelector, containers);
  console.log('📜 Visible player rows after scroll:', visible);

  // Extract players
  const players = await page.$$eval(rowSelector, (nodes) => {
    const getText = (el, sels) => {
      for (const s of sels) {
        const n = el.querySelector(s);
        if (n && n.textContent) return n.textContent.trim();
      }
      return '';
    };
    return nodes
      .map((node) => {
        const name = getText(node, ['div.player-name', '[data-testid="player-name"]', '[class*="player-name" i]']);
        const position = getText(node, ['div.player-position', '[data-testid="player-position"]', '[class*="player-position" i]']);
        const team = getText(node, ['div.player-team', '[data-testid="player-team"]', '[class*="player-team" i]']);
        return { Name: name, Position: position, Team: team };
      })
      .filter((p) => p.Name);
  });

  await page.screenshot({ path: SCREENSHOT_PATH, fullPage: true });
  await browser.close();

  console.log(`✅ Extracted ${players.length} players from ${openUrl}`);
  console.log('Sample:', players.slice(0, 10));
  try {
    fs.writeFileSync(JSON_OUT, JSON.stringify(players, null, 2), 'utf-8');
    console.log('💾 Saved JSON to', JSON_OUT);
  } catch (e) {
    console.warn('⚠️ Could not save JSON:', e?.message || e);
  }

  // Also write CSV (Name, Position, Team)
  try {
    const header = 'Name,Position,Team\n';
    const lines = players.map(p => `${JSON.stringify(p.Name)},${JSON.stringify(p.Position)},${JSON.stringify(p.Team)}`).join('\n');
    fs.writeFileSync(CSV_OUT, header + lines + '\n', 'utf-8');
    console.log('💾 Saved CSV to', CSV_OUT);
  } catch (e) {
    console.warn('⚠️ Could not save CSV:', e?.message || e);
  }
}

main().catch((e) => {
  console.error('Fatal error:', e);
  process.exit(1);
});


