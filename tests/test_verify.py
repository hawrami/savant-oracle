from savant_oracle.pack import File
from savant_oracle.verify import names_in, uncited_mentions, verify

FILES = {"a.py": File("a.py", "import os\n\n\ndef load(retries=3):\n    return db.read('orders', retries=retries)\n\n\ndef save():\n    pass\n"),
         "dup.py": File("dup.py", "\n".join("x = fetch(row)" if i in (5, 60) else f"line{i}" for i in range(1, 80)))}


def item(path="a.py", a=4, b=4, quote="def load(retries=3):"):
    return {"group": "g", "path": path, "start_line": a, "end_line": b, "quote": quote, "note": "n"}


def test_exact_and_whitespace_and_prefix():
    for q in ("def load(retries=3):", "def  load(retries=3):  ", "4|def load(retries=3):", "def load(retries=3)..."):
        good, bad = verify([item(quote=q)], FILES)
        assert len(good) == 1 and not bad and good[0].status == "verified", q


def test_quote_across_lines():
    good, _ = verify([item(a=4, b=5, quote="def load(retries=3):\n    return db.read(")], FILES)
    assert good[0].status == "verified"


def test_wrong_line_number_is_repaired():
    good, _ = verify([item(a=40, b=40)], FILES)
    assert (good[0].start, good[0].end, good[0].status) == (4, 4, "relocated")


def test_rejections():
    cases = {"file is not in the snapshot": item(path="b.py"), "no usable quote": item(quote=" "),
             "quote not found at the cited lines": item(quote="def load(timeout=3):"),
             "quote is ambiguous and not at the cited lines": item("dup.py", 30, 30, "x = fetch(row)")}
    for why, it in cases.items():
        good, bad = verify([it], FILES)
        assert not good and bad[0]["reason"] == why


def test_fuzzy_match_never_swaps_identifiers():
    f = {"s.sql": File("s.sql", "select customer_identifier_x, total from orders_current\n")}
    ok = item("s.sql", 1, 1, "select customer_identifier_x total from orders_current")
    wrong = item("s.sql", 1, 1, "select customer_identifier_y, total from orders_current")
    assert len(verify([ok], f)[0]) == 1
    assert len(verify([wrong], f)[0]) == 0


def test_bounds_order_duplicates_and_junk():
    good, bad = verify([item(a=5, b=4), item(a=4, b=5), {"path": "a.py"}, item(a=0, b=99999)], FILES)
    assert len(good) == 2 and len(bad) == 1  # swapped range fixed and merged, oversized range relocated, junk rejected


def test_literal_mentions_the_answer_missed_are_listed():
    f = {"a.sql": File("a.sql", "{% macro snow__merge_rows() %}\nx\n{{ merge_rows() }}\n"), "b.md": File("b.md", "see merge_rows\n")}
    cited, _ = verify([item("a.sql", 1, 1, "{% macro snow__merge_rows() %}")], f)
    out = uncited_mentions("Rename merge_rows to `upsert` in the repository", f, cited)
    assert out == {"count": 2, "places": ["a.sql:3: {{ merge_rows() }}", "b.md:1: see merge_rows"]}
    assert uncited_mentions("What does this repository do?", f, []) is None


def test_very_common_names_are_counted_not_listed():
    f = {"a.py": File("a.py", "use_it()\n" * 500)}
    assert uncited_mentions("rename use_it", f, []) == {"count": 0, "places": [], "too_common_to_list": {"use_it": 500}}


def test_names_in_request():
    assert names_in("Rename `x.y` and get_rows to fetchRows, keep MAX_SIZE in src/some_dir/file_name.py") == ["x.y", "get_rows", "fetchRows", "MAX_SIZE"]


def test_uncited_mentions_lists_the_rarest_name_first():
    """A class used everywhere must not push the renamed property past the limit."""
    body = "".join(f"x{i} = CommonClass()\n" for i in range(50))
    files = {"a.py": File("a.py", body), "z.py": File("z.py", "y = thing.rare_name\n")}
    out = uncited_mentions("Rename `rare_name` on CommonClass", files, [], limit=5)
    assert out["places"][0].startswith("z.py:1:") and out["not_listed"] == 46
