---
order: 1
owner: Noor
tags: [product]
---
# How a booking works

A skipper asks for a berth; the harbour master says yes or no.

```mermaid
stateDiagram-v2
    [*] --> Requested
    Requested --> Confirmed: harbour master agrees
    Requested --> Declined: no berth free
    Confirmed --> Paid
    Paid --> [*]
```

A berth is held for a day after a request. The words are explained in the [glossary](glossary.md).
