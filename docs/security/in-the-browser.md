---
order: 4
tags: [security]
---
# In the browser

## Only the server's own code runs

Every page the server sends carries a content security policy that allows scripts and stylesheets from the server only:

```text
default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline';
img-src 'self' data: blob: https: http:; font-src 'self'; connect-src 'self'; worker-src 'self';
manifest-src 'self'; media-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'none';
form-action 'none'; frame-ancestors 'none'
```

There are no inline scripts, no CDNs and no web fonts. Inline style *attributes* are allowed because the diagram renderer draws with them; style *elements* are not. Pictures from other websites are allowed by the policy, but the editor blocks them per page until you allow them, and the site shows them as links.

Other headers on every answer: `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy` and `Cross-Origin-Resource-Policy: same-origin`, a `Permissions-Policy` that turns off camera, microphone, location, payment and USB, `Cache-Control: no-store` for everything but the app's own files, and HSTS over HTTPS.

## Pages can't carry code

- **HTML in Markdown is shown as text**, never run. Links with `javascript:` and similar addresses are dropped, also when they are spelled with escapes (`javascript\:`). What is nested more than 60 levels deep is shown as it is written.
- **No page can stop your browser** with a few kilobytes that become millions of table cells or thousands of lines in a diagram. Missing table cells are filled in up to 20,000 a page, a paragraph of more than 50 KB is shown as it is written, code is coloured up to 300 KB a page, and a diagram has [a largest size](../using/diagrams.md).
- **Pictures load from picture addresses only.** One that names another address of this server, such as its export, is shown as a link, so that reading a page never starts anything.
- **Uploads are limited** to Markdown pages and PNG, JPEG, GIF, WebP and AVIF pictures, checked by their content, not their name. SVG and HTML can't be uploaded, because a browser would run scripts in them.
- **Files from the repository are served as downloads** (`Content-Disposition: attachment`) under a `sandbox` policy, never as pages. The editor shows pictures through `blob:` addresses it makes itself.

## Requests on your behalf

A request that changes anything must:

- name one of the configured host names in its `Host` header (this blocks DNS rebinding);
- come from the editor's own pages: a matching `Origin`, and a request header (`X-Docs-Editor`) that a form on another site can't send;
- once you're logged in, carry the session's CSRF token, compared in constant time.

The session cookie is `HttpOnly` (out of reach of page scripts), `SameSite=Strict` (never sent by other sites) and, over HTTPS, `Secure` with the `__Host-` prefix (only this exact host gets it). While you [log in at the git host](accounts-and-login.md#logging-in-at-the-host), a second cookie ties the way back to your browser. It has to be `SameSite=Lax`, because the host sends you here; it holds no token, is signed, lasts ten minutes at most, and is worth nothing for anything else. In local mode, on plain-HTTP `127.0.0.1`, it isn't `Secure`, and only the one-time link can start a session.

## One browser, several people

Every API answer names the account it is for. If someone else logs in in the same browser while your page is open, your page starts over as them instead of showing one account's pages with the other's changes.

Data the editor keeps in the browser is kept per account:

- the offline queue (IndexedDB `docs-editor-queue:<account>`) and pictures pasted earlier (`docs-editor:<account>`);
- settings, pins and open tabs are kept on the server, per account, never in `localStorage`, which everyone using the browser shares. A page that closes before the server has them leaves them in its tab's `sessionStorage`, for the next page there, within ten seconds and for the same account. (One exception: the server keeps nothing about viewers, so the list of pages a viewer [follows](../using/reading-the-site.md#whats-new-and-following-pages), and light or dark when they picked one, are in their browser's `localStorage` until they undo it. Logging out leaves them there.)

> [!CAUTION]
> Changes that wait offline are stored in the browser unencrypted. On a shared computer, log out when you're done: logging out tries to send them first, and asks before deleting anything that couldn't be sent.

## Exports

Every HTML export (one page, several pages, or the whole site) carries its own policy:

- the single-file exports allow exactly one script, their search, by its hash;
- the site export allows scripts and pictures from its own files only (`'self'`), its own stylesheet and inline styles, and nothing else: `default-src 'none'`, no forms, no base URL changes.

So an exported page makes no requests to anywhere, and opening one tells nobody that it was read. Search results are built as text, never as HTML, so a page title can't inject anything into them.

## The standalone app

[The editor in your browser](../getting-started/in-your-browser.md) has no server, so nothing above about accounts and the server applies. What protects it:

- **The same policy, as a `<meta>` tag.** A static host such as GitHub Pages sends no security headers, so the page carries the server's Content-Security-Policy itself: scripts only from the app's own files, no inline script, connections only to its own site (plus the `data:` and `blob:` addresses of pictures it shows), no frames, plugins or form posts. It can't stop the page being framed (`frame-ancestors` doesn't work from a `<meta>` tag).
- **Nothing leaves the browser.** There is no account and no API. Pictures from other sites stay blocked in each page until you allow them for that page, as in the editor on the server.
- **Folders only when you pick them.** The editor reaches only a folder you choose, after the browser's own permission prompt, which the browser asks again on later visits.
- **The service worker caches only the app's own files**, and never touches requests to other sites.

> [!WARNING]
> Browser storage isn't encrypted: anyone with access to your browser profile can read it. It is also shared with every page on the same **origin**. On GitHub Pages all of an account's project sites share one origin (`<account>.github.io`), so any page published there could read the pages kept in browser storage. Publish the app only beside pages you trust, which load no scripts from elsewhere, or give it a [custom domain](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site) of its own. The documentation site published beside it runs no script but its own search.

The app's settings and storage use names of their own (`docs-editor:…`), so they never mix with other apps on the same origin. That keeps them apart; it doesn't protect them.
