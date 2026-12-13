---
name: build-log-post
description: Turn recent engineering work (reports, commits, an incident fix, a benchmark) into a LinkedIn post draft and a short technical thread, written in Rafi's voice with clients described generically. Use for "make a post from this week", "write a LinkedIn post about the TRT speedup".
metadata:
  agent: claude
  label: Build-log Post
  inputs: "topic or report path; default = most interesting item from the last 7 days"
---

# Build-log → post

1. Pick the material: the given report(s), or the strongest item from the last 7 days of `outputs/`. Pick for a concrete number, a non-obvious lesson, or a reusable pattern.
2. **Confidentiality pass first.** No client or company names (describe them as "a large FMCG manufacturer", "a bank's branch network", "a logistics yard"), no site locations, no IPs/hostnames, no screenshots with identifiable people or plates. Nothing from repos except tiny illustrative snippets.
3. Write in Rafi's voice: a real engineer talking. Natural wording, varied sentence length, some contractions, no hype, no "🚀 Excited to share", no emoji walls, no hashtag clouds (max 3 relevant tags at the end). Lead with the problem or the surprising number, not with "I".
4. Output three variants in the report:
   - **A. Story post** (150–220 words): problem → what didn't work → what did → the number → one takeaway.
   - **B. Technical post** (120–180 words) with one short code block or diagram described in text.
   - **C. Short take** (40–70 words).
   Plus 1 line describing a suggested visual (a chart or annotated frame he can produce).
5. Save drafts only. Never post anything.
