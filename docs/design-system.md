# Studio design system

One specification covers the web app, the desktop apps and the result view inside chats. Its base is Apple's Human Interface Guidelines (HIG), with usability and accessibility first. Spacing, grid and responsive rules come from five other systems, limited to the parts that agree with each other. All values live in [tokens.css](../src/eiyaopt/studio/assets/tokens.css), and [check_design.py](../scripts/check_design.py) reports deviations in CI.

## What comes from where

| Topic | Rule | Source |
| --- | --- | --- |
| Hierarchy | Important things at the top and leading side. One emphasized button per screen | [HIG Layout](https://developer.apple.com/design/human-interface-guidelines/layout), [Buttons](https://developer.apple.com/design/human-interface-guidelines/buttons) |
| Type | System typeface. Size and weight make the hierarchy, not more fonts | [HIG Typography](https://developer.apple.com/design/human-interface-guidelines/typography) |
| Materials | Translucent sidebar and controls above opaque content | [HIG Materials](https://developer.apple.com/design/human-interface-guidelines/materials) |
| Contrast | 4.5:1 for text, 3:1 for controls and marks, in light and dark | [HIG Accessibility](https://developer.apple.com/design/human-interface-guidelines/accessibility) |
| Targets | 32 px with a pointer (macOS default is 28 pt), 44 px with a finger | HIG Accessibility |
| Spacing | One scale on a 4 px base | [Fluent 2](https://fluent2.microsoft.design/layout), [Carbon](https://carbondesignsystem.com/elements/spacing/overview/), [Atlassian](https://atlassian.design/foundations/spacing) |
| Grid | 12 columns. Ant Design's 24 are finer than this density needs | [Ant Design](https://ant.design/components/grid), Fluent 2 |
| Breakpoints | 600, 840 and 1200 px | [Material 3 window size classes](https://developer.android.com/develop/ui/compose/layouts/adaptive/use-window-size-classes) |

## One spacing scale

| Token | px | Use |
| --- | ---: | --- |
| `--space-1` | 4 | Inside a control, between a label and its field |
| `--space-2` | 8 | Icon and text, closely related items, window edge to sidebar |
| `--space-3` | 12 | Sides of a button, inside a notice |
| `--space-4` | 16 | Between items in a card, inside a card on small screens |
| `--space-5` | 24 | Inside a card, gutters and page margins on larger screens |
| `--space-6` | 32 | Between sections |
| `--space-7` | 48 | Above and below an empty state |
| `--space-8` | 64 | Largest separation |

Fluent's 6, 10 and 20 and Atlassian's 6, 20, 40 and 80 are left out on purpose. More steps would produce gaps that look almost, but not quite, the same.

## Type

The sizes follow Apple's text styles. Line heights sit on the 4 px grid and leave room for Japanese. Titles and larger use slightly tighter tracking, as SF Pro Display does.

| Token | Size / line | Use |
| --- | --- | --- |
| `--text-caption` | 12 / 16 | Table headings, secondary notes |
| `--text-footnote` | 13 / 20 | Buttons, tables, hints |
| `--text-body` | 15 / 24 | Text |
| `--text-headline` | 17 / 24 semibold | Headings inside a card |
| `--text-lead` | 19 / 28 | Introduction on the home page |
| `--text-title2` | 22 / 28 bold | Title of a card |
| `--text-title1` | 32 / 40 bold | Title of a page |
| `--text-display` | 52 / 60 bold | Home page |
| `--text-hero` | 64 / 72 bold | The value of the result, once per screen |

Below 600 px, the last three step down.

## Color and material

Colors are named by role. Indigo is the accent: only things you can press or have selected use it. Good, warning and bad always come with an icon or a word. Charts use a separate pair of colors, and pictures of plans a fixed row of eight.

The sidebar, tab bar and toolbar controls are translucent and float above the content. Content itself stays on opaque cards, so text never sits on a moving background. “Reduce transparency” and “Increase contrast” make every surface opaque.

Corners are concentric: a 20 px card holds 12 px fields. Buttons are capsules.

## The seal

A red seal with えいや！ marks a **proven** answer, and nothing else. It is the one place where the interface celebrates. A valid plan without a proof shows a ring instead, filled to the share of the theoretical limit it has reached. Both carry a text label for screen readers. Never use the seal as decoration next to an unproven result.

## Motion

Motion explains a change: a number runs to its new value, a sheet rises from where it belongs, the seal is stamped once. Presses and tiles use a short spring. Nothing loops, and nothing delays input. “Reduce motion” turns all of it off.

## Layout

| Width | Navigation | Model and result |
| --- | --- | --- |
| Below 600 px | Tab bar | Stacked. Solving scrolls to the result |
| 600 to 839 px | Tab bar | Stacked |
| 840 to 1199 px | Sidebar, can be hidden | Stacked |
| 1200 px and up | Sidebar, can be hidden | 7 and 5 columns. The result stays in view |

## Components

- **Buttons** start with a verb. One per screen is emphasized. Deleting is never emphasized and can be undone right away.
- **Tables** keep the name column in place. Limits come first in the table of constraints, so they stay visible when there are many variables. Numbers align right with tabular figures.
- **Fields** accept `1,000` and full-width digits. A mistake is shown at the field, and what was typed is kept.
- **Switches** apply at once. Checkboxes are for choices inside a form.
- **Progress** appears only after half a second. Long runs draw the best value against the limit, and “Stop here” is always available.
- **Lists** lead to a question. Each row has an icon, a title, one line that says what you learn, and a chevron. The answer opens in a sheet.
- **Curves of plans** have a slider. Every position is a complete plan with its price and its changes, and one button takes it over.
- **Empty states** name one next step, and offer it as a button.
- **Work that was kept** is a list on the home page: what it is, its value, how long ago. Opening continues it. Removing can be undone right away. Two pieces of work with one name stay two.
- **Charts** have one axis, a legend from two series on, and the same numbers as a table.

## Nothing gets in the way of typing

- The cursor never leaves a field because something finished in the background.
- A table that is drawn again gives the cursor back to the same cell. A new row takes it, with its name selected.
- Enter and the arrows move as in a spreadsheet, Tab to the next field.
- What was typed is never thrown away. An unfinished formula can be brought back.
- An answer belongs to the model on the screen. As soon as it does not, it loses its seal and says so.

## Accessibility

Everything works from the keyboard, and ⌘K or Ctrl+K searches all commands. The Studio follows the system settings for motion, transparency, contrast and forced colors. Results are announced to screen readers.

## Checks

```bash
python scripts/check_design.py   # spacing, color, type, breakpoints, contrast, translations
python scripts/studio_smoke.py   # real use in a browser at four widths, with the axe rules
```

## Plan page

The page answers in the order in which people ask: what do I gain, what do I do, what limits me, how was it read. One number is large. Before is gray, after is blue, and both carry their value. A plan over two keys, such as people and days, is a grid, and a plan over one key is a list of bars. The result of a model shows the same grid when the names of its decisions hold two keys, as in `shift[Anna,Mon]`.

## Pictures of plans

A picture stands directly below the value and its sentence, before any list. It replaces words: remarks that only name its lines are left out.

- Eight colors tell groups apart, always in the same order, and every group carries its name in a list or on the bar. They were tested for color vision deficiencies. More than eight groups share one color, and pressing or pointing at a group singles it out.
- Names avoid each other and the lines. What finds no space appears under the pointer and in the table.
- A text that does not fit into its bar is left out, never cut.
- Lines are drawn once, when the result is new.
- A picture opens in a large window, and every picture has its numbers as a table.
- A map made from distances says that it is no street map.

If a model is too large for the table of the editor, its plan takes the wide column and the model the narrow one.

## 3D stage

The stage appears only if a solve takes longer than a second, and only with a graphics processor. It is dark in both appearances, because its light adds up. Height always means the value of the goal, so the distance between the two glass planes is what is left to prove. Every picture has a chart as an alternative.

## Language

The Studio starts in English. The sidebar offers the other language in its own name.
