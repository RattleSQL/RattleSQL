#include "rattlesql.h"
#include <assert.h>
#include <string.h>

_Static_assert(sizeof(rsql_field) == 40, "requires the Linux x86-64 field layout");
_Static_assert(offsetof(rsql_field, integer) == 8, "unexpected padding");
_Static_assert(offsetof(rsql_field, data) == 24, "unexpected slice offset");

struct state { int rows, errors, stop; };

static int32_t receive(uintptr_t user, const rsql_field *fields, size_t count) {
    struct state *s = (struct state *)user;
    assert(count == 5);
    assert(fields[0].tag == RSQL_INTEGER && fields[0].integer == INT64_MIN);
    assert(fields[1].tag == RSQL_NULL);
    assert(fields[2].tag == RSQL_REAL && fields[2].real == 7.0);
    assert(fields[3].tag == RSQL_TEXT && fields[3].len == 3);
    assert(memcmp(fields[3].data, "a\0b", 3) == 0);
    assert(fields[4].tag == RSQL_BLOB && fields[4].len == 2);
    assert(memcmp(fields[4].data, "\0\xff", 2) == 0);
    s->rows++;
    return s->stop;
}

static void report(uintptr_t user, const uint8_t *message, size_t n) {
    struct state *s = (struct state *)user;
    assert(n && message);
    s->errors++;
}

int main(int argc, char **argv) {
    assert(argc == 2);
    const uint8_t *path = (const uint8_t *)argv[1];
    size_t bytes = strlen(argv[1]);
    const uint8_t sql[] = "SELECT * FROM t WHERE id = ?";
    int64_t id = INT64_MIN;
    struct state s = {0};
    uintptr_t user = (uintptr_t)&s;
    assert(rattlesql_query_v0(path, bytes, sql, sizeof sql - 1, &id, 1, user, receive, report) == RSQL_OK);
    s.stop = 1;
    assert(rattlesql_query_v0(path, bytes, sql, sizeof sql - 1, &id, 1, user, receive, NULL) == RSQL_CANCELLED);
    assert(rattlesql_query_v0(path, bytes, sql, sizeof sql - 1, NULL, 0, user, receive, report) == RSQL_ERROR);
    assert(rattlesql_query_v0(path, bytes, sql, sizeof sql - 1, &id, 1, user, NULL, report) == RSQL_ERROR);
    assert(s.rows == 2 && s.errors == 2);
    return 0;
}
