# Introduction to Hybrid LLM

- **What it is.** A language model generates responses to prompts. This project’s Hybrid Local Language Model Server (`hybrid-llms`) lets a model running on your device work with a cloud model on the same request. [Project overview](../src/hybrid-llms/README.md)

## Benefits of sharing work between models

- **Use fewer cloud calls for routine requests.** With the cascade strategy, the server can return a local answer when the model’s own confidence score meets the threshold. A lower score can trigger a cloud review. Token savings depend on how often the local answer is sufficient. [Cascade implementation](../src/hybrid-llms/src/hybrid.c#L327)
- **Give a draft a second review.** With draft-and-review, the local model writes a first answer. Codex or another configured cloud model checks the draft against the request and can correct errors or fill gaps before you see the result. [Draft review implementation](../src/hybrid-llms/src/hybrid.c#L392)
- **Make long inputs easier to review.** With the compression strategy, the local model can condense a long build log around a question such as “Which step failed?” A shorter summary can reduce the input tokens needed for the cloud response. Keep the original log available to verify details the summary may omit. [Compression implementation](../src/hybrid-llms/src/hybrid.c#L491)

## Use cases in Codex

Start a prompt with `@hybrid`. The default strategy, `auto`, selects `compress` for large inputs and `cascade` for shorter ones. The examples below assume Ollama is the configured local backend.

| Use case | Strategy | How the models share the work | Example Codex prompt |
| --- | --- | --- | --- |
| Rewrite or format text | `local` | Ollama writes the answer locally. | `@hybrid Local only. Turn these meeting notes into three action items.` |
| Explain code or errors | `cascade` | Ollama answers first. A low self-reported confidence score triggers review. | `@hybrid Try locally first. Explain this Python traceback and identify the call that failed.` |
| Summarize long inputs | `compress` | Ollama condenses the material around the question so Codex can answer from the summary. | `@hybrid Summarize this build log. Preserve the first error and the command that failed.` |
| Draft and review | `draft-review` | Ollama writes a draft. Codex checks it against the source material. | `@hybrid Draft release notes from this diff, then check each claim against the changes.` |
| Split planning from writing | `plan-execute` | A named cloud model makes a plan. Ollama follows it to produce the requested text. | `@hybrid Have Claude plan a test checklist for this feature, then have Ollama write it.` |
| Get a second opinion | `cloud` | A named cloud CLI answers the question directly. | `@hybrid Ask Gemini for a second opinion on this API design.` |
