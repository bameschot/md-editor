---
order: 7
tags: [editor]
---
# Presenting and focus mode

## Present a page as slides

Any page can be shown as slides: **Present** in the toolbar or the ⋯ menu starts from the first slide, and **Shift+F5** starts from the slide your caret is in.

How a page is cut into slides:

- When it has dividers (a `---` line with a blank line above it), each divider starts a new slide.
- Otherwise, every `#` and `##` heading starts one.

```markdown
# Quarterly review

Where we are.

---

## What shipped

- The new installer
- Faster search
```

Each slide is drawn at 1280 × 720 and scaled to the screen. On a screen that is higher than wide, such as a phone held upright, the slides are upright too and hold less beside and more below each other; turn the phone for wide ones. Text shrinks until the slide fits, so pictures and diagrams stay on it. A long table or code block goes over as many slides as it needs, each repeating the table's header and the slide's heading. The show keeps your theme and asks for full screen.

| Key | Does |
|---|---|
| → ↓ Space PageDown Enter, or a click | next slide |
| ← ↑ PageUp Backspace, or a click on the left fifth | previous slide |
| Home / End | first / last slide |
| Esc | end the show |

On a phone or tablet, tap to go on, tap the left edge to go back, or use the buttons at the top right, which also end the show.

## Focus mode

**Focus mode** (Ctrl+Shift+F, or the toolbar's focus button) hides everything but the page, goes full screen where the browser allows it, and dims all but the paragraph you're writing. Started from the preview, it shows the preview instead; **Ctrl+Alt+P** switches between the two. **Esc** leaves it.
