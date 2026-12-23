---
name: research-part
description: Use automatically when I ask for options, recommendations or comparisons for a physical component or part (motor, ESC, sensor, MCU, battery, connector, material, fastener), or ask "what should I use for X". Compares real candidates and updates the BOM as candidates.
---
1. Read the project's `spec.md` for the requirement and `bom.md` for what is already chosen.
2. Search the web for 3 to 5 candidates. Prefer manufacturer datasheets over resellers.
3. Build a comparison table: part number, key specs with units, mass, price, supplier, lead time, datasheet link.
4. Check each candidate against the spec numbers and show the margin. Mark anything unconfirmed as "unverified".
5. Recommend one in two lines. Save the table to `outputs/`. Add the pick to `bom.md` with status `candidate`. Never mark a part `ordered`; I do that.
