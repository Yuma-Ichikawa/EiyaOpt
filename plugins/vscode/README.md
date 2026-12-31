# EiyaOpt for VS Code

Write a plan as a formula. See the best plan, and the proof, next to it.

- **Solve** with the button at the top, the link above the goal, or ⌘↩ / Ctrl+Enter. The plan stays up to date while you type.
- **Mistakes** are underlined at the line in question. Limits that change nothing, and goals that nothing holds back, get a hint.
- **Colors and snippets** for `.eiya` files: type `model`, `then` or `open`.

Everything runs on your computer. The extension starts the program `eiyaopt`, so [install EiyaOpt](https://github.com/Yuma-Ichikawa/EiyaOpt#get-started) first. If VS Code cannot find it, set its full path under `eiyaopt.command`.

```
# Weekly production
max: 45 chair + 70 desk
then min within 5%: overtime = 2 chair + desk
wood: 2 chair + 5 desk <= 100
labor: 3 chair + 2 desk <= 90
int chair, desk
```
