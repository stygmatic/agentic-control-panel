---
name: design-review
description: Use automatically when I share a design, calculation, schematic, code change or plan and ask if it's right, "does this hold up", "sanity check this", "review this", or when I'm about to commit to a design decision. Critiques it against the project brief and spec.
---
1. Read the project's `brief.md`, `spec.md` and `decisions.md`, then the thing under review.
2. Check in order: requirements met? numbers and units consistent? worst case or margin stated? single points of failure? parts available and in budget (`bom.md`)? contradicts an earlier decision?
3. Recompute the 2 or 3 most important numbers a second way. Show the steps.
4. Output: Verdict (ship / fix first / rethink), then findings ranked by severity, each with the fix. Mark anything you could not verify as "unverified".
5. Save to `outputs/YYYY-MM-DD-<project>-review-<slug>.md`. Don't edit the reviewed files.
