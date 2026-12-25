---
order: 1
owner: Mika
review: REVIEW_LATER
tags: [ops, release]
---
# Releasing

We release on weekdays, before three o'clock, so that somebody is around if it goes wrong.

## The pipeline

```mermaid
flowchart LR
    merge([Merge]) --> build[Build]
    build --> tests{Tests pass?}
    tests -- yes --> staging[Staging]
    tests -- no --> fix[Fix it first]
    staging --> live([Live])
```

## Before you start

- [x] A test booking on staging goes [all the way](../product/bookings.md)
- [ ] Somebody else has looked at it
- [ ] The [on-call](on-call.md) person knows

## Rolling back

Run `./harbour rollback`. It puts the previous version back in about a minute. Tell people in #releases.

| Step | Who | Takes |
|---|---|---|
| Decide | whoever released | a minute |
| Roll back | on call | a minute |
| Write it down | both | ten minutes |
