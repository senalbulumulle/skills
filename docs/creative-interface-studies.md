# How can a small model contribute to a distinctive interface?

- Ask for alternatives that change what visitors see first or how they act. A proof-sheet design could organize workshop sessions like printed samples. A documentary design could lead with a photograph of the press and group sessions around it.
- Compare how easily visitors can find a session and book it. A change of ink color alone says little about that question.

## Worked study — booking a letterpress workshop

- **Observed design decision.** In a live session, Codex asked for a direction and sent the concept back for critique. The proposal put the button beside the date and the time beside the venue. Codex grouped the selected date and time directly above **Book a seat** for mobile. Its effect on booking completion remains unmeasured. [Design task interface](../mcp/local-ai/ollama-local/README.md)
- **Direction to test.** Request a proof-sheet composition and a workshop-floor photograph, each with readable venue and session details. Compare what appears first, the path to a session and which differences survive in grayscale.
- **Layout to test.** At 320 px, show the title, date, time, availability and booking action. Try a three-line title and a sold-out session. Check that each action clearly belongs to one session.
- **Interaction to test.** Have the selected session sell out before confirmation. Use the keyboard to check the message, where focus moves and whether the visitor can choose another time.
- **Critique to test.** Give the model the implemented order of controls and ask where a visitor could book the wrong session. Try to reproduce the mistake before changing the design.

## A second study — a night-sky photo comparison

- **Observed result.** A held-out brief asked for keyboard control of a draggable photo divider. The tuned model suggested zoom. Zoom changes magnification and leaves the divider in place. [Model result](interface-model-evidence.md)
- **Proposed alternative.** Add two labeled buttons that move the divider left or right in steps. Try each button by keyboard and by single tap. Check that both paths reveal the same image regions and that keyboard focus stays visible. W3C treats keyboard access and alternatives to dragging as separate requirements. [W3C keyboard guidance](https://www.w3.org/WAI/WCAG22/Understanding/keyboard.html) · [W3C dragging guidance](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html)
- **Record for either study.** Keep the brief, two distinct compositions, the accepted decision and the browser observation that supports it. Use a screenshot to show content order and a short interaction trace to show whether the visitor completed the task. [Proposed comparison method](hybrid-interface-benchmark.md)
