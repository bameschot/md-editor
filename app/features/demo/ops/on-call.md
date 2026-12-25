---
order: 2
owner: [Mika, Sam]
review: REVIEW_PAST
tags: [ops]
---
# On call

One person at a time, from Monday to Monday. You carry the phone, not the whole company.

## When it rings

1. Say that you are looking at it, in #incidents.
2. Look at the [status board](status-board.md).
3. If a release went out in the last hour, [roll it back](releasing.md#rolling-back) first and look for the reason later.

```mermaid
sequenceDiagram
    participant Alert
    participant You
    participant Team
    Alert->>You: rings
    You->>Team: "I'm on it"
    You->>You: roll back or fix
    You->>Team: what happened, what we change
```

## Handing over

On Monday at ten. Tell the next person what is still smouldering.
