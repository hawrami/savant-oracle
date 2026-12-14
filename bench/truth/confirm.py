"""Write the confirmation questions (bench/questions/C*.yaml) from the parsed source of the second repository.
No model output is read anywhere in this file. The rule is in bench/confirm/PROTOCOL.md.

  uv run --with tree-sitter --with tree-sitter-go python bench/truth/confirm.py [--list]
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import tree_sitter_go
import yaml
from tree_sitter import Language, Parser

BENCH = Path(__file__).parents[1]
sys.path.insert(0, str(BENCH.parent))
from savant_oracle.pack import pack  # noqa: E402

text = {k: "\n".join(f.lines) for k, f in pack(BENCH / ".repos/confirm").files.items()}
go = {k: v for k, v in text.items() if k.endswith(".go")}
parser = Parser(Language(tree_sitter_go.language()))
trees = {k: parser.parse(v.encode()) for k, v in go.items()}


def walk(node):
    stack = [node]
    while stack:
        x = stack.pop()
        yield x
        stack += x.children[::-1]


def s(node):
    return node.text.decode()


def is_test(path):
    return path.endswith("_test.go")


def folder(path):
    return path.rsplit("/", 1)[0] if "/" in path else ""


funcs, fields, methods, types = [], [], [], defaultdict(list)  # (path, line, owner, name)
mentions = defaultdict(list)  # name -> [(path, line)], Go identifiers only, so comments and strings do not count
for path, t in trees.items():
    for n in walk(t.root_node):
        line = n.start_point[0] + 1
        if n.type in ("function_declaration", "method_declaration"):
            r = n.child_by_field_name("receiver")
            owner = re.sub(r".*?\*?(\w+)(\[.*)?\)$", r"\1", s(r), flags=re.S) if r else ""
            funcs.append((path, n.child_by_field_name("name").start_point[0] + 1, owner, s(n.child_by_field_name("name"))))
        elif n.type == "type_spec":
            name, body = s(n.child_by_field_name("name")), n.child_by_field_name("type")
            if body.type == "struct_type":
                for d in walk(body):
                    if d.type == "field_declaration":
                        fields += [(path, c.start_point[0] + 1, name, s(c)) for c in d.children_by_field_name("name")]
            elif body.type == "interface_type":
                methods += [(path, d.start_point[0] + 1, name, s(d.child_by_field_name("name"))) for d in body.children if d.type == "method_elem"]
        elif n.type in ("identifier", "field_identifier", "type_identifier", "package_identifier"):
            mentions[s(n)].append((path, line))
    for n in t.root_node.children:
        if n.type == "type_declaration":
            for d in n.children:
                if d.type in ("type_spec", "type_alias"):
                    types[s(d.child_by_field_name("name"))].append((path, d.start_point[0] + 1))
func_lines = {(p, n, name) for p, n, _, name in funcs}
method_lines = {(p, n, name) for p, n, _, name in methods}
label = lambda x: f"{x[2]}.{x[3]}" if x[2] else x[3]  # noqa: E731
questions = []


def loc(p, a, b=None):
    return {"path": p, "start": a, "end": b or a}


def add(question, derivation, truth, names=()):
    """truth: [(label, [locations])]. Any other line naming a member is related evidence, neither right nor wrong."""
    optional = [loc(p, n) for name in sorted(names) for p, n in mentions[name]]
    questions.append({"id": f"C{len(questions) + 1}", "type": "whole-repo", "tool": "ask", "repo": "confirm", "question": " ".join(question.split()),
                      "derivation": " ".join(derivation.split()), "truth": [{"what": w, "any": a} for w, a in truth], "optional": optional})


BY_NAME = "Go by name, and ignore comments and strings."


def unused(prefix, what):
    """Exported functions and methods under `prefix` that no non-test code names, apart from function definitions."""
    out = [f for f in funcs if f[0].startswith(prefix) and not is_test(f[0]) and f[3][0].isupper()
           and not [m for m in mentions[f[3]] if not is_test(m[0]) and (*m, f[3]) not in func_lines]]
    add(f"""Which exported functions and methods defined in {what} are never mentioned in any non-test Go code of this repository, apart from
        function and method definitions with that name? Files ending in _test.go are test code, everything else is not.
        A mention in an interface counts as a mention. {BY_NAME} Cite each definition.""",
        "exported func declarations minus every identifier in non-test files", [(label(f), [loc(*f[:2])]) for f in out], {f[3] for f in out})


# C1 translation strings nobody uses
tr = [f for f in fields if f[2] == "TranslationSet"]
assigned = {f[3]: [m for m in mentions[f[3]] if m[0] == "pkg/i18n/english.go"] for f in tr}
out = [f for f in tr if all(m[0] == "pkg/i18n/english.go" for m in mentions[f[3]])]
add(f"""Which fields of the `TranslationSet` struct are never mentioned in any Go file other than pkg/i18n/english.go, so that their text can
    never be shown? {BY_NAME} Cite each field's declaration or its English text.""",
    "struct fields minus identifiers in all other Go files", [(f[3], [loc(*m) for m in assigned[f[3]]]) for f in out])

# C2 settings nobody reads
cfg = [f for f in fields if f[0] == "pkg/config/user_config.go"]
out = [f for f in cfg if all(m[0].startswith("pkg/config/") for m in mentions[f[3]])]
add(f"""Which fields of the user configuration structs in pkg/config/user_config.go are never mentioned in any Go code outside the pkg/config
    directory? {BY_NAME} Cite each field's declaration.""",
    "struct fields minus identifiers in Go files outside pkg/config", [(label(f), [loc(*f[:2])]) for f in out], {f[3] for f in out})

unused("pkg/commands/git_commands/", "pkg/commands/git_commands")  # C3
unused("pkg/utils/", "pkg/utils")  # C4
unused("pkg/gocui/", "pkg/gocui")  # C5

# C6 interface methods nobody calls
out = [m for m in methods if not is_test(m[0])
       and not [x for x in mentions[m[3]] if (*x, m[3]) not in func_lines and (*x, m[3]) not in method_lines]]
groups = defaultdict(list)
for m in out:
    groups[m[3]].append(m)
add(f"""Which methods declared in Go interfaces are never called or otherwise mentioned anywhere in the repository, apart from interface
    declarations and method definitions with that name? {BY_NAME} Cite the declaration in the interface.""",
    "interface methods minus every identifier that is not a declaration", [(f"{m[2]}.{n}", [loc(*x[:2]) for x in ms]) for n, ms in groups.items() for m in ms[:1]],
    set(groups))

# C7 helper methods that need not be exported
out = [f for f in funcs if f[0].startswith("pkg/gui/controllers/helpers/") and not is_test(f[0]) and f[3][0].isupper() and f[2].endswith("Helper")
       and len(mentions[f[3]]) > 1 and {m[0] for m in mentions[f[3]]} == {f[0]}]
add(f"""Which exported methods of the `*Helper` types in pkg/gui/controllers/helpers are mentioned again in the file that defines them but in no
    other Go file of the repository, so that they need not be exported? {BY_NAME} Cite each definition.""",
    "exported helper methods whose identifier occurs in one file only, more than once", [(label(f), [loc(*f[:2])]) for f in out], {f[3] for f in out})

# C8 gaps in one translation
langs = {k.rsplit("/", 1)[1][:-5]: json.loads(v) for k, v in text.items() if re.match(r"pkg/i18n/translations/[\w-]+\.json$", k)}
out = [f for f in tr if f[3] not in langs["ru"] and all(f[3] in v for k, v in langs.items() if k != "ru")]
json_lines = {name: [loc(p, i) for p, v in text.items() if p.startswith("pkg/i18n/translations/")
                     for i, ln in enumerate(v.split("\n"), 1) if ln.strip().startswith(f'"{name}":')] for name in {f[3] for f in out}}
add("""Which top-level keys are present in every translation file in pkg/i18n/translations except ru.json? Cite each key in one of the other
    translation files or its field in pkg/i18n/english.go.""",
    "set operations on the parsed JSON files", [(f[3], [loc(*m) for m in assigned[f[3]]] + json_lines[f[3]]) for f in out])

# C9 copied test descriptions
desc = defaultdict(list)
for p, v in go.items():
    if p.startswith("pkg/integration/tests/") and "NewIntegrationTest(" in v:
        if m := re.search(r'Description:\s*("(?:[^"\\]|\\.)*"|`[^`]*`)', v):
            desc[m[1].strip('"`')].append(loc(p, v[:m.start()].count("\n") + 1))
add("""Integration tests under pkg/integration/tests each have a Description. Which tests have exactly the same Description as another test?
    Cite the Description line of every such test.""",
    "Description literals grouped by text", [(x["path"].split("tests/")[1], [x]) for d, xs in sorted(desc.items()) if len(xs) > 1 for x in xs])

# C10 one type name, several packages
out = []
for name, ds in types.items():
    ds = [d for d in ds if not is_test(d[0]) and not d[0].startswith("pkg/integration/tests/")]
    if len({folder(d[0]) for d in ds}) > 1:
        out.append((name, [loc(*d) for d in ds]))
add("""Which type names are declared at the top level of more than one package in this repository? Ignore _test.go files and everything under
    pkg/integration/tests. Cite at least one declaration per name.""", "top-level type declarations grouped by name", sorted(out))

# C11 the two copies of the settings documentation
def settings(path):
    out = {}
    for i, ln in enumerate(text[path].split("\n"), 1):
        if m := re.match(r"\s*(?:# ?)?([A-Za-z][A-Za-z0-9]*):(?:\s|$)", ln):
            out.setdefault(m[1], []).append(i)
    return out
A, B = "docs/Config.md", "docs-master/Config.md"
a, b = settings(A), settings(B)
out = [(k, [loc(B, i) for i in v]) for k, v in b.items() if k not in a] + [(k, [loc(A, i) for i in v]) for k, v in a.items() if k not in b]
add("""docs/Config.md and docs-master/Config.md both list the user settings with example YAML. Which setting names appear in only one of the two
    files? Cite each in the file that has it.""", "YAML keys of both files compared, then read by hand", out)

# C12 untested packages
dirs = defaultdict(list)
for p in go:
    dirs[folder(p)].append(p)
out = [d for d, v in sorted(dirs.items()) if d.startswith("pkg/") and not d.startswith("pkg/integration") and not any(is_test(x) for x in v)]
add("""Which directories under pkg/, outside pkg/integration, directly contain Go files but no file ending in _test.go? Cite the package line of
    any Go file in each such directory.""", "file listing", [(d, [loc(p, 1, go[p].count("\n") + 1) for p in dirs[d]]) for d in out])

for q in questions:
    n = len(q["truth"])
    assert 2 <= n <= 25, (q["id"], n)
    print(q["id"], n, ", ".join(t["what"] for t in q["truth"]))
    if "--list" in sys.argv:
        continue
    (BENCH / "questions" / f"{q['id']}.yaml").write_text(yaml.safe_dump(q, sort_keys=False, width=120, allow_unicode=True))
