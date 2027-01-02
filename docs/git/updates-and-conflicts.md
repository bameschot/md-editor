---
order: 2
tags: [git]
---
# Updates and conflicts

## Hearing about changes on `main`

While you have the editor open, it fetches the upstream repository in the background, every five minutes by default (`fetch_interval`). On a server, the fetch also checks again what your token may do on the host. When others published, a banner below the top bar says who, and how many pages, with **Update now**.

On a server the editor calls `main` *the published version*, or *what everyone sees*. In [your own checkout](local-checkouts.md) branches go by their own names.

When a page you have open changed on `main`, the editor says so. **Check for updates**, under **Details** in the Publish window, fetches right away.

## Updating

**Update now** merges `main` into your draft branch:

- When your changes and the ones on `main` touch different files or different parts of a page, the merge is made at once, as a merge commit on your draft.
- When the same part of a page changed on both sides, **nothing changes yet**. The merge is worked out first, without touching your working copy (`git merge-tree`), and the conflict view opens.

Publishing always updates first, so you meet conflicts before your change reaches `main`, never after.

## The conflict view

The conflict view merges each page by Markdown block (a paragraph, a list, a table, a code block, a diagram) rather than by line:

- What changed on one side only is taken as it is.
- For every block that both sides changed, the two versions are shown side by side, rendered, diagrams too. Choose for each:

| Choice | Keeps |
|---|---|
| **Use yours** | your version of the block |
| **Use the published version** | the version on `main` |
| **Use both** | yours, then the published one |
| **Edit…** | what you write, starting from yours |

- **Show the version before both** adds the common original, to see what each side changed.
- A picture that changed on both sides, or a page that one side deleted and the other changed, is a choice between the two.
- [Comments](../using/comments.md) are never a choice: those of both sides are kept.

The same view opens when [somebody else changed your draft](publishing.md#when-others-change-your-draft) in the same places as you did. It has their name then, where it says *published* here.

**Finish update** makes one merge commit with your choices. Until then your working copy is untouched, so you can keep typing, and autocommits go on. **Not now** closes the view and leaves a banner to come back to it.

```mermaid
sequenceDiagram
    participant You
    participant Editor
    participant Main as main
    Editor->>Main: fetch
    Main-->>Editor: Bo changed setup.md
    Editor->>You: banner: Update now
    You->>Editor: Update now
    Editor->>Editor: work out the merge (nothing changes yet)
    alt no overlap
        Editor->>Editor: merge commit on your draft
    else same block changed on both sides
        Editor->>You: conflict view
        You->>Editor: choose per block, Finish update
        Editor->>Editor: one merge commit
    end
```

## When nobody updates

Nothing forces an update. You can keep working on an older `main` for as long as you like; the banner stays. Publishing brings `main` in first, so the conflict view appears then, if it is needed.
