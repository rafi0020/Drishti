# Vendored skills

These skills come from other people's repos and are copied here unchanged, so they travel with Drishti and get symlinked into `~/.claude/skills` and `~/.codex/skills` by `install.sh`. Update them by re-copying from upstream. Don't edit them in place.

| skill | upstream | commit | license | how Drishti uses it |
|---|---|---|---|---|
| `hallmark/` | github.com/nutlope/hallmark, `skills/hallmark` (by Together AI) | 4f6a46c (2026-10-29) | MIT (`hallmark/LICENSE`) | Any UI an agent builds: dashboards (app scope), client demo pages, landing pages, the portfolio site. Drishti's own dashboard was rebuilt with it (Lumen theme, app scope, `sloplint --render` clean). The test `fixtures/` folder was left out. |
| `grilling/` | github.com/mattpocock/skills, `skills/productivity/grilling` | 4ae2317 (2026-10-31) | MIT (`grilling/LICENSE`) | The interview protocol behind Drishti's grill tab and `/grill`. Drishti adds an output contract (one round, or a `<shared-understanding>` brief) so the dashboard can render rounds and hand the result to a job or the CV crew. |
| `grill-me/` | github.com/mattpocock/skills, `skills/productivity/grill-me` | 4ae2317 | MIT | Pointer skill for interactive Claude Code sessions (`/grill-me` in a terminal). In Drishti, `/grill-me` opens a grill session. |

Lint any page an agent built:

```bash
node skills/hallmark/scripts/sloplint.mjs <file> --render            # static + 8 viewport widths
node skills/hallmark/scripts/sloplint.mjs web/index.html --scope app --render --url http://127.0.0.1:8765/#crew
```

The render tier needs `npm i -g puppeteer-core` and Chrome or Chromium (`CHROME_PATH` if it isn't in a standard place).
