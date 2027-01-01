# Docs editor

Docs editor is a web editor for documentation that lives in a git repository as plain Markdown files. You read the repository as a documentation site, press **Edit** to change a page, and the editor takes care of git for you: it saves your work as commits on a draft branch of your own, keeps you up to date with `main`, helps you resolve conflicts, and publishes your changes when you're ready.

The repository stays the product. It is folders of `.md` files and pictures that read just as well on GitHub, GitLab or in any other editor, without the docs editor.

> [!NOTE]
> This site is itself a folder of Markdown files, built with the docs editor's own **Download as HTML** export. What you're reading is exactly what that button makes.

## What you can do with it

- **Read** the repository as a site with navigation, a table of contents on each page, search, tags, and a list of the pages that link to each one. See [Reading the site](using/reading-the-site.md).
- **Write** in the finished page, as in Word ([the Visual view](using/visual-view.md)), or with a Markdown editor that completes as you type, formats tables, pastes from Word and Google Docs, and draws [Mermaid diagrams](using/diagrams.md) offline. See [Writing and editing](using/writing.md).
- **Present** any page as slides, or write without distractions in focus mode. See [Presenting and focus mode](using/presenting-and-focus.md).
- **Work with git without typing git**: automatic commits, a draft branch per person, updates from `main`, a conflict view that works by Markdown block, page history, and one-click publishing through a pull request. See [Working with git](git/README.md).
- **Share** pages as HTML, PDF or Markdown, or the whole site as static pages with search. See [Exporting, printing and sharing](using/export-and-print.md).

## Two ways to run it

```mermaid
flowchart LR
    subgraph local [On your machine]
        you["You"] --> l["Docs editor<br>127.0.0.1"] --> co["Your git checkout"]
        co -- "your git credentials" --> r1["Remote"]
    end
    subgraph server [On a server, for a team]
        a["Ann"] & b["Bo"] --> s["Docs editor<br>HTTPS"]
        s --> wa["Ann's working copy"] & wb["Bo's working copy"]
        wa -- "Ann's login" --> r2["GitHub, GitLab,<br>Gitea, Azure DevOps"]
        wb -- "Bo's login" --> r2
    end
```

- **[On your machine](getting-started/run-on-your-machine.md):** point it at a checkout you already have. Nobody else can reach it, and git runs as you.
- **[On a server](getting-started/run-a-server.md):** a team logs in with their accounts at the git host: with a button, or a token. Each editor gets a working copy of their own on the server, and nobody sees anyone else's work before it is published.

The server is Python's standard library and `git`, nothing else: no packages to install, no database, no build step.

For a tour with pictures, and a piece to try, see **[what it does](https://bameschot.github.io/md-editor/features/)**.

Or skip the server: **[the editor in your browser](getting-started/in-your-browser.md)** keeps pages in the browser or in a folder on your disk, with no git and nothing to install. It installs as an app and works offline.

## Where to go next

| If you want to… | Read |
|---|---|
| try it on a repository you have | [Run it on your machine](getting-started/run-on-your-machine.md) |
| try the editor with nothing to install | [Use it in your browser](getting-started/in-your-browser.md) |
| set it up for a team | [Run a server](getting-started/run-a-server.md) |
| set it up and look after it, in any situation | [Setup and operations guide](operations/README.md) |
| learn the editor | [Using the editor](using/README.md) |
| organise a documentation repository | [The documentation repository](repository/README.md) |
| understand what happens in git | [Working with git](git/README.md) |
| review how it keeps tokens and people's work safe | [Security](security/README.md) |
| look up a setting or a command | [Reference](reference/README.md) |
