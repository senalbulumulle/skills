# A proposed benchmark for hybrid interface work

- **Research question.** Does asking a local model for design help improve what visitors can accomplish enough to justify the extra work?
- **Evidence so far.** The model comparison evaluated written replies. The live smoke test checked communication and model availability. The proposed study would measure outcomes in built interfaces. [Model results](interface-model-evidence.md) · [Smoke test](https://github.com/senalbulumulle/skills/blob/50d4b91fd55d92a932ad380ef4d7913d31c93bf6/tools/mcp_smoke.py)

## Compare equivalent builds

- **Prepare six fresh briefs** spanning booking, browsing and comparison. Give each a primary action, realistic content, a narrow-screen requirement and one failure state. Record required fields and allowed actions up front.
- **Build each brief twice** from identical starter files in separate clean worktrees. Keep the Codex model, instructions, tools and time budget fixed. In one build Codex works directly. In the other it can ask the local model for direction, layout, interaction and critique. Alternate the run order and log actual calls.
- **Review anonymously.** Give each build an anonymous identifier. Vary the order and give the reviewer the brief. Have them try the primary action on desktop, at the specified phone width and with the keyboard. Save screenshots and an interaction trace with each judgment.
- **Measure task completion.** Record pass or fail for each input method, the first failing step and the state after recovery.
- **Check requirements.** Count omissions and invented requirements separately. A missing cancellation status and a made-up fare are different errors.
- **Judge design quality.** Ask the reviewer to pick a build or declare a tie and name a visible choice that helped or hindered the task.
- **Measure cost.** Record elapsed time, local calls, truncated replies, cloud input and output tokens, and turns spent correcting proposals. Track cold model loads separately from warm calls.
- **Compare results per brief.** Report improvements, ties and regressions. Repeat borderline cases before changing the default workflow.
- **Reuse existing measurements.** The creative-pipeline harness compares two builds and reports usage. Its default comparison also involves Gemini and Claude Code, which would change several variables in this study. [Harness benchmark and usage accounting](../harnesses/creative-pipeline/README.md)

## Isolate training from retrieval

- **Cheaper text-only study.** Test each fresh brief four ways. Run the base and tuned models first without a reference example, then with the same selected example.
- **Controls.** Keep the prompt, decoding settings and output limit fixed within each pair. Record which example was supplied or that none was used.
- **Scoring.** Before revealing model identity, count required fields retained, unsupported additions and copied details. The existing script covers both model-only runs. The two runs with examples are proposed extensions. [Paired runner](../mcp/local-ai/ollama-local/training/compare.py) · [Selection logic](../mcp/local-ai/ollama-local/design_reference.py)
- **Interpretation.** Evaluate each task separately. For example, local concept generation could help even if interaction design takes more repair. Report time or token savings only for the tested workload, alongside completion failures and reviewer ties.
