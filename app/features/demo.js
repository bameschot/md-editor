/* The piece to try on the overview: Markdown on the left, what the editor makes of it on the right.
   This is the editor's own code: render.js from the editor, the parser and the diagrams from the app
   beside these pages. What is
   typed stays on the page: its policy allows no requests. */
import { renderMarkdown } from './render.js';

const EXAMPLES = {
  sequence: `# Paying for a berth

\`\`\`mermaid
sequenceDiagram
    participant Skipper
    participant Harbour
    participant Bank
    Skipper->>Harbour: pay
    Harbour->>Bank: charge the card
    alt accepted
        Bank-->>Harbour: approved
        Harbour-->>Skipper: receipt
    else declined
        Harbour-->>Skipper: try another card
    end
\`\`\`
`,
  table: `# Who does what

| Task | Who | How often |
|---|---|---|
| Backups | Sam | every night |
| Releases | Mika | on weekdays |
| Trying a backup | **everyone**, in turn | every quarter |

> [!WARNING]
> Never release on a Friday afternoon.
`,
  code: `# Get the code

\`\`\`sh
# clone it and set it up
git clone git@git.example.com:harbour/harbour.git
cd harbour && ./setup
\`\`\`

\`\`\`python
def berth_free(berth, day):
    return day not in berth.bookings   # one boat at a time
\`\`\`

- [x] Get access
- [ ] Run it once
`,
};

// On a phone the pages' menu scrolls sideways: show where you are.
const here = document.querySelector('.f-nav [aria-current]');
here.parentElement.scrollLeft = here.offsetLeft - here.parentElement.offsetLeft - 24;

const text = document.getElementById('tryText'), out = document.getElementById('tryOut');
if (text && out) {
  EXAMPLES.page = text.value;
  const draw = () => {
    renderMarkdown(out, text.value);
    out.querySelectorAll('.cb-bar,.mmd-bar').forEach(e => e.remove());   // the editor's buttons for a block
    for (const a of out.querySelectorAll('a[href]')) {
      if (/^https?:/.test(a.getAttribute('href'))) { a.target = '_blank'; a.rel = 'noopener noreferrer'; } else a.removeAttribute('href');
    }
  };
  let later = 0;
  text.addEventListener('input', () => { clearTimeout(later); later = setTimeout(draw, 120); });
  const buttons = [...document.querySelectorAll('[data-example]')];
  for (const b of buttons) {
    b.addEventListener('click', () => {
      for (const x of buttons) x.setAttribute('aria-pressed', String(x === b));
      text.value = EXAMPLES[b.dataset.example];
      text.scrollTop = 0; out.parentElement.scrollTop = 0;
      draw();
    });
    b.disabled = false;
  }
  draw();
}
