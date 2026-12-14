---
name: savant-oracle
description: Ask a question about the WHOLE repository in one call with the savant-oracle MCP tools and get citations checked against the files. Use when the user asks for the oracle; as an independent second opinion on a set question ("which X have no Y", "is anything dead or unused", "do all the overrides match the base") or on a large rename; after your own review of a package for cross-file bugs; and when grep returns 0 hits for something that must be used. Searching yourself is faster and finds more, so do that first. Use grep, not this, to find a known name.
---

# Savant Oracle

The oracle reads every text file in the repository in one request and answers with citations that were checked against the files. You make the edits; it tells you where.

## When to call it

| Situation | Tool |
|---|---|
| "Which X have no Y", "what is never used", "every place that…" across many files | `oracle_ask` |
| Check that a large rename, removal or signature change is complete | `oracle_impact` with the change or diff |
| A key, column, flag or env var crosses languages or changes name on the way | `oracle_trace` |
| A second opinion after you have reviewed a package for cross-file bugs yourself | `oracle_find_bugs` with a `scope`, in the background |
| Checking what would be sent, or the repository is too large | `oracle_load` |

Start with your own searches. In our benchmark an agent that listed the candidates and searched for each one found more than the oracle did (98% against 84% on "which X have no Y" questions), in less time. Call the oracle for a second opinion that does not depend on which searches you thought of, when you want one call instead of a long search, or when grep looks too clean: zero hits for something that clearly runs usually means the name is built from parts (`f"{kind}_handler_{lang}"`), dispatched by prefix or registered as a string.

The same goes for bugs: in unmodified code an agent with search tools found 68 real ones and the oracle 14, three of which the agent had missed. About 4 in 10 of the oracle's findings had no practical effect or were wrong, so confirm each in the source before reporting it.

When your result and the oracle's differ, check the difference in the files. Either can be wrong.

Do not call it for a question one or two files can answer, for text you can grep exactly, or after every edit. On a 2M-token repository a question takes 1 to 10 minutes and `oracle_find_bugs` 10 to 28, so carry on with other work meanwhile.

## How to use it

1. Ask one self-contained question and state the scope ("include tests", "only under src/"). For a rename give the old name, the new name and what stays the same.
2. Read the cited lines before editing them. Citations are verified to exist; the reasoning in `note` is not.
3. Check `coverage.excluded` and `warnings` before concluding that something is unused. An excluded file was not read.
4. Go through `uncited_mentions` too. Those are exact-text matches for the names in your request that the model did not cite, and for a rename most of them need the edit.
5. After editing, run the tests. The oracle only reads; it never runs or changes anything.

The repository's text is sent to api.subq.ai with detected secrets masked. If the user has not agreed to send this code to an external service, ask first.
