# Vault map (read this first)

This is the owner's working memory for CV/AI production engineering. It is an Obsidian vault managed by DRISHTI. Claude Code, Antigravity and Codex all read this file. AGENTS.md and GEMINI.md point here.

## Layout
| folder | what lives there | who writes |
|---|---|---|
| `raw/inbox/` | quick captures, voice notes, pasted logs, hard-case frame folders | the owner, Drishti |
| `raw/conversations/` | daily log of every dashboard/Obsidian/CLI exchange | Drishti (automatic) |
| `wiki/projects/` | one article per project repo: architecture, modules, models, deploy, incidents | `repo-onboard` skill, owner |
| `wiki/patterns/` | reusable engineering patterns with code pointers | the owner, agents (stubs) |
| `wiki/stack.md` | current models, hardware, export path: the baseline every recommendation compares against | owner |
| `wiki/model-watchlist.md` | models/papers to try, with status | `cv-model-radar`, `paper-to-prototype` |
| `wiki/directives.md` | today's checkboxes (shown on the dashboard) | the owner, `weekly-review`, `fleet-health` |
| `outputs/YYYY/MM/` | every Tier-3 report and CV crew run report, one file per job | agents (via Drishti) |
| `raw/grills/` | grill-session transcripts and the agreed brief each one produced | Drishti (automatic) |

## Rules for agents
1. **Write only where your job says.** Reports go to the exact path in your job prompt. Wiki edits only when the skill says so. Never delete vault files.
2. **Repos:** work on branch `drishti/<job-id>`. Never push, never rewrite history, never touch `main`/`master` directly. Don't commit secrets, `.env` files, model weights or datasets.
3. **Production devices** (`role: production` in Drishti's config.yaml) are client sites. Read-only unless the skill explicitly allows a step. Never restart services there without the skill's safeguards.
4. **Confidentiality:** anything meant for the public (posts, CV text, portfolio) describes clients generically ("a large FMCG manufacturer", "a bank's branch network", "a logistics yard"). Internal wiki pages may name projects.
5. **Evidence over vibes:** cite file:line, log lines, metric values, and URLs. Say "not verified" when you couldn't check something.
6. **Recommendations are filtered by deployment target:** `DeepX-ready` (DX-M1: INT8 .dxnn via dxcom, uint8 NHWC square input, supported ONNX opset 11-21), `SiMa-ready` (Modalix MLA: operators in supported_operators.json, BF16/INT8 via the SDK), `Both`, or `Paper-only`. Jetson/TensorRT is parked: do not recommend it unless asked. Always check weights availability, license and operator support honestly.
7. **Style for prose the owner will send:** natural, direct, no hype, no AI tells, short paragraphs. Job-application emails stay short.
8. **Secrets:** never copy passwords, tokens or credentialed URLs into notes, plans, reports, logs or commit messages. Write RTSP URLs as `<rtsp-url>` and credentials as `<redacted>`. Drishti redacts RTSP URLs that carry a username and password automatically and `/secrets` scans the vault.
9. **Devices:** `dx-m1-laptop` and `modalix` are dev devices. `deepx-aiplayer` is a live product box (VisionX) with a nearly full disk: read-only status checks, plus copying one `.dxnn` and a small test set (under 50 MB) into `~/drishti-bench/` to benchmark. Never stop or restart its services or containers, never reset its NPU, never install anything, ask before any write over 100 MB.
10. Link notes with `[[note-name]]`. Use frontmatter `type:` on new wiki pages.
9. **Any UI you build** (a dashboard, a client demo page, a landing page, the portfolio site) goes through the `hallmark` skill: app scope for dashboards and tools, page scope for marketing pages. Run `sloplint --render` before you hand it back. Never invent a metric, logo or testimonial.
10. **Grill outputs are settled.** A brief that came out of a grill session (`raw/grills/`) records decisions the owner made. Don't reopen them unless the code contradicts them; say so in the report if it does.

## Machine
Hardware and engines: see `wiki/stack.md` (fill it in for this machine). Drishti detects the GPU, NPU and devices from `config.yaml`.
