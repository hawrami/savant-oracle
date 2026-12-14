### First benchmark (dbt-adapters)

| Question type | Questions | FULL recall | RAG-128K recall | Claude Code + grep recall | FULL precision | RAG-128K precision |
|---|---|---|---|---|---|---|
| All references | 8 | 97% | 98% | 100% (2 of them) | 100% | 100% |
| Impact of a change | 8 | 92% | 96% | 100% (3 of them) | 81% | 87% |
| Cross-language trace | 6 | 96% | 82% | 100% (2 of them) | 91% | 99% |
| Whole-repo sets | 7 | 93% | 38% | 100% (3 of them) | 100% | 64% |
| Planted bugs | 5 | 80% | 70% | 100% (2 of them) | – | – |
| **All** | 34 | 92% | 78% | 100% (12 of them) | 93% | 88% |

Mean recall difference FULL − RAG-128K: +13.9 points (95% bootstrap interval over questions +2.7 to +25.7). Higher on 12, equal on 15, lower on 7 questions.

Whole-repo sets only: Mean recall difference FULL − RAG-128K: +55.1 points (95% bootstrap interval over questions +29.3 to +78.6). Higher on 6, equal on 1, lower on 0 questions.

Everything else: Mean recall difference FULL − RAG-128K: +3.2 points (95% bootstrap interval over questions -6.0 to +13.7). Higher on 6, equal on 14, lower on 7 questions.

Not part of the comparison: the server also lists exact-text matches the model missed. That search was written and adjusted after these runs. Counting its matches gives FULL 95%, RAG-128K 80% recall.

### The 12 questions Claude Code with grep also answered

| Condition | Recall | Precision | Median seconds |
|---|---|---|---|
| FULL | 87% | 91% | 217 |
| RAG-128K | 72% | 83% | 94 |
| Claude Code + grep | 100% | 88% | 55 |

Claude Code: median 13 tool calls and 193,556 input tokens (summed over its turns) per question, one run each.

### Confirmation set (second repository)

| | Questions | FULL | RAG-128K |
|---|---|---|---|
| Recall | 12 | 78% | 27% |
| Precision | 12 | 89% | 55% |

Mean recall difference FULL − RAG-128K: +51.3 points (95% bootstrap interval over questions +28.8 to +73.5). Higher on 10, equal on 2, lower on 0 questions.

Without C8, whose wording is ambiguous: recall full 85%, rag 29%, rag500 43%. Mean recall difference FULL − RAG-128K: +55.5 points (95% bootstrap interval over questions +32.3 to +77.5). Higher on 9, equal on 2, lower on 0 questions.

### A larger retrieval budget (first benchmark, W questions, 7 questions)

| Condition | Recall | Precision |
|---|---|---|
| RAG-128K | 38% | 64% |
| RAG-500K | 61% | 97% |
| FULL | 93% | 100% |

Mean recall difference FULL − RAG-500K: +31.5 points (95% bootstrap interval over questions +12.4 to +53.8). Higher on 5, equal on 2, lower on 0 questions.

### A larger retrieval budget (confirmation set, 12 questions)

| Condition | Recall | Precision |
|---|---|---|
| RAG-128K | 27% | 55% |
| RAG-500K | 40% | 65% |
| FULL | 78% | 89% |

Mean recall difference FULL − RAG-500K: +38.6 points (95% bootstrap interval over questions +17.4 to +60.7). Higher on 9, equal on 2, lower on 1 questions.

### Same model with search tools and a 128K window (SAVANT-GREP, 19 of the 19 whole-repository questions)

| Questions | FULL recall | SAVANT-GREP recall | RAG-128K recall | FULL precision | SAVANT-GREP precision |
|---|---|---|---|---|---|
| First repository (7) | 93% | 97% | 38% | 100% | 100% |
| Second repository (12) | 78% | 98% | 27% | 89% | 96% |
| **Both** (19) | 84% | 98% | 31% | 93% | 98% |

Mean recall difference FULL − SAVANT-GREP: -14.4 points (95% bootstrap interval over questions -28.6 to -3.3). Higher on 1, equal on 10, lower on 8 questions.

Reading by the rule written beforehand: **unclear**.

SAVANT-GREP per answer, median: 12 turns, 26 tool calls, 557,378 input tokens over all turns, 252 seconds without queueing (FULL on the same questions: 340). Answers forced by a limit: 0 of 38. Median over questions of the two-run median: 232 seconds.

With FULL's 14 later repeats on 7 questions averaged in: FULL 82%, FULL − SAVANT-GREP -15.9 points (-29.9 to -4.8), reading **grep wins**. FULL − RAG-128K +51.2 (+34.3 to +67.9).

### Per question

| Question | Truth | full recall / prec | rag recall / prec | rag500 recall / prec | savant-grep recall / prec | grep-agent recall / prec |
|---|---|---|---|---|---|---|
| R1 references | 9 | 100% / 100% | 100% / 100% |  |  |  |
| R2 references | 10 | 100% / 100% | 100% / 100% |  |  | 100% / 100% |
| R3 references | 8 | 100% / 100% | 88% / 100% |  |  | 100% / 100% |
| R4 references | 6 | 100% / 100% | 100% / 100% |  |  |  |
| R5 references | 27 | 93% / 100% | 100% / 100% |  |  |  |
| R6 references | 26 | 81% / 100% | 100% / 100% |  |  |  |
| R7 references | 18 | 100% / 100% | 100% / 100% |  |  |  |
| R8 references | 4 | 100% / 100% | 100% / 100% |  |  |  |
| I1 impact | 4 | 100% / 100% | 100% / 100% |  |  |  |
| I2 impact | 6 | 100% / 60% | 100% / 55% |  |  | 100% / 54% |
| I3 impact | 2 | 100% / 13% | 100% / 50% |  |  |  |
| I4 impact | 8 | 100% / 73% | 88% / 100% |  |  |  |
| I5 impact | 10 | 100% / 100% | 90% / 100% |  |  | 100% / 100% |
| I6 impact | 15 | 53% / 100% | 93% / 93% |  |  |  |
| I7 impact | 4 | 100% / 100% | 100% / 100% |  |  |  |
| I8 impact | 15 | 87% / 100% | 100% / 100% |  |  | 100% / 100% |
| T1 trace | 12 | 92% / 92% | 0% / – |  |  |  |
| T2 trace | 20 | 95% / 100% | 95% / 100% |  |  |  |
| T3 trace | 16 | 94% / 100% | 100% / 100% |  |  |  |
| T4 trace | 23 | 100% / 100% | 100% / 100% |  |  |  |
| T5 trace | 22 | 95% / 96% | 100% / 96% |  |  | 100% / 79% |
| T6 trace | 4 | 100% / 57% | 100% / 100% |  |  | 100% / 43% |
| W1 whole-repo | 10 | 90% / 100% | 40% / 44% | 50% / 83% | 100% / 100% |  |
| W2 whole-repo | 19 | 100% / 100% | 84% / 93% | 89% / 94% | 92% / 100% |  |
| W3 whole-repo | 6 | 100% / 100% | 0% / – | 100% / 100% | 100% / 100% |  |
| W4 whole-repo | 15 | 80% / 100% | 7% / 100% | 33% / 100% | 100% / 100% | 100% / 100% |
| W5 whole-repo | 5 | 80% / 100% | 0% / 0% | 40% / 100% | 90% / 100% | 100% / 100% |
| W6 whole-repo | 6 | 100% / 100% | 33% / 75% | 17% / 100% | 100% / 100% | 100% / 100% |
| W7 whole-repo | 3 | 100% / 100% | 100% / 75% | 100% / 100% | 100% / 100% |  |
| S1 seeded-bugs | 2 | 100% / – | 50% / – |  |  |  |
| S2 seeded-bugs | 2 | 100% / – | 50% / – |  |  |  |
| S3 seeded-bugs | 2 | 100% / – | 100% / – |  |  |  |
| S4 seeded-bugs | 2 | 100% / – | 100% / – |  |  | 100% / – |
| S5 seeded-bugs | 2 | 0% / – | 50% / – |  |  | 100% / – |
| C1 whole-repo | 5 | 0% / – | 0% / – | 0% / – | 90% / 100% |  |
| C2 whole-repo | 15 | 87% / 100% | 87% / 78% | 100% / 83% | 100% / 100% |  |
| C3 whole-repo | 9 | 89% / 89% | 11% / 100% | 22% / 100% | 100% / 100% |  |
| C4 whole-repo | 11 | 100% / 92% | 45% / 28% | 0% / – | 100% / 100% |  |
| C5 whole-repo | 15 | 100% / 94% | 0% / – | 87% / 59% | 100% / 100% |  |
| C6 whole-repo | 14 | 57% / 100% | 36% / 100% | 0% / 0% | 89% / 100% |  |
| C7 whole-repo | 19 | 100% / 100% | 5% / 25% | 47% / 38% | 100% / 100% |  |
| C8 whole-repo | 19 | 5% / 7% | 0% / 0% | 0% / – | 100% / 59% |  |
| C9 whole-repo | 20 | 100% / 95% | 0% / – | 20% / 100% | 100% / 100% |  |
| C10 whole-repo | 23 | 100% / 100% | 78% / 100% | 91% / 98% | 100% / 96% |  |
| C11 whole-repo | 5 | 100% / 100% | 60% / 60% | 100% / 100% | 100% / 100% |  |
| C12 whole-repo | 14 | 100% / 100% | 0% / 0% | 7% / 11% | 100% / 100% |  |

### Citations and latency

| Condition | Runs | Citations returned | Rejected by verifier | Median s | p90 s | Median input tokens |
|---|---|---|---|---|---|---|
| FULL, cold (no cached prefix) | 4 | 57 | 0 (0.0%) | 408 | 962 | 2,806,930 |
| FULL, cached prefix | 42 | 576 | 6 (1.0%) | 191 | 567 | 2,213,580 |
| RAG-128K | 60 | 579 | 1 (0.2%) | 109 | 361 | 115,560 |
| RAG-500K | 19 | 171 | 1 (0.6%) | 253 | 471 | 475,788 |
| SAVANT-GREP | 38 | 696 | 0 (0.0%) | 252 | 534 | 557,377 |
| Claude Code + grep | 12 | 279 | 0 (0.0%) | 55 | 233 | 193,556 |
