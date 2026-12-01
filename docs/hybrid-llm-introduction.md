# Introduction to Hybrid LLM

- **What it is.** A language model generates responses to prompts. This project’s Hybrid Local Language Model Server (`hybrid-llms`) lets a model running on your device work with a cloud model on the same request. [Project overview](../src/hybrid-llms/README.md)

## Benefits of sharing work between models

- **Use fewer cloud calls for routine requests.** With the cascade strategy, the server can return a local answer when the model’s own confidence score meets the threshold. A lower score can trigger a cloud review. Token savings depend on how often the local answer is sufficient. [Cascade implementation](../src/hybrid-llms/src/hybrid.c#L327)
- **Give a draft a second review.** With draft-and-review, the local model writes a first answer. Codex or another configured cloud model checks the draft against the request and can correct errors or fill gaps before you see the result. [Draft review implementation](../src/hybrid-llms/src/hybrid.c#L392)
- **Make long inputs easier to review.** With the compression strategy, the local model can condense a long build log around a question such as “Which step failed?” A shorter summary can reduce the input tokens needed for the cloud response. Keep the original log available to verify details the summary may omit. [Compression implementation](../src/hybrid-llms/src/hybrid.c#L491)
