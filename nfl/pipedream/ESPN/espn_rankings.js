import { puppeteer } from '@pipedream/browsers';

export default defineComponent({
  name: "ESPN Projections Scraper",
  description: "Scrapes ESPN Fantasy Football player projections and returns the data",
  version: "0.2.0",
  
  props: {
    maxRetries: {
      type: "integer",
      label: "Max Retry Attempts",
      description: "Number of retry attempts if scraping fails",
      default: 3,
    },
    season: {
      type: "integer", 
      label: "Season Year",
      description: "Fantasy season year",
      default: 2025,
    },
    platformId: {
      type: "integer",
      label: "Platform ID", 
      description: "ESPN platform ID for database",
      default: 1,
    },
  },

  async run({ steps, $ }) {
    console.log('🏈 Starting ESPN Projections Scraper (Pipedream)');
    console.log('='.repeat(50));
    
    const url = 'https://fantasy.espn.com/football/players/projections';
    const maxRetries = this.maxRetries;
    const MAX_PLAYERS = 280;
    let browser;
    let attempt = 1;

    const nameReplacements = new Map([
      ['Travis Etienne Jr.', 'Travis Etienne'],
      ['DK Metcalf', 'D.K. Metcalf'],
      ['DJ Moore', 'D.J. Moore'],
      ['Deebo Samuel Sr.', 'Deebo Samuel'],
    ]);

    const randomDelay = (min = 500, max = 1500) => new Promise((resolve) => setTimeout(resolve, Math.floor(Math.random() * (max - min + 1)) + min));
    
    const getRandomUserAgent = () => {
      const userAgents = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
      ];
      return userAgents[Math.floor(Math.random() * userAgents.length)];
    };
    
    while (attempt <= maxRetries) {
      try {
        console.log(`\n🔄 Attempt ${attempt}/${maxRetries}`);
        
        // Launch browser
        console.log('🚀 Launching browser...');
        browser = await puppeteer.browser();
        const page = await browser.newPage();
        await page.setViewport({ width: 1366, height: 900 });
        await page.setUserAgent(getRandomUserAgent());

        // Block heavy resources
        await page.setRequestInterception(true);
        page.on('request', (request) => {
          const type = request.resourceType();
          if (['image', 'stylesheet', 'font', 'media'].includes(type)) {
            request.abort();
          } else {
            request.continue();
          }
        });

        console.log(`🌐 Navigating to: ${url}`);
        await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
        await randomDelay(1000, 2500);

        // Handle possible cookie banner silently
        try {
          const consentButton = await page.$x("//button[contains(., 'Accept') or contains(., 'I Accept')]");
          if (consentButton && consentButton[0]) {
            await consentButton[0].click();
            await randomDelay(500, 1000);
          }
        } catch {}

        // Wait for first page of players
        await page.waitForSelector('div.player-info', { timeout: 30000 });

        const allPlayers = [];
        const positionCounts = new Map();
        let overallRank = 0;
        let pageIndex = 0;
        let reachedMax = false;
        let prevFirstName = '';
        const seenKeys = new Set();

        const getPageSignature = async () => {
          try {
            const names = await page.$$eval('div.player-info div.player-name', nodes => nodes.slice(0, 10).map(n => (n.textContent || '').trim()).filter(Boolean));
            return names.join('|');
          } catch {
            return '';
          }
        };

        // Paginate until Next button is not available
        while (true) {
          pageIndex += 1;
          console.log(`📄 Scraping page ${pageIndex}`);

          // Read current page players with rank from the Rank column when available
          let pagePlayers = await page.$$eval('tbody tr', (rows) => {
            const normalize = (t) => (t || '').replace(/\s+/g, ' ').trim();
            return rows.map((tr) => {
              // Rank cell variations
              const rankEl = tr.querySelector('div[title="Rank"], td.playerInfo__rank, td[class*="ranking"]') || tr.querySelector('td');
              const rankRaw = normalize(rankEl ? rankEl.textContent : '');
              const rank = (() => { const m = rankRaw.match(/\d+/); return m ? parseInt(m[0], 10) : null; })();

              const name = normalize(tr.querySelector('div.player-name')?.textContent || '');
              const team = normalize(tr.querySelector('span.player-teamname')?.textContent || '');
              const position = normalize(tr.querySelector('span.position-eligibility')?.textContent || '');
              return { rank, name, team, position };
            }).filter(p => p.name && p.position && p.team);
          });

          // Fallback to legacy selector if the table structure differs
          if (!pagePlayers || pagePlayers.length === 0) {
            pagePlayers = await page.$$eval('div.player-info', (nodes) => {
              const normalize = (t) => (t || '').replace(/\s+/g, ' ').trim();
              return nodes.map((node) => {
                const name = normalize(node.querySelector('div.player-name')?.textContent || '');
                const team = normalize(node.querySelector('span.player-teamname')?.textContent || '');
                const position = normalize(node.querySelector('span.position-eligibility')?.textContent || '');
                return { rank: null, name, team, position };
              }).filter(p => p.name && p.position && p.team);
            });
          }

          // Capture the first-name sentinel for change detection when paginating
          if (!prevFirstName && pagePlayers.length > 0) {
            prevFirstName = pagePlayers[0].name;
          }

          for (const p of pagePlayers) {
            const canonicalName = nameReplacements.get(p.name) || p.name;
            const key = `${p.rank || 'nr'}|${canonicalName}|${p.team}|${p.position}`;
            if (seenKeys.has(key)) continue;
            seenKeys.add(key);
            // Skip K and D/ST in the output, but maintain overall ordering based on kept players
            const posUpper = (p.position || '').toUpperCase();
            const skip = posUpper === 'K' || posUpper === 'DST' || posUpper === 'D/ST';
            if (!skip) {
              // Prefer the explicit Rank column value when present
              let thisOverall = p.rank && Number.isFinite(p.rank) ? p.rank : null;
              if (!thisOverall) {
                overallRank += 1;
                thisOverall = overallRank;
              } else {
                // Keep internal counter roughly in sync in case we later fall back
                overallRank = Math.max(overallRank, thisOverall);
              }

              const currentPosCount = positionCounts.get(p.position) || 0;
              const nextPosCount = currentPosCount + 1;
              positionCounts.set(p.position, nextPosCount);

              allPlayers.push({
                overall_rank: thisOverall,
                full_name: canonicalName,
                Team: p.team,
                Position: p.position,
                position_rank: nextPosCount,
                season: this.season,
                platform_id: this.platformId,
                source_url: url,
                note: `${p.position} from ESPN projections`,
                scraped_at: new Date().toISOString(),
              });

              if (allPlayers.length >= MAX_PLAYERS) {
                reachedMax = true;
                break;
              }
            }
          }

          console.log(`   ➕ Collected ${pagePlayers.length} players (total: ${allPlayers.length})`);

          if (reachedMax) {
            console.log(`⛔ Reached cap of ${MAX_PLAYERS} players. Stopping.`);
            break;
          }

          // Locate Next button
          const nextButton = await page.$('button.Pagination__Button--next');
          if (!nextButton) {
            console.log('⛔ No Next button found. Stopping pagination.');
            break;
          }

          const isDisabled = await page.$eval(
            'button.Pagination__Button--next',
            (btn) => btn.disabled || btn.getAttribute('aria-disabled') === 'true' || btn.classList.contains('Pagination__Button--disabled')
          ).catch(() => true);

          if (isDisabled) {
            console.log('⛔ Next button disabled. Finished pagination.');
            break;
          }

          // Click Next and robustly wait for page change using a signature of top names
          const prevSignature = await getPageSignature();
          await nextButton.click({ delay: 60 });
          let changed = false;
          for (let attempt = 0; attempt < 3; attempt++) {
            try {
              await page.waitForFunction(
                (sig) => {
                  const names = Array.from(document.querySelectorAll('div.player-info div.player-name')).slice(0, 10).map(n => (n.textContent || '').trim()).filter(Boolean);
                  return names.length > 0 && names.join('|') !== sig;
                },
                { timeout: 5000 },
                prevSignature,
              );
              changed = true;
              break;
            } catch {}
            await nextButton.click({ delay: 60 });
            await randomDelay(400, 900);
          }
          if (!changed) {
            console.log('⚠️ Pagination change detection still unchanged after retries; continuing');
          }

          // Extra wait to ensure ESPN finishes rendering all rows on the next page
          await new Promise((r) => setTimeout(r, 20000));

          // Log first player and row count after pagination for diagnostics
          try {
            const firstNameNow = await page.$eval('div.player-info div.player-name', el => el.textContent?.trim() || '');
            const rowCount = await page.$$eval('div.player-info', nodes => nodes.length);
            console.log(`   After paginate: first='${firstNameNow}', rows=${rowCount}`);
            if (firstNameNow) prevFirstName = firstNameNow;
          } catch (e) {
            console.log('⚠️ Unable to read first player after paginate:', e?.message || e);
          }
        }

        // Close browser before any network I/O to be safe
        await browser.close();
        browser = null;

        console.log(`✅ Total players collected: ${allPlayers.length}`);

        // Compute simple position breakdown
        const positionBreakdown = allPlayers.reduce((acc, p) => {
          acc[p.Position] = (acc[p.Position] || 0) + 1;
          return acc;
        }, {});

        return {
          success: true,
          total_players: allPlayers.length,
          position_breakdown: positionBreakdown,
          sample: allPlayers.slice(0, 5),
          data: allPlayers,
            season: this.season,
          platform_id: this.platformId,
          source_url: url,
        };
      } catch (error) {
        console.error(`❌ Attempt ${attempt} failed:`, error?.message || error);
        if (browser) {
          try {
            await browser.close();
          } catch {}
          browser = null;
        }
        
        if (attempt >= maxRetries) {
          return {
            success: false,
            error: String(error?.message || error),
          };
        }

        await randomDelay(1500, 4000);
        attempt += 1;
      }
    }
  },
});