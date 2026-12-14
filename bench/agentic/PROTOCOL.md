# SAVANT-GREP: the same model with search tools instead of the whole repository

Written Sat Dec 12 2026, before the first scored call.

**Why.** FULL beat retrieval on questions about a whole repository (W1-W7 and the confirmation set C1-C12). Retrieval is a weak opponent for such questions: one ranked cut of the code, with no second look. Claude Code with grep found everything on the three W questions it was given, but it is another model. This condition asks what is left of FULL's advantage when the same model may search as often as it likes in a small window.

**Held equal to FULL.** Model `subq-savant-1.4`, reasoning effort high, question text, rules for the answer, answer schema, citation checker, scorer (`bench/score.py`) and the frozen truth. The tools see exactly the files FULL sees, with the same redactions.

**Tools** (`bench/search_tools.py`). Read-only, over the packed files in memory: `list_files`, `grep` (regular expressions, globs, context, multi-line, modes for lines, files, counts and distinct matches), `count_words` (how often each of up to 1,000 names occurs, which replaces the `xargs grep -c` a coding agent would run in a shell) and `read_file` with line ranges. Results come in pages of about 10K tokens. A regular expression may run for 20 seconds per call.

**Window and limits** (`bench/savant_grep.py`). The conversation is held under 128K tokens: past 115K estimated tokens the oldest tool outputs are removed until it is at 75K, and the model is told so and asked to keep notes. Its own earlier reasoning is sent back, as the API provides it. 80 turns with up to 12 tool calls each, and 6M input tokens summed over the turns, more than twice what FULL reads. A question that reaches a limit gets one forced final answer, which counts like any other. The final answer is always a separate request with FULL's answer schema.

**Development.** The loop was tried only on R1, I3 and T6 of the first benchmark and on two Python libraries (pydantic, mcp). On the two libraries the answer was known from a script. Two messages to the model were reworded on the way (how globs are anchored, and how to end the search). The limits were not changed. It was not run on any W or C question before this file was frozen, and it is not changed afterwards.

**Order and time.** One random order, the same for every repeat (seed 20261212): W5 C5 C6 C7 W4 W2 W1 C2 C1 W7 C8 C11 C12 C3 W3 C4 W6 C10 C9. Three questions at a time. No question starts after 21:50 CT, questions still running at 22:15 are asked for their final answer, and no request starts after 22:30. The number of finished questions is reported. A question that fails for a technical reason (API error, output limit, invalid JSON) is tried up to three times. A second repeat starts after the first has finished, if time is left, and is scored only if it covers every question the first one did. An incomplete second repeat is reported as such and left out of the scores.

**Scoring.** Recall and precision per question as before, repeats averaged within a question. The main number is the mean over the finished questions of FULL recall minus SAVANT-GREP recall, with a 95% bootstrap interval over questions. FULL's repeats are averaged too, where they exist when this is scored.

**Reading, fixed beforehand.**

| Result | What will be said |
|---|---|
| FULL ahead by 15 points or more, interval above zero | **Long context needed**: with the same model, searching in a small window does not match reading everything, on these questions |
| Difference under 15 points, interval includes zero | **Parity**: no recall advantage over the same model with search tools was shown. The claim is then limited to fixed retrieval, and to one request instead of many turns if the time and token numbers support that |
| SAVANT-GREP ahead by 15 points or more, interval below zero | **Grep wins**: for these questions a search loop is the better tool, and the README says so at the top |
| Anything else | **Unclear**: direction and interval are given, without a claim of a difference |

The result is reported next to FULL whichever way it goes, with precision, time, tokens and the number of forced answers. The earlier Claude Code result stays in every text.
