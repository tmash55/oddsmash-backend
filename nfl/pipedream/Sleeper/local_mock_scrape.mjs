import puppeteer from 'puppeteer';

// Simple CLI args parser
function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    const next = argv[i + 1];
    if (a.startsWith('--')) {
      const key = a.replace(/^--/, '');
      if (next && !next.startsWith('--')) {
        args[key] = next;
        i++;
      } else {
        args[key] = true;
      }
    }
  }
  return args;
}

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

function delay(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function scrollUntilStable(page, rowSelector, containerSelectors) {
  const scrolledCount = await page.evaluate(
    async (sel, containerSelList) => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const containers = [
        ...containerSelList
          .map((s) => document.querySelector(s))
          .filter(Boolean),
        document.scrollingElement || document.documentElement,
      ];
      const container = containers[0];
      let last = -1;
      let sameCount = 0;
      for (let i = 0; i < 60; i++) {
        container.scrollTo({ top: container.scrollHeight, behavior: 'auto' });
        await sleep(600);
        const rows = Array.from(document.querySelectorAll(sel));
        if (rows.length === last) {
          sameCount += 1;
          if (sameCount >= 3) break;
        } else {
          sameCount = 0;
        }
        last = rows.length;
      }
      return Array.from(document.querySelectorAll(sel)).length;
    },
    rowSelector,
    containerSelectors,
  );
  return scrolledCount;
}

async function run() {
  const args = parseArgs(process.argv);
  const {
    draftUrl,
    draftId: draftIdArg,
    email,
    password,
    headless = 'true',
    screenshot = 'sleeper_mock_players.png',
    out = '',
  } = args;

  const draftId = extractDraftId(draftIdArg || draftUrl);
  if (!draftId) {
    console.error('Error: Provide --draftUrl or --draftId');
    process.exit(1);
  }

  const browser = await puppeteer.launch({
    headless: headless === 'true' || headless === true,
    defaultViewport: { width: 1366, height: 900 },
  });
  const page = await browser.newPage();

  // Set UA
  await page.setUserAgent(
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
  );

  // Open home and login (best-effort)
  console.log('Opening Sleeper...');
  await page.goto('https://sleeper.com/', { waitUntil: 'domcontentloaded', timeout: 120000 });
  await delay(1000);

  try {
    if (email && password) {
      const loginSelectors = [
        'a[href="/login"]',
        'a[href="https://sleeper.com/login"]',
        'button:has-text("Log In")',
        'button:has-text("Sign In")',
      ];
      let clicked = false;
      for (const sel of loginSelectors) {
        const el = await page.$(sel);
        if (el) {
          await el.click();
          clicked = true;
          break;
        }
      }
      if (!clicked) {
        await page.evaluate(() => {
          const link = Array.from(document.querySelectorAll('a')).find(
            (a) => /login/i.test(a.textContent || '') || /login/.test(a.getAttribute('href') || ''),
          );
          link && link.click();
        });
      }
      await delay(800);
      await page.waitForSelector('input[type="email"], input[name="email"]', { timeout: 15000 });
      const emailSel = await page.$('input[type="email"], input[name="email"]');
      const passSel = await page.$('input[type="password"], input[name="password"]');
      if (emailSel && passSel) {
        await emailSel.click({ clickCount: 3 });
        await emailSel.type(email, { delay: 20 });
        await passSel.type(password, { delay: 20 });
        const submit = await page.$('button[type="submit"], button:has-text("Log In"), button:has-text("Sign In")');
        if (submit) await submit.click();
        try {
          await page.waitForFunction(
            () => !!document.querySelector('img[alt*="avatar" i], [data-testid*="avatar" i]'),
            { timeout: 15000 },
          );
          console.log('Logged in');
        } catch {}
      }
    }
  } catch (e) {
    console.log('Login flow issue (continuing):', e?.message || e);
  }

  // Open draft room
  const candidates = [
    `https://sleeper.com/draft/nfl/${draftId}`,
    `https://sleeper.com/draft/nfl/mock/${draftId}`,
    `https://sleeper.com/mock/draft/${draftId}`,
    `https://sleeper.com/mock/nfl/draft/${draftId}`,
  ];
  let openedUrl = null;
  for (const url of candidates) {
    try {
      console.log('Opening draft room:', url);
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
      await delay(1200);
      openedUrl = url;
      break;
    } catch {}
  }
  if (!openedUrl) {
    console.error('Could not open draft room.');
    await browser.close();
    process.exit(1);
  }

  // Cookies
  try {
    const accept = await page.$('#onetrust-accept-btn-handler');
    if (accept) {
      await accept.click();
      await delay(800);
    }
  } catch {}

  // Join
  try {
    const joinBtn = await page.$('button[data-testid="join-draft"]');
    if (joinBtn) {
      await joinBtn.click();
      await delay(1500);
    }
  } catch {}

  // Find grid
  const rowSelectors = [
    'div.PlayerGrid__Player-sc-1f5gwyh-1',
    '[data-testid="player-row"]',
    '[class*="PlayerGrid__Player"]',
    'div.player-grid div.player-row',
  ];
  let rowSelector = null;
  for (const sel of rowSelectors) {
    try {
      await page.waitForSelector(sel, { timeout: 12000 });
      rowSelector = sel;
      break;
    } catch {}
  }
  if (!rowSelector) {
    console.error('Player grid not found');
    await page.screenshot({ path: screenshot, fullPage: true });
    await browser.close();
    process.exit(1);
  }

  // Scroll list
  const containerSelectors = [
    '[data-testid="player-list"]',
    '[class*="player-list" i]',
    '[class*="PlayerGrid" i]',
  ];
  const visibleCount = await scrollUntilStable(page, rowSelector, containerSelectors);
  console.log('Visible player rows after scroll:', visibleCount);

  // Extract
  const players = await page.$$eval(rowSelector, (nodes) => {
    const getText = (el, selectors) => {
      for (const s of selectors) {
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
        return { full_name: name, Position: position, Team: team };
      })
      .filter((p) => p.full_name);
  });

  // Screenshot for debugging
  await page.screenshot({ path: screenshot, fullPage: true });

  await browser.close();

  console.log(`Extracted ${players.length} players`);
  console.log('Sample:', players.slice(0, 5));

  if (out) {
    try {
      const fs = await import('node:fs');
      fs.writeFileSync(out, JSON.stringify(players, null, 2), 'utf-8');
      console.log('Saved JSON to', out);
    } catch (e) {
      console.warn('Failed to write output file:', e?.message || e);
    }
  }
}

run().catch((e) => {
  console.error('Fatal error:', e);
  process.exit(1);
});


