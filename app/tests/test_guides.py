"""The editor's built-in Markdown and Mermaid guides (in app/web/editor.html) name every option that
the parsers (md.js, mm.js) know, so an option can't be added without being explained. That every
example also draws is checked in a browser (test_browser.py)."""

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
MD_JS = (WEB / "editor/md.js").read_text(encoding="utf-8")
MM_JS = (WEB / "editor/mm.js").read_text(encoding="utf-8")


class Scripts(HTMLParser):
    """The text of each <script id=…>, as a browser reads it."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.found, self.now = {}, None

    def handle_starttag(self, tag, attrs):
        self.now = dict(attrs).get("id") if tag == "script" else None
        if self.now:
            self.found[self.now] = ""

    def handle_endtag(self, tag):
        self.now = None

    def handle_data(self, data):
        if self.now:
            self.found[self.now] += data


def guide(name):
    p = Scripts()
    p.feed((WEB / "editor.html").read_text(encoding="utf-8"))
    return p.found[name]


def one(pattern, text):
    m = re.search(pattern, text, re.S)
    if not m:
        raise AssertionError(f"the source no longer has {pattern!r}: update this test")
    return m.group(1)


def section(text, title):
    return one(rf"\n## {re.escape(title)}\n(.*?)(?=\n## |\Z)", text)


def examples(text, lang="mermaid"):
    """The sources of the examples in a guide, one after the other."""
    return "\n".join("\n" + m[2] + "\n" for m in re.finditer(rf"^(`{{3,}}){lang}\n(.*?)\n\1$", text, re.S | re.M))


class MermaidGuide(unittest.TestCase):
    def setUp(self):
        self.text = guide("mmRefSrc")
        self.flow, self.seq, self.state, self.cls, self.er, self.pie = (
            section(self.text, t) for t in ("Flowchart", "Sequence diagram", "State diagram", "Class diagram", "ER diagram", "Pie chart"))

    def has(self, wanted, text):
        self.assertEqual([w for w in wanted if w not in text], [])

    def test_every_node_shape(self):
        brackets = [(o.replace("\\\\", "\\"), c.replace("\\\\", "\\")) for o, c in
                    re.findall(r"\['([^']+)', '([^']+)', '[\w-]+'\]", one(r"const SHAPES = \[(.*?)\n  \];", MM_JS))]
        self.assertEqual(len(brackets), 14)
        self.has([f"`A{o}Text{c}`" for o, c in brackets], self.flow)
        alias = re.findall(r"(?:'([\w-]+)'|\b(\w+)): '[\w-]+'", one(r"const SHAPE_ALIAS = \{(.*?)\};", MM_JS))
        names = [a or b for a, b in alias]
        self.assertGreater(len(names), 40)
        self.has([f"`{n}`" for n in names], self.flow)

    def test_every_link(self):
        for line, dotted, thick in (("---", "-.-", "==="), ("-->", "-.->", "==>"), ("--o", "-.-o", "==o"), ("--x", "-.-x", "==x"),
                                    ("<-->", "<-.->", "<==>"), ("o--o", "o-.-o", "o==o"), ("x--x", "x-.-x", "x==x")):
            self.has([f"`A {k} B`" for k in (line, dotted, thick)], self.flow)
        self.has(["~~~", "-->|in pipes|", "subgraph", "direction RL", "classDef default", "linkStyle default", "interpolate step", ":::hot", "click A", " & "],
                 examples(self.flow))

    def test_every_style_property(self):
        props = re.findall(r"'([\w-]+)'", one(r"const SHAPE_PROPS = new Set\(\[(.*?)\]", MM_JS) + one(r"const TEXT_PROPS = new Set\(\[(.*?)\]", MM_JS))
        self.assertEqual(len(props), 10)
        common = section(self.text, "In every diagram")
        self.has([f"| `{p}` |" for p in props], common)
        self.has([p + ":" for p in props], examples(common))

    def test_sequence(self):
        arrows = re.findall(r"'([-<>x)]+)': \[", one(r"const ARROWS = \{(.*?)\};", MM_JS))
        self.assertEqual(len(arrows), 10)
        self.has([f"`A{a}B: text`" for a in arrows], self.seq)
        ex = examples(self.seq)
        self.has([f"A{a}B: " for a in arrows], ex)
        self.has([f'"type": "{t}"' for t in re.findall(r"'(\w+)'", one(r"const SEQ_TYPES = new Set\(\[(.*?)\]", MM_JS))], ex)
        blocks = one(r"\^\((loop\|[\w|]+)\)", MM_JS).split("|") + one(r"\^\((else\|[\w|]+)\)", MM_JS).split("|")
        self.assertEqual(len(blocks), 10)
        self.has([f"\n    {b} " for b in blocks], re.sub(r"\n +", "\n    ", ex))
        self.has(["actor", "box ", "create participant", "create actor", "destroy", "activate", "deactivate", "->>+", "-->>-", "autonumber 10 5", "autonumber off",
                  "Note left of", "Note right of", "Note over A,B", "title ", "link S:", "links D:"], ex)

    def test_state(self):
        self.has(["<<choice>>", "<<fork>>", "<<join>>", "[*]", "\n        --\n", "direction LR", "note right of", "note left of", "end note", 'note "',
                  'state "', "classDef", "class ", "style ", ":::", "accDescr"], examples(self.state) + examples(section(self.text, "In every diagram")))

    def test_class(self):
        ends = re.findall(r"(?:'([^']+)'|\b(o)): '\w+'", one(r"const C_END = \{(.*?)\}", MM_JS))
        self.assertEqual(sorted(a or b for a, b in ends), sorted(["<|", "|>", "*", "o", "<", ">", "()"]))
        ex = examples(self.cls)
        self.has(["<|--", "|> ", "*--", "o--", "<--", "-->", "()--", " -- ", " .. ", "<|..", "<.."], ex)
        self.has(["namespace", "note for", 'note "', "~T~", "<<interface>>", "()$", "()*", "cssClass", "classDef", "style ", "link ", "click ", '"1"', "direction",
                  "+", "-int", "#update", "~reload"], ex)

    def test_er(self):
        ends = re.findall(r"'([|}{o]{2})':", one(r"const ER_CARD = \{(.*?) \};", MM_JS))
        self.assertEqual(len(ends), 7)
        ex = examples(self.er)
        self.has(ends, ex)
        words = one(r"const ER_WORD = String\.raw`(.*?)`", MM_JS).replace("\\", "").split("|")
        self.assertEqual(len(words), 12)
        self.has([f"`{w}`" for w in words], self.er)
        self.has([" PK", " FK", " UK", "PK, FK", '"login name"', "optionally to", "direction", "classDef", ":::", "style ", "class "], ex)

    def test_pie_and_types(self):
        self.has(["showData", "title "], examples(self.pie))
        self.has(["flowchart", "sequenceDiagram", "stateDiagram-v2", "classDiagram", "erDiagram", "pie"], examples(self.text))

    def test_links_to_sections(self):
        for name in ("mmRefSrc", "mdRefSrc"):
            text = guide(name)
            heads = {re.sub(r"[^\w-]", "", h.strip().lower().replace(" ", "-")) for h in re.findall(r"^#{2,3} (.+)$", text, re.M)}
            prose = re.sub(r"^(`{3,}).*?^\1$", "", text, flags=re.S | re.M)
            for link in re.findall(r"\]\(#([\w-]+)\)", prose):
                if link not in ("ref-md", "ref-mermaid"):
                    self.assertIn(link, heads, name)


class MarkdownGuide(unittest.TestCase):
    def test_every_language(self):
        text = section(guide("mdRefSrc"), "Code")
        names = [a or b for a, b in re.findall(r"(?:'([^']+)'|\b(\w+)): '\w+'", one(r"const ALIAS = \{(.*?)\};", MD_JS))]
        names += [n for n in re.findall(r"^    (\w+): lang\(", MD_JS, re.M) if n not in ("clike", "mermaidFlat")]   # names only the code uses
        self.assertGreater(len(names), 50)
        self.assertEqual([n for n in names if f"`{n}`" not in text], [])

    def test_every_construct_has_an_example(self):
        ex = examples(guide("mdRefSrc"), "example")
        for piece in ("*italic*", "_italic_", "**bold**", "__bold__", "***bold", "~~", "==", "`` ` ``", "\\*", "###### ", "\n====", "\n----", "- [ ]", "- [x]", "1. [x]",
                      "3) ", "\n* ", "\n+ ", "  \n", "\\\n", '"Shown on hover"', "'the same'", "<https:", "<someone@", "www.", "](<", "][docs]", "[docs][]", "[docs]:",
                      "[[Welcome]]", "[[Welcome|", "[[Welcome#", "[[#", "[^1]", "#ideas/later", "![", "> > ", "[!NOTE]", "[!TIP]", "[!IMPORTANT]", "[!WARNING]", "[!CAUTION]",
                      "[!TIP]-", "[!NOTE]+", "```js", "~~~", "````", "    indented", ":---", ":-:", "---:", "\\|", "\n: ", "\n***\n", "\n___\n", "[TOC]", "title: "):
            self.assertIn(piece, ex)


if __name__ == "__main__":
    unittest.main()
