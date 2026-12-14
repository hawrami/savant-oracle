# Confirmation set

Written Fri Dec 11 2026, 23:50 CT, before a repository was chosen.

**Why.** In the first benchmark, reading the whole repository beat RAG-128K on one question type only: whole-repository sets such as "which X have no Y". That rests on 7 questions in one repository, and it was noticed after the results were in. This set tests that one claim again on new questions, and it is reported whichever way it goes.

**Choosing the repository.** The first repository is a Python and SQL-template library. The second has to be a different kind of codebase, so it is a Go one. Take GitHub's Go repositories with an MIT, Apache-2.0 or BSD licence, not archived and not forks, in order of stars. Use the first one where:

1. the packer's default settings give 1.0 to 3.0 million estimated tokens, with nothing dropped for budget, and
2. at least half of those tokens are Go source.

It is pinned to the newest commit on the default branch at the time of choosing.

**Questions.** Twelve whole-repository set questions. Each asks for every member of a set that can only be found by comparing many places. The true set has 2 to 25 members. Each comes from a script over the parsed source, followed by a review of every member by hand. A question is dropped before freezing, never after, if the script and the review can't be made to agree. No Savant or RAG output is looked at while writing them.

**Conditions.** FULL and RAG-128K, one run each, with the same system prompt, task prompt, effort, query expansion, ranking and budget as in the first benchmark. The only code change is that the chunker splits Go files on top-level declarations, as it already did for Python functions and SQL macros. Without that the baseline would be weaker here than before.

**Scoring.** Same as the first benchmark: recall and precision per question, then the mean. The main number is the mean recall difference with a 95% bootstrap interval over questions.

**Not tested here.** Claude Code with grep was not run on this repository.

## RAG with a larger budget

On W1-W7 and on this set, retrieval is also run with a 500K-token budget. Separately, and without calling a model for the answer, the share of true locations inside the retrieved text is measured at 32K, 64K, 128K, 256K, 500K and 1M tokens. That separates "the model never saw it" from "the model saw it and missed it".

## Repeats

W1-W7 on the first repository are run twice more, for FULL and RAG-128K.

## Outcome of the choice

In star order, with the packer's estimated size: awesome-go 0.25M, ollama over budget (files dropped), go 28M, kubernetes 56M, caveman over budget, TypeScript 64M, frp 0.86M, ragflow 21M, hugo over budget, gin 0.31M, fzf 0.67M, **lazygit 2.76M, 71% Go: chosen**. MIT licence, commit `aa9d893321abbbbd5ef1d99ed748b4d42c3345ad`.

## Review before freezing (Dec 11, 23:57 CT)

The sets come from `bench/truth/confirm.py`, which parses the Go files with tree-sitter. Every member of C1-C8 and C11 was looked at with `git grep`, and all held. C1-C7 and C10 were computed a second time with regular expressions only, because the parser reported syntax errors in some files. The two methods agreed except for `instruction.isInstruction`, a one-line interface the regular expressions can't see and which is correct. No question was dropped. "Used" is defined by name in the questions themselves, so a method hidden behind another method of the same name counts as used for every condition.
