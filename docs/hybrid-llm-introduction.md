# Introduction to Hybrid LLM

- **What it is.** A language model generates responses to prompts. This project’s Hybrid Local Language Model Server (`hybrid-llms`) lets a model running on your computer work with a cloud model on the same request. [Project overview](../src/hybrid-llms/README.md)
- **How they share the work.** In the draft-and-review strategy, the local model writes a first answer. The server sends the request and draft to a cloud model for review. You receive the resulting answer. [Request handling](../src/hybrid-llms/src/hybrid.c)
- **Why start locally?** The project aims to reduce cloud token use. With the cascade strategy, a local answer that meets the confidence threshold can finish the request. A lower-confidence answer can trigger a cloud call. Actual savings depend on how often requests need that second step. [Routing strategies](../src/hybrid-llms/src/hybrid.c)
