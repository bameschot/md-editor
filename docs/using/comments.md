---
order: 4
tags: [editor]
---
# Comments

Ask a question or suggest something without changing the text: a comment stands beside the words it is about, and others can reply to it. Comments are for the people who write. Who reads the site doesn't see them.

## Writing one

1. Select the words you mean, in the Visual or the Markdown view.
2. Press **Ctrl+Alt+M** (⌥⌘M on a Mac), or the speech bubble in the toolbar or in the bar over the selection.
3. Write the comment and press **Ctrl+Enter** or **Comment**.

With nothing selected, the comment is on the line you are in. To comment on a diagram or picture, click it first. When a page has no comments yet, **Comment on the whole page** is in the Comments pane.

What you wrote can be changed or deleted with the ⋯ beside your name.

What you haven't sent yet waits for you: close the pane, or open another page, and it is still there when you come back. It is kept until the browser tab is closed, and the browser asks before it does that.

In the version without a server, nobody logs in, so the first comment asks for your name. **Change** at the bottom of the pane gives you another one; comments you already wrote keep the old name.

You can comment without opening the editor too, [on a draft in review](../git/reviewing.md#commenting-while-you-read) and on the changed pages of your own draft: select the words while you read.

## Reading and replying

**Comments** at the top right, next to **Preview**, shows them beside the text, in the order of the page. The number there says how many are open. In a small window **Comments** is in the ⋯ menu, with the number of open ones on its button, and takes the place of the text until you click what a comment is about, or close it.

- The words with a comment are marked in the text. Put the caret in them, and their comment comes forward; click the quoted words in a comment to go to them in the text.
- The arrows at the top go from comment to comment.
- **Reply** under a comment answers it.
- **✓** resolves it: it is dealt with, and out of the way. **Show resolved comments** at the bottom has it, to read or to open again. A reply to it opens it again too.
- ⋯ deletes a comment with its replies. **Undo** brings it back.

A comment stays with its words when you change the text around them, or the words themselves. When they were changed somewhere else, the editor looks for the nearest match, and the comment says so. When they are gone, the comment stays at its heading and says that.

## Publishing and comments

Comments are part of your draft: others see them, as they see your other changes, once you [publish](../git/publishing.md) or [ask for a review](../git/publishing.md#reviews).

They are no change to the page itself. A publish with only comments is not in [What's new](reading-the-site.md) for readers, and for editors it says **Comments** there. The date of the last change under a page doesn't move, and when you restore an older version of a page, the comments of now stay. A duplicate of a page starts without any, and find and replace leaves them alone.

- **Open comments** stay in the page when it is published, for everyone who writes. The window says how many there are.
- **Resolved comments** are taken out of the page. Git still has them, in the commits before.
- When you and somebody else both commented, the comments of both are kept: there is nothing to choose.

## Where they are kept

In the page's own file, at the end, in an HTML comment. GitHub, GitLab and other Markdown tools don't show it:

```markdown
We ship on Friday, if the tests pass.

<!-- comments
[k3fa] on "We ship on Friday", in Release plan
Ann, 2027-01-04 10:12 UTC: Is Friday still right?
Bo, 2027-01-04 11:30 UTC: Moved to Monday.
-->
```

The text itself has no marks in it. You can read and change this in any editor: a line `[id] on …` begins a comment, `in` is the heading the words are under, and a second line of what somebody says begins with four spaces. When more headings have the same title, the one above goes before it: `in Linux › Steps`.

> [!WARNING]
> Comments are as private as the repository. The site leaves them out for readers, but anyone who can read the files themselves, in a public repository everybody, can read the comments too, and git's history keeps the resolved ones.

The names and times are what the file says. They aren't signatures: whoever can edit the page can edit them too. Git's history says who committed what.

## Exporting and printing

Exports, printing, slides, the word count and copied text leave the comments out. When a page has comments, the ⋯ menu also has **Export as HTML, with the comments** and **Print with the comments**, which put them in a list under the page. **Download .md** is the file as it is, with them.
