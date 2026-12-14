# Bug-finding test: protocol

Written on Fri Dec 11 2026 before any of these runs. An exploratory run on `dbt-spark/src` came first and prompted this test. It is reported separately and is not part of the results.

**Question.** When Savant is asked for cross-file mismatches in one package of an unmodified repository, how many of its findings are real, and does seeing the whole repository matter?

**Areas.** The `src/` directories of the four largest adapter packages by packed size, leaving out the exploratory case (dbt-spark), the shared base package (dbt-adapters) and the shared test package (dbt-tests-adapter): `dbt-bigquery` (~110K tokens), `dbt-snowflake` (~107K), `dbt-athena` (~99K) and `dbt-redshift` (~60K). Repository: dbt-labs/dbt-adapters at f312a33, unmodified.

**Prompt.** Exactly what `oracle_find_bugs(scope="<package>/src")` sends, with its default focus and high effort. One run per area and condition. Nothing is rerun unless the API fails or the output limit is reached.

**Conditions.** Same model, system prompt, schema and task text.

| Condition | What Savant sees |
|---|---|
| FULL | the whole repository, 2.2M tokens |
| RAG-128K | the benchmark's retrieval baseline, 128K tokens |
| AREA | only the files under `<package>/src` |

AREA tests whether the rest of the repository does any work. These packages are small enough to fit in a short context on their own, so AREA may well do as well as FULL.

**Judging.** A finding is one `group` in the answer. Findings from all conditions are pooled and duplicates merged, then each distinct defect is checked against the source and given one label:

- **real**: the code does the wrong thing in a case that can happen
- **harmless**: the mismatch exists but has no practical effect
- **wrong**: the claim is false, or the behaviour is intended

Every finding counts in precision. Where it is practical, a small local test shows the wrong behaviour. The judge is the same AI agent that built the project, and it knows which condition each finding came from; that is a weakness, so `findings.yaml` gives the evidence for every label.

**Already known?** Each real defect is looked up in the repository's issues, later commits and changelogs, read-only.

**Secondary.** FULL at low effort on the same areas, to see what is lost for the time saved.

## Addendum, Fri Dec 11 2026, 23:05 CT, before the runs it describes

**A fourth condition, AGENT.** Claude Code (Opus 5.5, the model used for GREP-AGENT in the benchmark) with its ordinary read and search tools, no plugin, one run per area. It gets the same task text and answer rules as Savant and works in a copy of the repository without git history.

**Grading.** By this time the AREA answers had been read and partly checked, so they can't be graded blind. Every other answer goes into one shuffled list with its condition hidden, and the labels are fixed before the conditions are revealed.
