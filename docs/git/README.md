---
order: 4
tags: [git]
---
# Working with git

The docs editor uses git as its storage and its version control, and keeps git out of your way. Nobody has to type a git command: saving commits, a branch of your own collects your changes, and publishing turns them into one commit on `main`. Underneath, it is ordinary git: every step is a commit, a branch, a merge or a pull request you can see on the host.

## The life of a change

```mermaid
flowchart LR
    edit["You edit a page"] --> commit["Autocommit<br>within ten minutes"]
    commit --> draft["Your draft branch<br>docs/ann-…/2026-12-23"]
    draft -- "backup push,<br>once a minute" --> host[("Git host")]
    main[("main")] -- "Update now" --> draft
    draft -- "Publish:<br>one squash commit" --> main
```

1. **Save.** What you type is written to your working copy a second after you pause (every 5 seconds while you keep typing), and committed ten minutes after the first change. See [Saving and draft branches](saving-and-drafts.md).
2. **Draft branch.** Your first commit starts a branch of your own that collects your changes until you publish them. On a host, it is pushed as a backup.
3. **Stay up to date.** The editor fetches `main` in the background and tells you when others published. **Update now** merges it into your draft; when the same part of a page changed on both sides, you choose what to keep. See [Updates and conflicts](updates-and-conflicts.md).
4. **Publish.** Your draft becomes one commit on `main`, through a pull request on hosts that have them. See [Publishing](publishing.md).
5. **Look back.** Every page's history is its git log: any version can be shown, compared and restored. See [Page history](history.md).

## Opinions it holds

The docs editor makes some choices for you, so that a documentation team doesn't need to know git:

- **Nobody commits to `main` directly.** Changes go through a draft branch, and reach `main` only by publishing.
- **One draft per person at a time.** All your changes, to any number of pages, collect in one branch. Publishing takes all of them.
- **One commit per publish.** The draft's many small autocommits are squashed into one commit on `main`, with a summary you write. `main`'s history reads as a list of published changes.
- **The host's rules apply.** On GitHub, GitLab, Gitea/Forgejo and Azure DevOps, publishing goes through a pull request opened and merged with your own token, so branch protection, required reviews and checks still decide.
- **Last merge wins, with a view.** Two people may change the same page. Whoever updates or publishes second sees the conflict, rendered side by side, and decides.

## Where your work is

| | On your machine | On a server |
|---|---|---|
| Working copy | your own checkout | `data/users/<account>/work` on the server, one per editor |
| Commits as | your git identity | the name and email you registered with |
| Pushes with | your git credentials | your own host token |
| Draft branch | `docs/<you>/<date>` | `docs/<login>-<account hash>/<date>` |
| `main` comes from | your checkout's remote | the server's shared mirror of the host |

| Page | What it covers |
|---|---|
| [Saving and draft branches](saving-and-drafts.md) | autocommits, branch names, backups |
| [Updates and conflicts](updates-and-conflicts.md) | fetching, the upstream banner, the conflict view |
| [Publishing](publishing.md) | the Publish button and its window, discarding changes, asking for a review, and what happens on each kind of host |
| [Page history](history.md) | versions, changes, restoring, deleted pages |
| [Local checkouts](local-checkouts.md) | how local mode shares a checkout with you and your terminal |
| [Git hosts and tokens](hosts.md) | GitHub, GitLab, Gitea/Forgejo, Azure DevOps, a server-hosted repository; token scopes and roles |
| [Working together and offline](working-together.md) | presence, offline changes, and how they are merged |
| [Reviewing a draft](reviewing.md) | the Reviews list, commenting while you read, saying whether it looks good, and what changed in a page |
| [Opening another branch](branches.md) | the branch menu: finding and reading a draft in review, `main` or another branch |
