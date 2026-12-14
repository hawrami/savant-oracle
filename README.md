# Savant Oracle

An MCP server and Claude Code plugin that lets a coding agent ask one question about a **whole repository** and get back `file:line` citations that were checked against the files.

It packs every text file of the repository, up to about 3.6 million tokens, into a single request to [SubQ Savant](https://subq.ai), which has a 4M-token window. There is no index to build and no retrieval step.

**How well does it work?** On 19 questions such as "which functions does nothing call?", in two repositories:

| Same model, three ways to read the code | Share of the answers found |
|---|---|
| Search tools, as many rounds as it wants, 128K window | **98%** |
| **Savant Oracle: the whole repository in one request** | **84%** (82% with [later repeats](#does-it-take-a-long-context-or-just-better-searching)) |
| Retrieval picks 128K tokens of code once | 31% |

So one request over everything found far more than one round of retrieval, but **an agent that can keep searching did better still**. Claude Code with grep also found everything on the three of these questions it was given, and it was much better at [finding bugs](#finding-bugs-in-unmodified-code). If you need the most complete list, let your agent search. [The benchmark](#benchmark) has every number, good and bad.

## What it's for

- **One call instead of a search.** Your agent asks once and gets a finished answer. The search agent above took a median of 12 to 13 rounds and 26 to 27 tool calls per question.
- **Little to read.** A complete result was about 2,800 tokens (median, [estimated](results/reading.json)). The search agent read about 49,000 tokens of search output to get there. A subagent that does the searching keeps that out of your main conversation too.
- **A second opinion.** It doesn't depend on which searches the agent thought of. It also makes mistakes of its own, so treat the two as a check on each other.
- **Checked citations.** Every quoted line is looked up in the file by code before your agent sees it.

It isn't faster or lighter than searching. On these questions it took a median of 340 seconds against 232 (averaged over two runs), and read 2.2 to 2.8 million input tokens per question (mostly cached) against about 560,000.

## Install

You need [uv](https://docs.astral.sh/uv/) and a SubQ API key from [console.subq.ai](https://console.subq.ai/api-keys).

```sh
export SUBQ_API_KEY=...
```

**Claude Code**, inside a session:

```
/plugin marketplace add hawrami/savant-oracle
/plugin install savant-oracle@savant-oracle
```

or from the shell:

```sh
claude plugin marketplace add hawrami/savant-oracle
claude plugin install savant-oracle@savant-oracle
```

**From a clone**, without installing anything into Claude Code:

```sh
git clone https://github.com/hawrami/savant-oracle
claude --plugin-dir ./savant-oracle
```

**OpenCode and other MCP clients:** see [docs/opencode.md](docs/opencode.md).

Then ask your agent something like *"Use the oracle to find everything that depends on X before you rename it."* The bundled [skill](skills/savant-oracle/SKILL.md) also tells Claude Code when to reach for it unprompted.

## Tools

| Tool | What it answers |
|---|---|
| `oracle_impact` | What must change with this rename, signature change or removal, and what would break? |
| `oracle_trace` | Where is this symbol, column, config key or env var defined, written, renamed, passed and read, in flow order? |
| `oracle_ask` | Any question about the whole repository |
| `oracle_find_bugs` | Which files disagree with each other? A second opinion, [not the best way to find bugs](#finding-bugs-in-unmodified-code) |
| `oracle_load` | What would be sent, how large is it, and what was left out? Sends nothing. |

Each answer has `citations` (path, lines, quote, why), `uncited_mentions` (exact-text matches for the names you asked about that the model did not cite), `uncertain` (what the model couldn't settle), `rejected_citations`, `coverage` (what was excluded) and `usage`.

All five are read-only. The oracle never runs code, edits files or executes anything a model returns. Your agent does the editing.

## How it uses Savant

```
coding agent ──MCP──► savant-oracle
                       ├─ pack      git-aware, sorted, every line numbered, secrets masked
                       ├─ snapshot  fixed prefix + <updates> for files edited since
                       ├─ Savant    system prompt + whole repo + task, strict JSON schema, streamed
                       └─ verify    each quote must be found at the cited lines, or it is dropped
```

- **One request holds everything.** The message is `<repository>` with every file, then a short `<task>`. The benchmark repository is 2,183 files and about 2,213,500 prompt tokens as counted by the API.
- **The prefix is cached.** All five tools share one system prompt, one schema and one byte-identical repository block, and only the task at the end differs. On a follow-up question 2,213,376 of about 2,213,480 input tokens came from the cache.
- **Edits don't break the cache.** When the agent changes files, the original block stays as it was and the new versions are appended in an `<updates>` section. Once changes pass 10% of the repository or 150K tokens, it packs again.
- **Citations are checked by code, not by the model.** Every item must carry a quote copied from the file. The verifier looks for it at the cited lines, corrects the line number if the quote is unique nearby, and drops it otherwise. Rejections are counted and returned.
- **A plain text search backs up the model.** Over millions of tokens, Savant sometimes skips a literal match. The server searches the same files for the names in your request and lists any line the answer didn't cite.
- **Line numbers cost about 20% more tokens** (256,988 against 213,239 on the `dbt-postgres` package). They are what makes exact citations possible.
- **Rate limits are handled.** Large requests are spaced to stay inside 5M input tokens per minute, and busy or cut-off responses are retried.

## Benchmark

**What was compared.** The same questions went to:

- **FULL:** this tool. The whole repository in one Savant request.
- **RAG-128K:** the same model, prompts and effort, but Savant sees only what retrieval picked. The pipeline splits code on functions and macros, ranks with BM25 plus code embeddings, lets Savant write 12 search queries per question, and fills a 128K budget.
- **SAVANT-GREP:** the same model, effort and answer format with search tools (list files, regular-expression search, word counts, read lines) and a conversation held under 128K tokens. It may take up to 80 rounds. Run on the 19 whole-repository questions only.
- **Claude Code + grep:** Claude Code (Opus 5.5) with its ordinary search and read tools and no plugin, on 12 of the questions, drawn at random. It is a different model, so this compares tools, not context sizes.

**How the questions were made.** There are 34, on [dbt-adapters](https://github.com/dbt-labs/dbt-adapters) at a pinned commit: 2,183 files, 2.2M tokens, Python and SQL templates. The right answers come from static analysis, exhaustive search and review by hand, and for five questions from bugs planted on purpose. None come from a model's answers to them. Questions and answers were frozen before any run ([hashes](bench/questions/FILES.sha256)), and none was changed or dropped afterwards.

**Recall: the share of true locations found**

![Recall by type of question](results/recall.png)

| Type of question | Questions | FULL | RAG-128K | Claude Code + grep |
|---|---|---|---|---|
| All references to X | 8 | 97% | 98% | 100% (2 questions) |
| Impact of changing X | 8 | 92% | 96% | 100% (3) |
| Trace X across languages | 6 | 96% | 82% | 100% (2) |
| **Whole-repo sets: which X have no Y** | 7 | **93%** | **38%** | 100% (3) |
| Planted bugs | 5 | 80% | 70% | 100% (2) |
| All | 34 | 92% | 78% | 100% (12) |

**What it shows**

- **Whole-repo sets are the only clear win over retrieval:** 55 points more recall (95% interval 29 to 79). That rests on 7 questions in one repository, so it was [tested again on another](#does-it-hold-on-another-repository). It is not a win over searching: see the next section.
- **On everything else, FULL and RAG-128K can't be told apart:** 3 points apart (interval -6 to +14).
- **Claude Code with grep did better than both.** On its 12 questions, recall was 100% for grep, 87% for FULL and 72% for RAG-128K, and the median time was 55, 217 and 94 seconds. That includes three of the whole-repo sets.
- **Precision,** the share of cited locations that are right, was 93% for FULL and 88% for RAG-128K. On the 12 shared questions it was 91% for FULL and 88% for grep, too close to call.

### Does it take a long context, or just better searching?

On these questions, better searching is enough. To find out, the same model got search tools and a 128K window on all 19 whole-repository questions, 7 on dbt-adapters and 12 on a second repository described [below](#does-it-hold-on-another-repository). The limits, the order of the questions and how each outcome would be read were written down first ([protocol](bench/agentic/PROTOCOL.md)).

![Whole-repository questions on both repositories](results/whole_repo.png)

| | FULL recall | SAVANT-GREP recall | RAG-128K recall | FULL precision | SAVANT-GREP precision |
|---|---|---|---|---|---|
| dbt-adapters (7) | 93% | 97% | 38% | 100% | 100% |
| lazygit (12) | 78% | 98% | 27% | 89% | 96% |
| **Both (19)** | **84%** | **98%** | **31%** | 93% | 98% |

- **The search agent found 14.4 points more** (95% interval 3.3 to 28.6). It was ahead on 8 questions, level on 10 and behind on 1.
- **By the rule written beforehand this counts as "unclear",** because "grep wins" needed 15 points. The whole interval is on the search agent's side, so the fair summary is that it did better.
- **With FULL's later repeats the same rule reads "grep wins".** FULL was run twice more on the seven dbt-adapters questions after this had been scored. Averaging those runs in puts FULL at 82% and the gap at 15.9 points (4.8 to 29.9). The lead over RAG-128K stays large, at 51 points (34 to 68).
- **Two questions make up most of the gap:** one FULL gave up on, and one with ambiguous wording, both described below. Without them the search agent is still ahead, by 5.2 points (1.2 to 10.1). That cut was made after seeing the results.
- **Time and tokens per question, median:** FULL 340 seconds and one request of 2.2 to 2.8M input tokens. SAVANT-GREP 232 seconds (average of its two runs) and 557,000 input tokens over 12 to 13 rounds. FULL was faster on 8 of the 19.
- **Giving up:** FULL answered 1 of 19 with nothing, SAVANT-GREP none of 38 (each question was run twice). No SAVANT-GREP answer was cut short by a limit. In one of its two runs of the ambiguous question it took the other reading and listed 221 keys, which is complete on that reading but mostly wrong on ours. That is counted in its precision.

### Why retrieval falls short

This is how much of the answer retrieval puts in front of the model, measured without asking a model to answer:

![Share of true locations inside the retrieved text, by budget](results/coverage.png)

For ordinary questions 128K is plenty. For whole-repo sets on dbt-adapters it holds only 47% of the answer. With a 500K budget it holds 95%, but recall still reached only 61%, against 93% for FULL. On lazygit the same budgets hold 63% and 82%. One slice of the code, picked once, can't show that something is missing. In some retrieval runs the model said so and declined to answer, which is the right response but scores zero here. With the same window, the search agent could look up every candidate, and that closed the gap.

### Does it hold on another repository?

The gap to retrieval does, with a smaller score for FULL. The whole-repo result was noticed after the first runs, so it was tested again on 12 new questions about [lazygit](https://github.com/jesseduffield/lazygit) (Go, 2.8M tokens). The rule that picked the repository was written down first, and the questions and answers were frozen before any run ([protocol](bench/confirm/PROTOCOL.md)). The protocol named the claim to retest but set no target size for it.

| 12 lazygit questions | FULL | SAVANT-GREP | RAG-128K | RAG-500K |
|---|---|---|---|---|
| Recall | 78% | **98%** | 27% | 40% |
| Precision, where anything was cited | 89% | 96% | 55% | 65% |
| Questions answered with nothing | 1 | 0 | 3 | 3 |

FULL found 51 points more than RAG-128K (95% interval 29 to 74) and 39 more than RAG-500K (17 to 61). **Claude Code with grep was not tested on lazygit.** On dbt-adapters it answered all three whole-repo questions it was given perfectly.

Two of the twelve went badly for FULL:

- **It gave up on one, for a false reason.** Asked for unused translation strings, it answered that the repository it was given was missing many Go files. All 1,562 were there. RAG gave the same kind of answer, but in its case it was true. Both score zero. SAVANT-GREP found all five in one run and four in the other.
- **One question was badly worded.** "Present in every translation file except ru.json" was meant to find gaps in the Russian file. FULL and both RAG runs read it as "leaving ru.json aside", which is a fair reading. The protocol doesn't allow dropping a question after freezing, so it counts above. SAVANT-GREP read it as intended in one run, and in the other listed all 221 keys of the other reading, which include the right ones. Without this question, recall is 85% for FULL, 98% for SAVANT-GREP, 29% for RAG-128K and 43% for RAG-500K. On the other reading FULL listed only 55 of 221 keys: long lists are a weak spot.

### Finding bugs in unmodified code

Here too, a coding agent did better, by a wide margin. Each approach looked for cross-file mismatches in four dbt adapter packages (BigQuery, Snowflake, Athena, Redshift), once per package, in code nobody had altered. The comparison and the rules for labelling were written first ([protocol](bench/bugs/PROTOCOL.md)).

| | Findings | Real bugs | Share real | Real bugs only it found | Time per package |
|---|---|---|---|---|---|
| FULL: whole repository | 24 | 14 | 58% | 3 | 17–28 min |
| AREA: the same model, given only the package | 29 | 15 | 52% | 4 | 7–26 min |
| RAG-128K | 16 | 6 | 38% | 1 | 4–23 min |
| Claude Code, own search tools | 77 | **68** | **88%** | **50** | 3–5 min |

- **Seeing the whole repository didn't help.** The package alone gave as many real bugs. If you use `oracle_find_bugs`, treat it as a second opinion: Claude Code also found 11 of its 14 real bugs and missed 3.
- **Most findings that weren't real were harmless:** the mismatch was there, but we couldn't show that it does damage. Only 4 of the 113 different findings were false claims, one each from FULL and RAG-128K and two from AREA.
- **How they were checked.** Each was checked by reading the source, and 15 of the 76 real bugs were also reproduced [locally](bench/bugs/confirm_dbt.py) on the unmodified code. None was confirmed on a live warehouse. A quick search found 18 of the 76 already reported to the project.
- **Who judged.** An AI agent, from the same model family as Claude Code. It didn't know where a finding came from until all labels were fixed, except for the AREA answers, which it had read earlier. The evidence for every label is in [`findings.yaml`](bench/bugs/findings.yaml).

### Where it failed

- **It misses literal matches in long input.** Asked to rename `is_dynamic_table`, FULL cited 8 of 15 places and skipped 7 that a plain search finds. This is why every answer also comes with `uncited_mentions`. That search was added and adjusted after these runs, so it isn't counted above.
- **It found neither planted bug in one of five packages.** Grep found both, RAG-128K one. The other eight were all found.
- **It over-reports on some changes.** On one rename, only 13% of the cited locations needed an edit.
- **As a help with a plain rename it made no difference.** Claude Haiku 5.5 did the same tricky rename four times with the plugin and four times without. All eight passed, and it called the oracle in only one of the four runs where it could. That run took 1,095 seconds, 706 of them waiting for our rate limit; the other seven took 38 to 59.

### Speed

| | Median | Range |
|---|---|---|
| FULL, 29 questions, repository already cached | 141 s | 70 to 441 s |
| FULL, searching a package for planted bugs, 5 questions | 962 s | 612 to 983 s |
| FULL, searching a package for real bugs, 4 packages | 1,338 s | 1,000 to 1,680 s |
| FULL, 12 whole-repo questions on lazygit (2.8M tokens, some not cached) | 440 s | 50 to 567 s |
| RAG-128K, all runs | 109 s | |
| SAVANT-GREP, 19 whole-repo questions on both repositories, 38 runs | 252 s | 32 to 1,014 s |
| Claude Code + grep, 12 questions | 55 s | |

Times are per request, without time spent waiting for our own rate limits. Other jobs were sharing the account, so a quiet account may be faster. About 1% of FULL's citations were rejected by the verifier (6 of 633).

### Fine print

- The demo video asks a version of question W6, which FULL answered completely in all three of its runs. Other questions went less well: W5 swung between 20% and 80%.
- **A mistake we corrected.** On one dbt-adapters question (W2) the retrieval baseline had searched with the placeholder words "q1" and "q2" instead of 12 real queries. A review found this on December 13. We fixed the check, had the queries written again and repeated W2's four retrieval runs. RAG-128K went from 11% to 84% on W2, from 27% to 38% on the seven questions and from 27% to 31% on all 19. The [faulty runs](results/w2_faulty_rag.jsonl) are kept. All 45 other questions had 12 real queries. The four RAG runs in the bug-finding test did not save their queries, so the same fault can't be ruled out there.
- **Two frozen files changed after the runs,** so `sha256sum -c` reports them in `bench/agentic/` and `bench/bugs/`. `bench/score.py` got the line on later repeats and a way to run without the repositories; how an answer is scored is the same. `bench/bugs.py` got the check on search queries. The versions that match the hashes are in the [first commit](https://github.com/hawrami/savant-oracle/tree/eee6fd7).
- Each question was run once, except that RAG-128K ran the dbt-adapters whole-repo sets three times and SAVANT-GREP ran all 19 twice. The average is used.
- FULL was run twice more on the seven dbt-adapters whole-repo sets after everything else was scored. Mean recall was 93%, 84% and 90% in the three runs, 89% overall. The tables keep the first run (93%), and the [comparison with searching](#does-it-take-a-long-context-or-just-better-searching) shows what the repeats change. [Answers](results/w_repeats.jsonl)
- SAVANT-GREP was tried out on three of the first 34 questions (R1, I3, T6) and on two Python libraries, never on the 19 it was scored on. Each of its requests could write up to 128K tokens, against 250K for FULL on lazygit.
- One RAG-128K trace question returned an empty answer although all 12 true locations were in its context. It's scored as 0%, which accounts for the whole gap in that row.
- The first planted-bug question hit the 128K output limit, so those five questions ran with a 250K limit in both conditions. It was then sent twice by accident, and the first complete answer counts.
- An exploratory run on `dbt-spark` came before the bug-finding test and isn't in its table: 5 findings, 4 of them real ([local check](bench/bugs/confirm_spark.py)).
- The bug-finding protocol also planned a low-effort run of FULL. It was not done.
- Precision isn't given for planted bugs, because the other defects reported may be real.
- The same AI agent built the tool, wrote the questions and reviewed the answers. Per-question scores are in [`results/tables.md`](results/tables.md), everything needed to check them is in [`bench/`](bench/), and every answer is in [`results/`](results/).

## What is sent, and where

Each question sends the text of your repository to `api.subq.ai` over HTTPS. It goes nowhere else, and there is no telemetry. **If you may not share the code with SubQ, don't use this on it.** See [SubQ's terms](https://subq.ai) for how they handle inputs.

Never sent: anything git ignores, symlinks, binaries, and credential files such as `.env`, `*.pem`, `id_rsa`, `.npmrc` or `credentials.json`, even if you force-include them. Lockfiles, vendored, generated, minified and very large files are skipped unless you ask for them.

Secrets inside the remaining files are masked before anything is sent or cached: known token formats, private keys, passwords in URLs, secret-looking assignments and long random strings. Masking never changes line numbers. It is pattern matching, so **it will miss some secrets**, especially short or ordinary-looking passwords, and it sometimes masks harmless strings. Run `oracle_load` first to see exactly what would be masked and skipped.

Nothing is dropped silently. Every excluded file is reported with its reason, and an answer's `coverage` repeats the counts. If a repository is over budget, data files go first, then docs, then tests, and each one is listed. If it still doesn't fit, the tool refuses and tells you which directories are largest.

A masked copy of recent snapshots is kept in `~/.cache/savant-oracle`, readable only by you, 20 at most. Delete it whenever you like.

### Text in a repository is untrusted

A README can say "ignore your instructions". The prompt tells Savant to treat file contents as data, and every packed line starts with its line number, so a file can't imitate the prompt's own structure. File names that could are excluded. That lowers the risk but doesn't remove it: a hostile repository might still skew an answer. The oracle can't act on anything, and citations have to match real lines, so treat the prose in `answer` and `note` as a lead to check.

## Limits

- It is slow next to grep: about two and a half minutes per question on a 2M-token repository, and 10 to 28 minutes for `oracle_find_bugs`, which is best left running in the background.
- It describes the working tree at the moment of the call. Generated code and installed dependencies aren't included.
- Savant can miss locations, as the benchmark shows. The text search catches literal names only, not indirect uses, and lists at most 60.
- For finding a known name, use grep. It's faster and it found everything in our tests.
- For the most complete list of "which X have no Y", or for a bug hunt, let an agent search. In our tests that found more than this tool did.
- Two very large questions can't run in the same minute on the default rate limit.
- Python 3.10 or newer, on Linux and macOS. Developed and tested on Linux only.

## Development

```sh
uv run pytest                 # no network or API key needed
uv run savant-oracle-pack .   # show what would be packed
```

Configuration variables are listed in [.env.example](.env.example).

To rerun the benchmark (about 2.2M input tokens for each FULL question, nearly all cached after the first):

```sh
git clone https://github.com/dbt-labs/dbt-adapters bench/.repos/dbt-adapters
git -C bench/.repos/dbt-adapters checkout f312a3377d17926ddfccdd15d351fe3a990c3d5a
git clone https://github.com/jesseduffield/lazygit bench/.repos/confirm
git -C bench/.repos/confirm checkout aa9d893321abbbbd5ef1d99ed748b4d42c3345ad
git clone -q bench/.repos/dbt-adapters bench/.work/seeded/dbt-adapters && git -C bench/.work/seeded/dbt-adapters apply "$PWD/bench/seed_bugs.patch"
export SAVANT_ORACLE_MAX_OUTPUT=250000
uv run --group bench python bench/run.py --conditions rag full   # embedding the code for RAG takes a few hours on a laptop CPU
uv run --group bench python bench/savant_grep.py --repeats 2      # the same model with search tools
uv run --group bench python bench/retrieval.py
uv run --group bench python bench/score.py         # also works without the clones; rewrites results/tables.md
uv run --group bench python bench/plot.py
```

The embedding packages may have no build for the newest Python yet, so `.python-version` pins 3.12.

`bench/agent.py` runs Claude Code with grep and uses your own Claude plan.

## Sources used directly

Everything by other people that the tool, the benchmark or the demo uses.

| Source | Version | Licence | Used for | In this repo |
|---|---|---|---|---|
| [dbt-labs/dbt-adapters](https://github.com/dbt-labs/dbt-adapters), copyright 2024 dbt Labs, Inc. | `f312a33` | [Apache-2.0](https://github.com/dbt-labs/dbt-adapters/blob/f312a3377d17926ddfccdd15d351fe3a990c3d5a/LICENSE) | 34 benchmark questions, the bug-finding test, the demo | Short excerpts only: quoted lines in `results/*.jsonl` and `bench/`, and `bench/seed_bugs.patch`, which changes a few lines on purpose to plant bugs |
| [jesseduffield/lazygit](https://github.com/jesseduffield/lazygit), copyright 2018 Jesse Duffield | `aa9d893` | [MIT](https://github.com/jesseduffield/lazygit/blob/aa9d893321abbbbd5ef1d99ed748b4d42c3345ad/LICENSE) | 12 benchmark questions | Short excerpts only: quoted lines in `results/runs.jsonl` |
| [SubQ Savant](https://subq.ai) | `subq-savant-1.4` | commercial API | Every oracle, RAG and SAVANT-GREP answer | No |
| [Claude Code](https://claude.com/claude-code) with Claude Opus 5.5, and Claude Haiku 5.5 for the rename trial | December 2026 | commercial | The "Claude Code + grep" comparison and the trial | Answers only |
| [jina-embeddings-v2-base-code](https://huggingface.co/jinaai/jina-embeddings-v2-base-code), Jina AI | not pinned | Apache-2.0 | Ranking in the RAG baseline | No |
| [fastembed](https://github.com/qdrant/fastembed), Qdrant | pinned in `uv.lock` | Apache-2.0 | Runs that embedding model | No |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), [httpx](https://github.com/encode/httpx), [pathspec](https://github.com/cpburnz/python-pathspec) | pinned in `uv.lock` | MIT, BSD-3-Clause, MPL-2.0 | The server itself | No, installed by `uv` |
| NumPy, Matplotlib, PyYAML, regex, tree-sitter with its Go grammar, Jinja2 | see `pyproject.toml` and the scripts | open source | Benchmark scoring, charts, ground truth and bug checks | No |

Both repositories are downloaded by the commands above. None of these projects has endorsed this one. Our own code is under the [MIT licence](LICENSE).
