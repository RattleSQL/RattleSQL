#include "rattlesql.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

_Static_assert(sizeof(rsql_parameter) == 32, "unexpected parameter layout");
_Static_assert(sizeof(rsql_field) == 40, "requires the Linux x86-64 field layout");
_Static_assert(offsetof(rsql_field, integer) == 8, "unexpected padding");
_Static_assert(offsetof(rsql_field, data) == 24, "unexpected slice offset");

struct state { int rows, errors, stop, headers; uint32_t code; };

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

static int32_t names(uintptr_t user, const rsql_field *fields, size_t count) {
    struct state *s = (struct state *)user;
    const char *expected[] = {"id", "n", "x", "s", "b"};
    assert(!s->rows && count == 5);
    for (size_t i = 0; i < count; i++) {
        assert(fields[i].tag == RSQL_TEXT && fields[i].len == strlen(expected[i]));
        assert(memcmp(fields[i].data, expected[i], fields[i].len) == 0);
    }
    s->headers++;
    return s->stop;
}

static void report(uintptr_t user, const uint8_t *message, size_t n) {
    struct state *s = (struct state *)user;
    assert(n && message);
    s->errors++;
}

static void diagnostic(uintptr_t user, uint32_t code, const uint8_t *message, size_t n) {
    report(user, message, n);
    ((struct state *)user)->code = code;
}

static int32_t stop_after_two(uintptr_t user, size_t pages) {
    struct state *s = (struct state *)user;
    assert(s->headers == 1 && !s->rows && !s->errors && pages == 2);
    s->stop++;
    return 1;
}

static void failures(uint32_t kind, const uint8_t *input, size_t bytes) {
    const uint8_t spill[] = "SELECT * FROM t WHERE id=9223372036854775807";
    struct state watch = {0};
    assert(rattlesql_select_v1(kind, input, bytes, spill, sizeof spill - 1, NULL, 0, NULL, 0,
                               (uintptr_t)&watch, names, receive, diagnostic, 2, stop_after_two) == RSQL_CANCELLED);
    assert(watch.stop == 1 && !watch.rows && !watch.errors);
    assert(rattlesql_select_v1(kind, input, bytes, spill, sizeof spill - 1, NULL, 0, NULL, 0,
                               (uintptr_t)&watch, names, receive, diagnostic, 0, stop_after_two) == RSQL_ERROR);
    assert(watch.code == RSQL_ARGUMENT && watch.headers == 1 && watch.errors == 1);
    const uint8_t literal[] = "SELECT * FROM t LIMIT NULL";
    const uint8_t bound[] = "SELECT * FROM t LIMIT ?";
    const rsql_parameter missing = {RSQL_NULL, 0, 0, 0};
    const rsql_parameter bad = {RSQL_TEXT, 0, 1, SIZE_MAX};
    struct state s = {0};
    uintptr_t user = (uintptr_t)&s;
    assert(rattlesql_select_v1(kind, input, bytes, literal, sizeof literal - 1, NULL, 0, NULL, 0,
                               user, names, receive, diagnostic, 0, NULL) == RSQL_ERROR);
    assert(s.code == RSQL_SQL && s.errors == 1);
    assert(rattlesql_select_v1(kind, input, bytes, bound, sizeof bound - 1, &missing, 1, NULL, 0,
                               user, names, receive, diagnostic, 0, NULL) == RSQL_ERROR);
    assert(s.code == RSQL_BIND && s.errors == 2);
    assert(rattlesql_select_v1(kind, input, bytes, bound, sizeof bound - 1, &bad, 1, NULL, 0,
                               user, names, receive, diagnostic, 0, NULL) == RSQL_ERROR);
    assert(s.code == RSQL_BIND && s.errors == 3);
    assert(rattlesql_select_v1(RSQL_IMAGE, NULL, 0, bound, sizeof bound - 1, NULL, 0, NULL, 0,
                               user, names, receive, diagnostic, 0, NULL) == RSQL_ERROR);
    assert(s.code == RSQL_OPEN && s.errors == 4);
    assert(rattlesql_select_v1(kind, input, bytes, bound, sizeof bound - 1, NULL, 0, NULL, 0,
                               user, names, NULL, diagnostic, 0, NULL) == RSQL_ERROR);
    assert(s.code == RSQL_ARGUMENT && s.errors == 5 && !s.rows && !s.headers);

    const rsql_parameter one = {RSQL_INTEGER, 1, 0, 0};
    s = (struct state){.stop = 1};
    assert(rattlesql_select_v1(kind, input, bytes, bound, sizeof bound - 1, &one, 1, NULL, 0,
                               user, names, receive, diagnostic, 0, NULL) == RSQL_CANCELLED);
    assert(s.headers == 1 && !s.rows && !s.errors);
    assert(rattlesql_select_v1(kind, input, bytes, bound, sizeof bound - 1, &one, 1, NULL, 0,
                               user, NULL, receive, diagnostic, 0, NULL) == RSQL_CANCELLED);
    assert(s.headers == 1 && s.rows == 1 && !s.errors);
}

static int32_t empty_blob(uintptr_t user, const rsql_field *fields, size_t count) {
    assert(count == 1 && fields[0].tag == RSQL_INTEGER && fields[0].integer == 42);
    ((struct state *)user)->rows++;
    return 0;
}

static void typed(uint32_t kind, const uint8_t *input, size_t bytes) {
    const uint8_t text[] = "SELECT * FROM t WHERE s=? LIMIT ?";
    const uint8_t blob[] = "SELECT * FROM t WHERE b=? LIMIT ?";
    const uint8_t payload[] = {0, 255, 'a', 0, 'b'};
    rsql_parameter args[] = {{RSQL_TEXT, 0, 2, 3}, {RSQL_INTEGER, 1, 0, 0}};
    struct state s = {0};
    uintptr_t user = (uintptr_t)&s;
    assert(rattlesql_select_typed_v0(kind, input, bytes, text, sizeof text - 1, args, 2,
                                     payload, sizeof payload, user, names, receive, report) == RSQL_OK);
    assert(s.headers == 1 && s.rows == 1 && !s.errors);
    s = (struct state){.stop = 1};
    args[0] = (rsql_parameter){RSQL_BLOB, 0, 0, 2};
    assert(rattlesql_select_typed_v0(kind, input, bytes, blob, sizeof blob - 1, args, 2,
                                     payload, sizeof payload, user, NULL, receive, report) == RSQL_CANCELLED);
    assert(!s.headers && s.rows == 1 && !s.errors);
    s = (struct state){0};
    args[0] = (rsql_parameter){RSQL_NULL, 0, 0, 0};
    assert(rattlesql_select_typed_v0(kind, input, bytes, text, sizeof text - 1, args, 2,
                                     NULL, 0, user, names, receive, report) == RSQL_OK);
    assert(s.headers == 1 && !s.rows && !s.errors);

    /* The empty BLOB at the end is valid. One byte past the end is not. */
    const uint8_t empty[] = "SELECT id FROM t WHERE b=?";
    args[0] = (rsql_parameter){RSQL_BLOB, 0, sizeof payload, 0};
    s = (struct state){0};
    assert(rattlesql_select_typed_v0(kind, input, bytes, empty, sizeof empty - 1, args, 1,
                                     payload, sizeof payload, user, NULL, empty_blob, report) == RSQL_OK);
    assert(!s.headers && s.rows == 1 && !s.errors);

    const rsql_parameter invalid[] = {
        {RSQL_TEXT, 0, 1, 1}, /* invalid UTF-8 */
        {RSQL_BLOB, 0, SIZE_MAX, 1}, {RSQL_BLOB, 0, 1, SIZE_MAX},
        {RSQL_TEXT, 0, sizeof payload, 1}, {RSQL_BLOB, 0, sizeof payload + 1, 0},
        {RSQL_REAL, 0, 0, 0}, {UINT64_MAX, 0, 0, 0}
    };
    for (size_t i = 0; i < sizeof invalid / sizeof *invalid; i++) {
        s = (struct state){0};
        args[0] = invalid[i];
        assert(rattlesql_select_typed_v0(kind, input, bytes, text, sizeof text - 1, args, 2,
                                         payload, sizeof payload, user, names, receive, report) == RSQL_ERROR);
        assert(!s.headers && !s.rows && s.errors == 1);
    }
}

typedef int32_t (*query_fn)(const uint8_t *, size_t, const uint8_t *, size_t,
                            const int64_t *, size_t, uintptr_t, rsql_row_fn, rsql_error_fn);

static void exercise(uint32_t kind, query_fn query, const uint8_t *input, size_t bytes) {
    typed(kind, input, bytes);
    failures(kind, input, bytes);
    const uint8_t sql[] = "SELECT * FROM t WHERE id = ?";
    int64_t id = INT64_MIN;
    struct state s = {0};
    uintptr_t user = (uintptr_t)&s;
    assert(query(input, bytes, sql, sizeof sql - 1, &id, 1, user, receive, report) == RSQL_OK);
    s.stop = 1;
    assert(query(input, bytes, sql, sizeof sql - 1, &id, 1, user, receive, NULL) == RSQL_CANCELLED);
    assert(query(input, bytes, sql, sizeof sql - 1, NULL, 0, user, receive, report) == RSQL_ERROR);
    assert(query(input, bytes, sql, sizeof sql - 1, &id, 1, user, NULL, report) == RSQL_ERROR);
    assert(s.rows == 2 && s.errors == 2);

    s = (struct state){.stop = 1};
    assert(rattlesql_select_v0(kind, input, bytes, sql, sizeof sql - 1, &id, 1,
                               user, names, receive, report) == RSQL_CANCELLED);
    assert(s.headers == 1 && s.rows == 0 && s.errors == 0);
    s.stop = 0;
    assert(rattlesql_select_v0(kind, input, bytes, sql, sizeof sql - 1, &id, 1,
                               user, names, receive, report) == RSQL_OK);
    assert(s.headers == 2 && s.rows == 1 && s.errors == 0);
    assert(rattlesql_select_v0(2, input, bytes, sql, sizeof sql - 1, &id, 1,
                               user, names, receive, report) == RSQL_ERROR);
    assert(s.headers == 2 && s.rows == 1 && s.errors == 1);
}

/* A hot pair is path-only. Never make a detached image to check refusal. */
static int32_t transfer_fields(uintptr_t user, const rsql_field *fields, size_t count) {
    struct state *s = (struct state *)user;
    assert(count == 2 && !s->errors && fields[0].tag == RSQL_TEXT);
    if (!s->headers) {
        assert(fields[0].len == 4 && !memcmp(fields[0].data, "name", 4));
        assert(fields[1].tag == RSQL_TEXT && fields[1].len == 7 && !memcmp(fields[1].data, "credits", 7));
        s->headers++;
    } else {
        assert(s->rows < 2 && fields[1].tag == RSQL_INTEGER);
        const char *name = s->rows ? "Europa" : "Titan";
        assert(fields[0].len == strlen(name) && !memcmp(fields[0].data, name, strlen(name)));
        printf("%s %lld\n", name, (long long)fields[1].integer);
        s->rows++;
    }
    return 0;
}

static void transfer(const char *path, const char *sql, int hot) {
    struct state s = {0};
    int32_t result = rattlesql_select_v1(RSQL_PATH, (const uint8_t *)path, strlen(path),
        (const uint8_t *)sql, strlen(sql), NULL, 0, NULL, 0, (uintptr_t)&s,
        transfer_fields, transfer_fields, diagnostic, 0, NULL);
    if (hot) {
        assert(result == RSQL_ERROR && s.errors == 1 && s.code == RSQL_OPEN);
        assert(!s.headers && !s.rows);
    } else {
        assert(result == RSQL_OK && !s.errors && s.headers == 1 && s.rows == 2);
    }
}

/* Prefix text with its byte count so quotes, NULs and newlines survive.
 * Emit separate header/row markers to detect missing or extra callbacks. */
static int32_t note_fields(uintptr_t user, const rsql_field *fields, size_t count) {
    struct state *s = (struct state *)user;
    assert(!s->errors && s->headers == 1);
    for (size_t i = 0; i < count; i++) {
        const rsql_field *f = &fields[i];
        if (f->tag == RSQL_NULL) putchar('N');
        else if (f->tag == RSQL_INTEGER) printf("I%lld;", (long long)f->integer);
        else {
            assert(f->tag == RSQL_TEXT);
            printf("T%zu:", f->len);
            if (f->len) assert(fwrite(f->data, 1, f->len, stdout) == f->len);
        }
    }
    putchar('\n');
    return 0;
}

static int32_t note_header(uintptr_t user, const rsql_field *fields, size_t count) {
    struct state *s = (struct state *)user;
    assert(!s->headers && !s->rows);
    s->headers++;
    putchar('H');
    return note_fields(user, fields, count);
}

static int32_t note_row(uintptr_t user, const rsql_field *fields, size_t count) {
    struct state *s = (struct state *)user;
    s->rows++;
    putchar('R');
    return note_fields(user, fields, count);
}

static void notes(uint32_t kind, const uint8_t *data, size_t length, const char *sql,
                  const char *mode, int bound) {
    struct state s = {0};
    const rsql_parameter owner = {RSQL_INTEGER, 7, 0, 0};
    int32_t result = rattlesql_select_v1(kind, data, length, (const uint8_t *)sql, strlen(sql),
        bound ? &owner : NULL, bound, NULL, 0, (uintptr_t)&s, note_header, note_row, diagnostic, 0, NULL);
    if (!strcmp(mode, "ok")) {
        assert(result == RSQL_OK && s.headers == 1 && !s.errors);
    } else {
        assert(!strcmp(mode, "hot") || !strcmp(mode, "reject"));
        assert(result == RSQL_ERROR && s.errors == 1 && !s.headers && !s.rows);
        assert(s.code == (!strcmp(mode, "hot") ? RSQL_OPEN : RSQL_SQL));
    }
}

static uint8_t *read_image(const char *path, size_t *length) {
    FILE *file = fopen(path, "rb");
    assert(file && fseek(file, 0, SEEK_END) == 0);
    long size = ftell(file);
    assert(size > 0);
    rewind(file);
    uint8_t *image = malloc((size_t)size);
    assert(image && fread(image, 1, (size_t)size, file) == (size_t)size);
    assert(fclose(file) == 0);
    *length = (size_t)size;
    return image;
}

int main(int argc, char **argv) {
    if (argc == 6 && !strcmp(argv[1], "--notes")) {
        const char *mode = argv[2], *path = argv[3], *sql = argv[4];
        assert(!strcmp(argv[5], "0") || !strcmp(argv[5], "1"));
        int bound = argv[5][0] == '1';
        notes(RSQL_PATH, (const uint8_t *)path, strlen(path), sql, mode, bound);
        if (strcmp(mode, "hot")) {
            size_t size;
            uint8_t *image = read_image(path, &size);
            notes(RSQL_IMAGE, image, size, sql, mode, bound);
            free(image);
        }
        return 0;
    }
    if (argc == 4) {
        int hot = !strcmp(argv[1], "--hot");
        assert(hot || !strcmp(argv[1], "--recovered"));
        transfer(argv[2], argv[3], hot);
        return 0;
    }
    assert(argc == 2);
    exercise(RSQL_PATH, rattlesql_query_v0, (const uint8_t *)argv[1], strlen(argv[1]));

    size_t size;
    uint8_t *image = read_image(argv[1], &size);
    exercise(RSQL_IMAGE, rattlesql_query_image_v0, image, (size_t)size);
    free(image);
    const uint8_t sql[] = "SELECT * FROM t";
    struct state s = {0};
    assert(rattlesql_query_image_v0(NULL, 0, sql, sizeof sql - 1, NULL, 0,
                                    (uintptr_t)&s, receive, report) == RSQL_ERROR);
    assert(s.rows == 0 && s.errors == 1);
    return 0;
}
