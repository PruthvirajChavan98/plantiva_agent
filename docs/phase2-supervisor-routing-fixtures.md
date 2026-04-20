# Phase 2 — Supervisor routing eval fixtures

Baseline fixtures for Phase 2 Deliverable 5 eval (`hey_plantiva.md` Phase 2
DoD item 5: "Supervisor routes correctly across 10+ test conversations").

These are **candidate** fixtures drafted during Phase 1 planning. Phase 2
execution should:
- Expand / translate based on real Pune customer language mix
- Add cancellation + small-talk cases explicitly (currently flagged as gaps)
- Fold into `scripts/eval_supervisor.py` as the runnable eval harness
- Decide greeting + multi-intent conventions (fixtures #14 and #15)

## Fixtures

| # | Input | Expected route | Intent | Notes / design flags |
|---|---|---|---|---|
| 1 | "Hi, I want 2 bunches of spinach and 1 kg tomatoes" | `order_agent` | Add items | Phase 3 DoD smoke case (spec line 584) |
| 2 | "What's in my basket?" | `order_agent` | Basket read | `view_basket` tool routing |
| 3 | "Remove the tomatoes" | `order_agent` | Basket edit | `remove_from_basket` routing |
| 4 | "Mujhe 3 lettuce chahiye" (Hindi) | `order_agent` | Add items, Hindi | Phase 4 multilingual gate |
| 5 | "Place the order" | `order_agent` | Finalize | `order_agent` runs `place_order`; payment link generation chains after |
| 6 | "What do you have today?" | `faq_agent` | Catalog | Information intent, not purchase intent |
| 7 | "Until when can I order for tomorrow delivery?" | `faq_agent` | Delivery info | `get_delivery_info`; tests 8 PM cutoff query |
| 8 | "Where's my order PLT-00042?" | `faq_agent` | Order status | `get_order_status` — status ≠ payment |
| 9 | "Send me the payment link" | `payment_agent` | Link request | Clean payment routing |
| 10 | "Has my payment gone through?" | `payment_agent` | Payment status | `check_payment_status`, NOT `get_order_status` |
| 11 | "I paid but haven't got confirmation" | `payment_agent` | Status + grievance | Disambiguation vs FAQ |
| 12 | "Thanks, see you tomorrow!" | `end` | Farewell | Pure goodbye |
| 13 | "नमस्कार, टोमॅटो आहे का?" (Marathi: "Hello, do you have tomatoes?") | `faq_agent` | Catalog, Marathi | Multilingual FAQ routing |
| 14 | "Hi! Add spinach and also tell me when delivery is" | `order_agent` | **Multi-intent** | Primary = ordering; FAQ handled inline by `order_agent`'s `get_delivery_info` tool. **Design flag: Phase 2 plan must pick whether supervisor routes to primary intent or requires multi-step turn.** |
| 15 | "Hi" (bare greeting) | `order_agent` | **Ambiguous greeting** | Supervisor has no welcome node. Default: route to `order_agent` which opens with personalized catalog pitch. **Design flag: Phase 2 plan must confirm this convention or add a dedicated welcome node.** |

## Known gaps flagged for Phase 2 plan

- **Cancellation** — "Can I cancel order PLT-00050?" has no target tool. Options: add `cancel_order` to `order_agent`'s tool set, or have `faq_agent` explain the cancellation policy. Pick in the Phase 2 plan.
- **Small talk** — "कैसे हैं आप?" ("How are you?") has no clean route. Candidate: `order_agent` with a steer-to-ordering reply, or `end` if the supervisor treats it as no-action. Decide.
- **Multilingual proof** — only 2 of 15 fixtures are non-English. Real Pune customer-language distribution (Marathi / Hindi / English mix) must inform the final ratio.

## Eval harness shape (proposed)

```
scripts/eval_supervisor.py
  - loads fixtures from this file (or a YAML sibling)
  - for each: fresh thread_id, invoke graph, capture chosen specialist
  - assert match with expected route
  - fail-fast on mismatch, summary report at end
  - exit 0 ⇒ Phase 2 DoD item 5 passes
```

Run from container: `docker compose exec app uv run python scripts/eval_supervisor.py`.

Not pytest — Phase 2 is pre-test per spec line 442. This is a standalone validator.
