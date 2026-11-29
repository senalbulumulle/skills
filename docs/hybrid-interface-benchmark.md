# A proposed benchmark for hybrid interface work

The next decision is whether local design calls improve the interface enough to justify their cost. The existing comparison measures written replies. The live smoke test checks transport and model availability. An end-to-end study would add the missing outcome: what a visitor can accomplish in the built interface. [Model results](interface-model-evidence.md) · [Smoke test](../tools/mcp_smoke.py)

## Compare equivalent builds

1. Prepare a pilot of six fresh briefs spanning booking, browsing and comparison. Give each a primary action, realistic content, a narrow-screen requirement and one failure state. Record required fields and allowed actions before generating any designs.
2. Build each brief twice from identical starter files in separate clean worktrees. Use the same Codex model, instructions, tools and time budget. In one arm Codex works directly. In the other it can call the local model for direction, layout, interaction and critique. Alternate run order and record which calls actually occurred.
3. Assign anonymous identifiers to the builds. Present them in varied order to a reviewer with the brief. Have the reviewer attempt the primary action on desktop, at the brief's phone width and with the keyboard. Preserve screenshots and the interaction trace with each judgement.
4. Compare the paired results per brief. Report improved, tied and regressed cases, including turns spent correcting the local proposal. Repeat borderline cases before changing the default workflow.

| Question | Measurement |
| --- | --- |
| Could a visitor complete the task? | Record pass or fail per input method, plus the first failing step and the state after recovery. |
| Did the implementation preserve the brief? | Count omissions and invented requirements separately. A made-up fare and a missing cancellation status are distinct errors. |
| Did local input improve the design? | Ask the blinded reviewer to pick a build or declare a tie, name a visible design choice, and explain how it supports or hinders the task. |
| What did delegation cost? | Record elapsed time, local calls, truncations, cloud input and output tokens, and repair turns. Separate cold model loads from warm calls. |

The creative-pipeline harness already compares two builds and reports usage, but its default multi-model path includes Gemini and Claude Code. Reusing its measurement conventions would help. Running that default benchmark would change several variables at once. [Harness benchmark and usage accounting](../harnesses/creative-pipeline/README.md)

## Isolate training from retrieval

For a cheaper text-only study, run each fresh brief under four conditions: base model alone, base with the selected example, tuned model alone, and tuned with the same example. Keep the prompt, decoding settings and output limit fixed across each pair. Record the selected example or its absence. Score required-field retention, unsupported additions, and evidence of copying before revealing the model identity. The current comparison script supplies the two model-only conditions. The two reference conditions are proposed extensions. [Paired runner](../mcp/local-ai/ollama-local/training/compare.py) · [Selection logic](../mcp/local-ai/ollama-local/design_reference.py)

Use the results to route individual tasks. A gain in art direction could justify local concept generation even if interaction design requires more repair. Report time or token savings only for the tested workload, alongside completion failures and reviewer ties.
