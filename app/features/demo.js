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

// A picture opens as it is shown: the dark one in the dark.
const dark = matchMedia('(prefers-color-scheme: dark)');
const toShown = () => { for (const a of document.querySelectorAll('.f-shot')) a.href = a.getAttribute('href').replace(/-(?:light|dark)\.webp$/, dark.matches ? '-dark.webp' : '-light.webp'); };
dark.addEventListener('change', toShown);
toShown();

const text = document.getElementById('tryText'), out = document.getElementById('tryOut');
if (text && out) {
  EXAMPLES.page = text.value;
  const draw = () => {
    renderMarkdown(out, text.value);
    out.querySelectorAll('.cb-bar,.mmd-bar').forEach(e => e.remove());   // the editor's buttons for a block
    for (const a of out.querySelectorAll('a')) {
      const to = a.getAttribute('href') || '';
      if (/^(?:https?|mailto):/.test(to)) { a.target = '_blank'; a.rel = 'noopener noreferrer'; } else if (a.dataset.wl || !to.startsWith('#')) inert(a, 'In the editor, this opens the page');
    }
    for (const t of out.querySelectorAll('.tag')) inert(t, 'In the editor, this lists the pages with the tag');
  };
  // There is one page here: what leads to others is shown as it is, without being something to press.
  const inert = (el, why) => { const s = document.createElement('span'); s.className = el.classList.contains('tag') ? 'tag f-inert' : 'f-inert f-link'; s.title = why; s.append(...el.childNodes); el.replaceWith(s); };
  // To a heading or a footnote: the page beside the text scrolls, not this one.
  out.addEventListener('click', e => {
    const a = e.target.closest('a[href^="#"]');
    if (!a) return;
    e.preventDefault();
    const head = a.dataset.wh?.toLowerCase(), box = out.parentElement;
    let id = a.getAttribute('href').slice(1);
    try { id = decodeURIComponent(id); } catch {}
    const to = head ? [...out.querySelectorAll('h1,h2,h3,h4,h5,h6')].find(x => x.textContent.trim().toLowerCase() === head) : [...out.querySelectorAll('[id]')].find(x => x.id === id || x.id === 'h-' + id);
    if (to) box.scrollTop += to.getBoundingClientRect().top - box.getBoundingClientRect().top - 12;
  });
  let later = 0;
  text.addEventListener('input', () => { clearTimeout(later); later = setTimeout(draw, 120); });
  const buttons = [...document.querySelectorAll('[data-example]')];
  let now = 'page';
  for (const b of buttons) {
    b.addEventListener('click', () => {
      for (const x of buttons) x.setAttribute('aria-pressed', String(x === b));
      EXAMPLES[now] = text.value;               // what was typed is there again on the way back
      now = b.dataset.example;
      text.value = EXAMPLES[now];
      text.scrollTop = 0; out.parentElement.scrollTop = 0;
      draw();
    });
    b.disabled = false;
  }
  draw();
}
