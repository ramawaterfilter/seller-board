# LLD: `<flow name>`

Copy to `docs/lld/<flow>.md`. Write it from the code, not from memory: every box below names a
real module and function. Use real register IDs only (`engineering/check_register.py` fails on
unknown IDs). Spec: `docs/05_Engineering_Specification.md` <section>.

| | |
|---|---|
| Trigger | <HTTP endpoint / arq task / scheduler / CLI> |
| Contexts | <context list> |
| Register IDs | <CALC / REQ / GV ids this flow implements> |
| Last verified against code | <commit sha, date> |

## 1. Module call graph
```
api/<resource>.py::<handler>
  -> service/<use_case>.py::<function>
       -> domain/<module>.py::<pure function>
       -> repo/<aggregate>.py::<query>
       -> app.<other>.service.<module>::<function>
       -> platform/audit.py::<function>
```

## 2. Sequence (happy path, retry and failure)
```mermaid
sequenceDiagram
    participant C as Caller
    participant A as api/<resource>
    participant S as service/<use_case>
    participant R as repo/<aggregate>
    participant DB as Postgres
    C->>A: <request>
    A->>S: <call>
    S->>R: <read/write>
    R->>DB: <SQL in one transaction>
    alt success
        S-->>A: <result>
        A-->>C: 2xx <body>
    else retryable failure (<which>)
        S->>S: retry <policy, max attempts, idempotency key>
    else domain rule broken
        A-->>C: 422 <CODE> (error envelope)
    end
```

## 3. State machine
```
<state> --<event / guard>--> <state>
```
| From | Event | Guard | To | Side effects (tables, audit) |
|---|---|---|---|---|
| `<state>` | `<event>` | `<condition>` | `<state>` | `<schema>.<table>` |

Terminal states: <list>. States that can never be left: <list>.

## 4. Data touched
| Table | Read / write | Key / idempotency | Lock or isolation |
|---|---|---|---|
| `<schema>.<table>` | <R/W> | `<unique key or content hash>` | <row lock / advisory lock / none> |

## 5. Edge cases found in code
| Case | Where handled (module:function) | Behaviour |
|---|---|---|
| <null or missing input, zero denominator, duplicate delivery, closed period, stale data, concurrent edit> | `<module>::<function>` | <null + flag / 409 / 422 / skip> |

## 6. Errors
| Code | Status | When |
|---|---|---|
| `<CODE>` | <status> | <condition> |

## 7. Tests that cover it
| Test | Covers |
|---|---|
| `api/tests/<context>/<test_file>.py::<test>` | <path / edge case above> |

Gaps (no test yet): <list or "none">.
