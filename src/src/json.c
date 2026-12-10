#include "json.h"

#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static json *node(jtype type)
{
    json *j = xcalloc(1, sizeof *j);
    j->t = type;
    return j;
}
json *json_new_obj(void) { return node(J_OBJ); }
json *json_new_arr(void) { return node(J_ARR); }
json *json_new_null(void) { return node(J_NULL); }
json *json_new_bool(int b)
{
    json *j = node(J_BOOL);
    j->b = !!b;
    return j;
}
json *json_new_num(double n)
{
    json *j = node(J_NUM);
    j->n = n;
    return j;
}
json *json_new_strn(const char *s, size_t n)
{
    json *j = node(J_STR);
    j->s = xstrndup(s, n);
    j->slen = n;
    return j;
}
json *json_new_str(const char *s) { return json_new_strn(s, s ? strlen(s) : 0); }

void json_free(json *j)
{
    if (!j)
        return;
    for (size_t i = 0; i < j->len; ++i) {
        if (j->keys)
            free(j->keys[i]);
        json_free(j->items[i]);
    }
    free(j->keys);
    free(j->items);
    free(j->s);
    free(j);
}

static size_t lookup(const json *j, const char *key)
{
    for (size_t i = 0; i < j->len; ++i)
        if (!strcmp(j->keys[i], key))
            return i;
    return j->len;
}

static void insert(json *j, const char *key, json *value)
{
    size_t i = key ? lookup(j, key) : j->len;
    if (i < j->len)
        json_free(j->items[i]);
    else {
        if (i == j->cap) {
            if (i > SIZE_MAX / (2 * sizeof(void *)))
                abort();
            j->cap = i ? 2 * i : 4;
            j->items = xrealloc(j->items, j->cap * sizeof *j->items);
            if (key)
                j->keys = xrealloc(j->keys, j->cap * sizeof *j->keys);
        }
        if (key)
            j->keys[i] = xstrdup(key);
        ++j->len;
    }
    j->items[i] = value;
}

void json_set(json *j, const char *k, json *v)
{
    if (j && j->t == J_OBJ && k)
        insert(j, k, v);
    else
        json_free(v);
}
void json_push(json *j, json *v)
{
    if (j && j->t == J_ARR)
        insert(j, NULL, v);
    else
        json_free(v);
}
void json_set_str(json *j, const char *k, const char *s) { json_set(j, k, json_new_str(s)); }
void json_set_bool(json *j, const char *k, int b) { json_set(j, k, json_new_bool(b)); }
void json_set_num(json *j, const char *k, double n) { json_set(j, k, json_new_num(n)); }

json *json_get(const json *j, const char *k)
{
    if (!j || j->t != J_OBJ)
        return NULL;
    size_t i = lookup(j, k);
    return i == j->len ? NULL : j->items[i];
}
/*
 * The tree stores explicit string lengths, so a parsed value can contain a NUL byte.
 * Callers of this accessor expect C strings and receive NULL if that view would truncate
 * the value.
 */
const char *json_get_str(const json *j, const char *k)
{
    const json *v = json_get(j, k);
    return v && v->t == J_STR && strlen(v->s) == v->slen ? v->s : NULL;
}
double json_get_num(const json *j, const char *k, double fallback)
{
    const json *v = json_get(j, k);
    return v && v->t == J_NUM ? v->n : fallback;
}
int json_get_bool(const json *j, const char *k, int fallback)
{
    const json *v = json_get(j, k);
    return v && v->t == J_BOOL ? v->b : fallback;
}
json *json_clone(const json *j)
{
    if (!j)
        return json_new_null();
    json *copy = node(j->t);
    copy->b = j->b;
    copy->n = j->n;
    if (j->s) {
        copy->s = xstrndup(j->s, j->slen);
        copy->slen = j->slen;
    }
    for (size_t i = 0; i < j->len; ++i)
        insert(copy, j->keys ? j->keys[i] : NULL, json_clone(j->items[i]));
    return copy;
}

static size_t utf8(const unsigned char *s, size_t n)
{
    unsigned byte = s[0];
    size_t width = byte < 128 ? 1 : byte < 194 ? 0 : byte < 224 ? 2 : byte < 240 ? 3 : byte < 245 ? 4 : 0;
    if (!width || width > n)
        return 0;
    for (size_t i = 1; i < width; ++i)
        if ((s[i] & 192) != 128)
            return 0;
    if ((byte == 224 && s[1] < 160) || (byte == 237 && s[1] >= 160) || (byte == 240 && s[1] < 144) ||
        (byte == 244 && s[1] >= 144))
        return 0;
    return width;
}

void json_escape_into(sbuf *b, const char *s, size_t n)
{
    sb_putc(b, '"');
    while (n) {
        unsigned char c = (unsigned char)*s;
        size_t width = utf8((const unsigned char *)s, n);
        if (!width) {
            sb_puts(b, "\\ufffd");
            width = 1;
        } else if (c == '"' || c == '\\') {
            sb_putc(b, '\\');
            sb_putc(b, (char)c);
        } else if (c < 32)
            sb_printf(b, "\\u%04x", c);
        else
            sb_append(b, s, width);
        s += width;
        n -= width;
    }
    sb_putc(b, '"');
}

void json_dump_into(sbuf *b, const json *j)
{
    if (!j || j->t == J_NULL) {
        sb_puts(b, "null");
        return;
    }
    switch (j->t) {
    case J_STR:
        json_escape_into(b, j->s, j->slen);
        break;
    case J_BOOL:
        sb_puts(b, j->b ? "true" : "false");
        break;
    case J_NUM:
        if (isfinite(j->n))
            sb_printf(b, "%.17g", j->n);
        else
            sb_puts(b, "null");
        break;
    case J_ARR:
    case J_OBJ:
        sb_putc(b, j->t == J_OBJ ? '{' : '[');
        for (size_t i = 0; i < j->len; ++i) {
            if (i)
                sb_putc(b, ',');
            if (j->keys) {
                json_escape_into(b, j->keys[i], strlen(j->keys[i]));
                sb_putc(b, ':');
            }
            json_dump_into(b, j->items[i]);
        }
        sb_putc(b, j->t == J_OBJ ? '}' : ']');
        break;
    case J_NULL:
        break;
    }
}
char *json_dump(const json *j)
{
    sbuf b = {0};
    json_dump_into(&b, j);
    return sb_take(&b);
}

typedef struct {
    const char *at, *end;
} reader;
static int take(reader *r, char c)
{
    if (r->at == r->end || *r->at != c)
        return 0;
    ++r->at;
    return 1;
}
static void space(reader *r)
{
    while (r->at < r->end && (*r->at == ' ' || *r->at == '\t' || *r->at == '\n' || *r->at == '\r'))
        ++r->at;
}
static int hex4(reader *r)
{
    if (r->end - r->at < 4)
        return -1;
    int value = 0;
    for (int i = 0; i < 4; ++i) {
        int c = tolower((unsigned char)*r->at++);
        int digit = isdigit(c) ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
        if (digit < 0)
            return -1;
        value = value * 16 + digit;
    }
    return value;
}

static int escape(reader *r, sbuf *b)
{
    if (r->at == r->end)
        return 0;
    char c = *r->at++;
    if (c != 'u') {
        static const char keys[] = "\"\\/bfnrt", values[] = "\"\\/\b\f\n\r\t";
        const char *key = c ? strchr(keys, c) : NULL;
        if (!key)
            return 0;
        sb_putc(b, values[key - keys]);
        return 1;
    }
    int cp = hex4(r);
    if (cp < 0 || (cp >= 0xdc00 && cp <= 0xdfff))
        return 0;
    if (cp >= 0xd800 && cp <= 0xdbff) {
        if (!take(r, '\\') || !take(r, 'u'))
            return 0;
        int low = hex4(r);
        if (low < 0xdc00 || low > 0xdfff)
            return 0;
        cp = 0x10000 + ((cp - 0xd800) << 10) + (low - 0xdc00);
    }
    if (cp < 128)
        sb_putc(b, (char)cp);
    else {
        int shift = cp < 2048 ? 6 : cp < 65536 ? 12 : 18;
        sb_putc(b, (char)((shift == 6 ? 192 : shift == 12 ? 224 : 240) | (cp >> shift)));
        while (shift) {
            shift -= 6;
            sb_putc(b, (char)(128 | ((cp >> shift) & 63)));
        }
    }
    return 1;
}

static json *string_value(reader *r)
{
    sbuf b = {0};
    while (r->at < r->end) {
        if (take(r, '"')) {
            json *j = node(J_STR);
            j->slen = b.len;
            j->s = sb_take(&b);
            return j;
        }
        if (take(r, '\\')) {
            if (escape(r, &b))
                continue;
            break;
        }
        size_t width = utf8((const unsigned char *)r->at, (size_t)(r->end - r->at));
        if (!width || (unsigned char)*r->at < 32)
            break;
        sb_append(&b, r->at, width);
        r->at += width;
    }
    sb_free(&b);
    return NULL;
}

static int digits(reader *r)
{
    const char *start = r->at;
    while (r->at < r->end && isdigit((unsigned char)*r->at))
        ++r->at;
    return r->at != start;
}

static json *number(reader *r)
{
    const char *start = r->at;
    take(r, '-');
    if (!take(r, '0') && !digits(r))
        return NULL;
    if (take(r, '.') && !digits(r))
        return NULL;
    if (take(r, 'e') || take(r, 'E')) {
        if (!take(r, '+'))
            take(r, '-');
        if (!digits(r))
            return NULL;
    }
    char *s = xstrndup(start, (size_t)(r->at - start));
    double n = strtod(s, NULL);
    free(s);
    return isfinite(n) ? json_new_num(n) : NULL;
}

/*
 * Each recursive call consumes one value from the shared cursor. A container owns the
 * children already inserted into it, so freeing a partial container also releases those
 * children on a parse error.
 */
static json *parse(reader *r, unsigned depth)
{
    space(r);
    if (depth > 128 || r->at == r->end)
        return NULL;
    if (take(r, '"'))
        return string_value(r);
    int object = take(r, '{');
    if (object || take(r, '[')) {
        char close = object ? '}' : ']';
        json *j = object ? json_new_obj() : json_new_arr();
        space(r);
        if (take(r, close))
            return j;
        do {
            json *key = NULL;
            space(r);
            if (object) {
                if (!take(r, '"') || !(key = string_value(r)))
                    break;
                space(r);
                if (strlen(key->s) != key->slen || !take(r, ':')) {
                    json_free(key);
                    break;
                }
            }
            json *v = parse(r, depth + 1);
            if (!v) {
                json_free(key);
                break;
            }
            insert(j, key ? key->s : NULL, v);
            json_free(key);
            space(r);
            if (take(r, close))
                return j;
        } while (take(r, ','));
        json_free(j);
        return NULL;
    }
    static const char *const literals[] = {"null", "false", "true"};
    for (int i = 0; i < 3; ++i) {
        size_t n = strlen(literals[i]);
        if ((size_t)(r->end - r->at) >= n && !memcmp(r->at, literals[i], n)) {
            r->at += n;
            return i ? json_new_bool(i == 2) : json_new_null();
        }
    }
    return number(r);
}

json *json_parse(const char *src, size_t n, char *err, size_t cap)
{
    reader r = {src, src + n};
    json *j = parse(&r, 0);
    space(&r);
    if (j && r.at == r.end)
        return j;
    json_free(j);
    if (err && cap)
        snprintf(err, cap, "invalid JSON at byte %zu", (size_t)(r.at - src));
    return NULL;
}
