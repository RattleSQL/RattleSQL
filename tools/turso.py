"""Check the provenance of the Turso code and SQL used here, without executing downloads."""
import ast
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "third_party/turso"
PIN = "e716c4d73a63fcca51961b8ecdc1e6e8678685fb"
LEXER = "sqlite/parser/src/lexer.rs"
ONDISK = "core/storage/sqlite3_ondisk.rs"
OVERFLOW = "sqlite/conformance/sqlite-sqltests/overflow-column-read.sqltest"
CASES = ["overflow-columns-before-and-after-large-value",
         "overflow-values-across-end-of-page-bytes",
         "overflow-record-header-spills-off-page"]


def upstream(path):
    with urlopen(f"https://raw.githubusercontent.com/tursodatabase/turso/{PIN}/{path}", timeout=30) as f:
        return f.read().decode("utf-8")


def setup_sql(text, name):
    # Copy only the setup. Each SELECT in the original exercises SQL beyond
    # the reader's grammar. tests/test_turso.py supplies the read workload.
    body = text.split(f"test {name} {{\n", 1)[1].split("\n}", 1)[0]
    return body.split("\n    SELECT ", 1)[0] + "\n"


def check(ok, description):
    if not ok:
        raise SystemExit(f"Upstream mismatch: {description} at {PIN}")
    print(f"Matched {description}")


if __name__ == "__main__":
    check(upstream("LICENSE.md") == (DEST / "LICENSE.md").read_text(), "Turso license")
    affinity = upstream("core/vdbe/affinity.rs")
    start = affinity.index("pub(crate) fn is_space(")
    end = affinity.index("\n}", start) + 2
    check(affinity[start:end] in (ROOT / "src/scalar.rt").read_text(), "numeric whitespace")
    collate = upstream("core/translate/collate.rs")
    for name in ("nocase_cmp", "rtrim_cmp"):
        start = collate.index(f"fn {name}(")
        end = collate.index("\n}", start) + 2
        check(collate[start:end] in (ROOT / "src/sort.rt").read_text(), name)
    source = upstream(ONDISK)
    start = source.index("pub(crate) fn try_read_integer(")
    end = source.index("\n}", start) + 2
    check(source[start:end] in (ROOT / "src/record.rt").read_text(), "try_read_integer")
    start = source.index("pub(super) fn payload_overflows(")
    end = source.index("\n}", start) + 2
    signature, body = source[start:end].split(" {\n", 1)
    wrapped = (ROOT / "wire/src/turso.rt").read_text()
    check(signature + "\n    requires" in wrapped and "\n{\n" + body + "\n" in wrapped,
          "payload_overflows signature and body")
    start = source.index("#[inline]\npub fn write_varint(")
    end = source.index("\n}", source.index("pub fn write_varint_to_vec(")) + 2
    check(source[start:end] in (ROOT / "writer/src/encode.rt").read_text(), "varint encoders")
    start = source.index("    let mut s0: u32 = input.0;", source.index("pub fn checksum_wal("))
    end = source.index("\n}", start)
    check(source[start:end] in (ROOT / "transactions/src/receipt.rt").read_text(), "WAL checksum loop")
    types = upstream("core/types.rs")
    local = (ROOT / "writer/src/integer.rt").read_text()
    start = types.index("const I8_LOW:")
    end = types.index("const I48_HIGH:", start)
    check(types[start:types.index("\n", end)] in local, "integer bounds")
    start = types.index("                0 => SerialType::const_int0(),")
    end = types.index("            },", start)
    arms = "\n".join(line[8:] for line in types[start:end].splitlines())
    check(arms in local, "integer tag selection")
    lexer = upstream(LEXER)
    start = lexer.index("const fn is_identifier_start(")
    end = lexer.index("\n}", start) + 2
    check(lexer[start:end] in (ROOT / "src/token.rt").read_text(), "is_identifier_start")
    start = lexer.index("#[inline(always)]\npub(crate) const fn is_identifier_continue")
    end = lexer.index("\n};", start) + 3
    check(lexer[start:end] in (ROOT / "src/token.rt").read_text(), "identifier continuation table")
    execute = upstream("core/vdbe/execute.rs")
    start = execute.index("fn kbn_correction(")
    end = execute.index("\n}", start) + 2
    check(execute[start:end] in (ROOT / "src/group.rt").read_text(), "kbn_correction")
    value = upstream("core/vdbe/value.rs")
    start = value.index("pub fn exec_round(")
    end = value.index("if precision == 0", start)
    functions = (ROOT / "src/function.rt").read_text()
    guard = value[start:end].split("if ", 1)[1].split(" {", 1)[0]
    expression = value[end:].split("return Value::from_f64(", 1)[1].split(");", 1)[0]
    check(guard in functions and expression in functions, "whole-number rounding")
    digits = value.split("pub fn push_hex_upper(", 1)[1].splitlines()[1].strip()
    check(digits.startswith("const HEX_DIGITS:") and digits in functions, "uppercase hex digits")
    start = value.index("enum ComparisonOp {")
    end = value.index("\n}", start) + 2
    check(value[start:end] in (ROOT / "src/filter.rt").read_text(), "ComparisonOp enum")
    ast_source = upstream("ast/lib.rs")
    start = ast_source.index("pub enum Indexed {")
    end = ast_source.index("\n}", start) + 2
    check(ast_source[start:end] in (ROOT / "src/sql.rt").read_text(), "Indexed enum")
    like = upstream("sqlite/conformance/sqlite-sqltests/like.sqltest")
    tests = (ROOT / "tests/test_turso.py").read_text()
    for name in ("where-like", "where-like-case-insensitive", "where-like-underscore",
                 "where-like-underscore-case-insensitive"):
        sql = like.split(f"test {name} {{\n", 1)[1].split("\n}", 1)[0].strip()
        check(sql in tests, name)
    glob = upstream("sqlite/conformance/sqlite-sqltests/glob/default.sqltest")
    for name in ("where-glob", "where-glob-question-mark"):
        sql = glob.split(f"test {name} {{\n", 1)[1].split("\n}", 1)[0].strip()
        check(sql in tests, name)
    # The local fixtures adapt the DDL but keep the SELECTs intact.
    # These queries have no whitespace inside string literals.
    statements = {" ".join(node.value.split()) for node in ast.walk(ast.parse((ROOT / "tests/test_sql.py").read_text()))
                  if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    for source, size in (("union_all", 4), ("compound-select-aggregate-arm-limit", 8)):
        raw = upstream(f"sqlite/conformance/sqlite-sqltests/{source}.sqltest")
        queries = [" ".join(sql.split()) for case in raw.split("\ntest ")[1:]
                   for sql in case.split("{", 1)[1].split("}", 1)[0].split(";") if "UNION ALL" in sql]
        check(len(queries) == size and all(q in statements for q in queries), f"{size} reads from {source}")

    ordered = upstream("sqlite/conformance/sqlite-sqltests/compound-select-orderby.sqltest")
    for case in ("order-by-col-number", "order-by-col-name", "order-by-desc", "order-by-second-col",
                 "order-by-multiple-cols", "order-by-limit", "order-by-limit-offset",
                 "order-by-alias-desc", "expressions-order-by", "nulls-order-by", "where-order-by",
                 "order-by-mixed-asc-desc", "literals-order-by-desc", "order-by-non-leftmost-col-name",
                 "order-by-collate-nocase", "order-by-collate-nocase-name", "order-by-collate-nocase-desc",
                 "order-by-qualified-non-result-column-errors", "order-by-unknown-table-errors"):
        name = "union-all-" + case
        sql = ordered.split(f"test {name} {{", 1)[1].split(";", 1)[0]
        check(" ".join(sql.split()) in statements, name)

    for name in ("union-then-union-all-order-by", "union-all-then-except-order-by",
                 "union-all-order-by-function-expression", "union-all-order-by-qualified-result-column",
                 "union-all-order-by-qualified-second-arm", "union-all-order-by-qualified-desc",
                 "union-all-order-by-qualified-collate-nocase-desc", "union-all-order-by-qualified-with-alias",
                 "except-order-by-qualified-result-column", "intersect-order-by-qualified-second-arm",
                 "three-arm-compound-order-by-qualified-last-arm", "subquery-union-order-by",
                 "union-all-many-order-by", "union-all-many-order-by-desc", "union-all-order-by-arithmetic-expression"):
        sql = ordered.split(f"test {name} {{", 1)[1].split(";", 1)[0]
        check(" ".join(sql.split()) in statements, name)
    distinct = [case for case in ordered.split("\ntest ")[1:]
                if case.startswith(("union-", "intersect-", "except-", "compound-order-by-integer-beyond-i32-"))
                and all(term not in case.split("{", 1)[0] for term in ("union-all-", "-qualified-"))]
    check(len(distinct) == 25, "distinct set operations")
    for case in distinct:
        name, body = case.split("{", 1)
        check(" ".join(body.split(";", 1)[0].split()) in statements, name.strip())

    comma = upstream("sqlite/conformance/sqlite-sqltests/join/comma.sqltest")
    setup = comma.split("setup comma_tables {\n", 1)[1].split("\n}", 1)[0] + "\n"
    check(setup == (DEST / "join-comma.sql").read_text(), "comma_tables")
    queries = (ROOT / "tests/test_join.py").read_text()
    names = upstream("sqlite/conformance/sqlite-sqltests/parenthesized-column-reference-name.sqltest")
    original = "SELECT x FROM (SELECT ((t.x)) FROM t)"
    check(original + ";" in names and
          original.replace("x", "title").replace("t.", "a.").replace("FROM t)", "FROM a)") in queries,
          "parenthesized column name")

    for prefix in ("join-on", "join-using", "natural-join"):
        name = f"{prefix}-after-a-comma-reads-a-table-before-the-comma"
        query = comma.split(f"test {name} {{\n", 1)[1].split("\n}", 1)[0].strip()
        check(query in queries, name)

    name = "in-correlated-subquery"
    membership = upstream("sqlite/conformance/sqlite-sqltests/in-index-seek.sqltest")
    setup = membership.split("setup correlated {\n", 1)[1].split("\n}", 1)[0] + "\n"
    check(setup == (DEST / f"{name}.sql").read_text(), name)
    query = membership.split(f"test {name} {{\n", 1)[1].split("\n}", 1)[0].strip()
    check(query in (ROOT / "tests/test_join.py").read_text(), f"{name} SELECT")

    name = "indexed-by-multiple-rows"
    indexed = upstream("sqlite/conformance/sqlite-sqltests/indexed_by.sqltest")
    check(setup_sql(indexed, name) == (DEST / f"{name}.sql").read_text(), name)
    overflow = upstream(OVERFLOW)
    for case in CASES:
        check(setup_sql(overflow, case) == (DEST / f"{case}.sql").read_text(), case)
