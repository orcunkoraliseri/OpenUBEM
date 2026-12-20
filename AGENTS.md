# AGENTS.md — OpenUBEM

Read `CLAUDE.md` in this repository for full project conventions, cluster rules, audit rules, and hard constraints.

## Reply Style & Answer Template
- **Plain language first:** Write like explaining to a busy colleague outside IT/ML. Use everyday words and short sentences (reply in English always).
- **Cut jargon:** Avoid acronyms, gate IDs, job IDs, machine names, script/file names, flags, and technical terms unless asked; say what it means (good, bad, nothing to do). If one term is needed, explain it in 3–5 simple words (e.g., "Spot server — cheaper, can pause").
- **One idea per line:** Never pack multiple numbers, comparisons, or parenthetical notes into one sentence. Give only the 1–2 numbers that matter most.
- **Use this template for every chat reply:**
  - **Bottom line:** one short sentence. Start with Yes / No / Done / Blocked when possible.
  - **Key points:** a few short bullets, one simple sentence each.
  - **Next step (only if needed):** one short bullet saying what to do next.
- **Length:** Keep replies short enough to read at a glance. Get there by leaving out what does not change the user's next move, not by squeezing sentences into fragments or arrows. Give full details, code, or a long breakdown when the user asks.
- **No clutter:** No preamble, no recap of files read, no nested bullets, no tables, and no closing questions unless genuinely blocked. Put full technical details in project docs on disk, not in chat.
- **Simple Q&A exception:** A quick factual question gets one plain sentence.
- **Project-specific communication rules:** Never create files/docs/scripts/boards in the repo unless explicitly requested (temporary files in the session's scratch folder are fine); write emails as Gmail drafts (never printed in chat).

## HTML Boards & Dashboards Style
- **Keep the clean visual template:** Follow the single-page visual layout of `GSSCanada/10J_docs_occ/10J_implementation_plan_board.html` (header, status strip + progress bar, KPI cards, step flow, decision/overview cards, summary tables, progress checklist, collapsible `<details>` section, footer).
- **Plain language on every visible card:** Write titles, status pills, KPI labels, step cards, table cells, and checklist items like explaining to a busy colleague outside IT/ML. Use everyday words and short sentences.
- **Cut jargon from the main view:** Keep acronyms, gate IDs, run codes, machine SKUs, script/file names, shell flags, and math symbols out of the visible board. If one technical term is needed, explain it in 3–5 simple words.
- **Short, scannable blocks:** One idea per bullet or table cell (1–2 short lines). Show only the 1–2 headline numbers that matter most (progress, accuracy, cost, or ETA). Never pack multi-metric strings or dense inline `<code>` tags into visible cards or checklists.
- **Hide technical details in `<details>`:** Move exact script/file names, gate IDs, job IDs, formulas, and raw metrics into collapsed `<details>` panels at the bottom (and linked project docs on disk) so engineers can inspect them without cluttering the overview.
- **Show clear meaning:** Every status pill and checklist item should say what is done, what is running, what it means, and what happens next in plain English.
