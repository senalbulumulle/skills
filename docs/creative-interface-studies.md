# How can a small model contribute to a distinctive interface?

Ask for alternatives whose differences a visitor could see or use. A print-inspired booking page might organize sessions like items on a proof sheet. A documentary approach might lead with a photograph of the press and attach the available sessions to it. These alternatives make different choices about hierarchy. Changing ink colors alone would say little about which design helps someone book.

## Worked study — booking a letterpress workshop

In an earlier live session, Codex requested a direction and passed the resulting concept back for critique. The concept placed the booking button beside the date and the time beside the venue. Codex identified a more useful grouping for mobile: put the selected date and time together directly above **Book a seat**. This was a design decision reached in conversation. Its effect on booking completion remains an open question. [Design task interface](../mcp/local-ai/ollama-local/README.md)

| Stage | Prompt fragment | Evidence to inspect |
| --- | --- | --- |
| Direction | “Explore a proof-sheet composition. Keep the venue and session readable.” Repeat with a workshop-floor photograph as the starting point. | Compare the first visible content and the path to a session. Which choices would still differ in grayscale? |
| Layout | “Place the workshop title, session date, time, availability and booking action at 320 px. A title may wrap to three lines.” | Render a long title and a sold-out session. Confirm that each action belongs unambiguously to one session. |
| Interaction | “The selected session sells out before confirmation. Describe recovery for a keyboard user.” | Exercise that state. Inspect the message, focus destination and whether the visitor can choose another time. |
| Critique | “Here is the implemented order of controls. Identify one place where a visitor could book the wrong session.” | Reproduce the suspected mistake before accepting the proposed change. |

## A second study — a night-sky photo comparison

One held-out brief asked for a keyboard equivalent to dragging a photo divider. The tuned model offered zoom, which changes magnification while leaving the comparison boundary untouched. A concrete design to test is a pair of labeled buttons that move the same divider left or right in steps. Activate each button with the keyboard, then with a single tap. Observe whether both paths reveal the same image regions and whether focus remains visible. W3C addresses keyboard operation and a single-pointer alternative to dragging as separate questions. [Model result](interface-model-evidence.md) · [W3C keyboard guidance](https://www.w3.org/WAI/WCAG22/Understanding/keyboard.html) · [W3C dragging guidance](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html)

For either study, record the brief, two materially different compositions, the accepted decision and the browser observation that justified it. A screenshot can capture hierarchy. A short interaction trace can establish whether a visitor completed the action. Together they give a reviewer something more informative than a preference between two written pitches. [Proposed comparison method](hybrid-interface-benchmark.md)
