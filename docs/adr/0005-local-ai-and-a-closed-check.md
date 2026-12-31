# ADR-0005: The AI runs on this computer, and its sentences must be proved

- **Status:** Accepted, 2026-12-30
- **Replaces:** the optional Zhipu AI provider, its key and its consent box

## Context

The owner set three rules: everything is free, the AI always answers from the records, and it may write freely as
long as the check on it is strict. The old check allowed any sentence built from reviewed words and looked for unsafe
ones. Deliberate attacks kept finding false sentences made only of harmless words.

## Decision

1. The model runs in Ollama on the same computer. There is no online provider, key or consent box, because nothing
   is sent.
2. The check is a closed grammar. A sentence is shown only when its whole shape is allowed and every fact in it
   belongs to one record. Anything else is left out, and the reader is told how many sentences were.
3. When nothing can be shown, the app writes the answer from the same records.
4. There is no packaged Mac app. `start.command` opens the app in a browser.

## What was tried

| Option | Result |
|---|---|
| Reviewed words, then a search for unsafe claims | Two rounds of attacks found 29 kinds of false or misleading sentence |
| The model picks record ids and the app writes every sentence | Safe, but the answers read like a table, which the owner did not want |
| A closed grammar over sentences the model writes | 123 of the 126 sentences in the demo recording are kept. A third attack found 12 more kinds. A fourth, with 618,000 generated sentences, found no wrong fact but 10 ways to mislead, mostly in answers the app wrote itself. All are fixed and tested |

## Consequences

- True sentences in an unusual shape are left out. Adding a shape needs a test for what it could wrongly allow.
- English only.
- Without Ollama the answers are plainer, but still complete and from the records.

## Reconsider when

- A sentence that misleads gets through and no change to the grammar stops it. Then the app should write every
  sentence itself.
