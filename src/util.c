#define _POSIX_C_SOURCE 200809L
#include "util.h"
#include <ctype.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>

int g_log_level = LOG_INFO;

static void *checked(void *p)
{
    if (!p) {
        fputs("hybrid-llms: allocation failed\n", stderr);
        abort();
    }
    return p;
}
void *xmalloc(size_t n) { return checked(malloc(n ? n : 1)); }
void *xcalloc(size_t n, size_t size) { return checked(calloc(n ? n : 1, size ? size : 1)); }
void *xrealloc(void *old, size_t n) { return checked(realloc(old, n ? n : 1)); }
char *xstrndup(const char *s, size_t n)
{
    if (n == SIZE_MAX)
        abort();
    char *copy = xmalloc(n + 1);
    if (n)
        memcpy(copy, s, n);
    copy[n] = 0;
    return copy;
}
char *xstrdup(const char *s) { return xstrndup(s, s ? strlen(s) : 0); }
void sb_init(sbuf *s) { *s = (sbuf){0}; }
void sb_free(sbuf *s)
{
    free(s->s);
    sb_init(s);
}
void sb_reset(sbuf *s)
{
    s->len = 0;
    if (s->s)
        *s->s = 0;
}

static void reserve(sbuf *s, size_t n)
{
    if (n >= SIZE_MAX - s->len)
        abort();
    size_t required = s->len + n + 1;
    if (required <= s->cap)
        return;
    size_t next = s->cap <= SIZE_MAX / 2 ? s->cap * 2 : SIZE_MAX;
    if (next < 64)
        next = 64;
    s->cap = next < required ? required : next;
    s->s = xrealloc(s->s, s->cap);
}
void sb_append(sbuf *s, const char *data, size_t n)
{
    reserve(s, n);
    if (n)
        memcpy(s->s + s->len, data, n);
    s->len += n;
    s->s[s->len] = 0;
}
void sb_puts(sbuf *s, const char *v) { sb_append(s, v, strlen(v)); }
void sb_putc(sbuf *s, char v) { sb_append(s, &v, 1); }
void sb_printf(sbuf *s, const char *fmt, ...)
{
    va_list args, measure;
    va_start(args, fmt);
    va_copy(measure, args);
    int n = vsnprintf(NULL, 0, fmt, measure);
    va_end(measure);
    if (n >= 0) {
        reserve(s, (size_t)n);
        vsnprintf(s->s + s->len, (size_t)n + 1, fmt, args);
        s->len += (size_t)n;
    }
    va_end(args);
}
/*
 * Transfer the backing allocation to the caller and reset the buffer for reuse. An empty
 * buffer also yields an owned string so callers can use the same cleanup path.
 */
char *sb_take(sbuf *s)
{
    char *p = s->s;
    sb_init(s);
    return p ? p : xstrdup("");
}
char *str_trim(char *s)
{
    char *first = s;
    while (isspace((unsigned char)*first))
        ++first;
    char *end = first + strlen(first);
    while (end > first && isspace((unsigned char)end[-1]))
        --end;
    size_t n = (size_t)(end - first);
    memmove(s, first, n);
    s[n] = 0;
    return s;
}
void str_strip_ansi(char *s)
{
    char *dest = s;
    while (*s) {
        if (*s++ != 27) {
            *dest++ = s[-1];
            continue;
        }
        if (*s == '[') {
            ++s;
            while (*s && ((unsigned char)*s < 64 || (unsigned char)*s > 126))
                ++s;
        } else if (*s == ']') {
            ++s;
            while (*s && *s != 7 && !(*s == 27 && s[1] == '\\'))
                ++s;
            if (*s == 27)
                ++s;
        }
        if (*s)
            ++s;
    }
    *dest = 0;
}
/*
 * Compact the visible spans in place as reasoning blocks are skipped. An opening tag
 * without a closing tag hides the remaining suffix, which may still contain reasoning
 * text.
 */
void str_strip_think(char *s)
{
    char *out = s, *start;
    while ((start = strstr(s, "<think>"))) {
        size_t n = (size_t)(start - s);
        memmove(out, s, n);
        out += n;
        char *end = strstr(start + 7, "</think>");
        if (!end) {
            *out = 0;
            return;
        }
        s = end + 8;
    }
    memmove(out, s, strlen(s) + 1);
}
int str_ieq(const char *a, const char *b) { return a && b && !strcasecmp(a, b); }
size_t est_tokens(size_t bytes) { return bytes / 4 + (bytes % 4 != 0); }
long long now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return 1000LL * t.tv_sec + t.tv_nsec / 1000000;
}
void log_msg(int level, const char *fmt, ...)
{
    if (level > g_log_level)
        return;
    static const char *const names[] = {"error", "warn", "info", "debug"};
    va_list args;
    va_start(args, fmt);
    flockfile(stderr);
    fprintf(stderr, "hybrid-llms[%s] ", names[level]);
    vfprintf(stderr, fmt, args);
    fputc('\n', stderr);
    funlockfile(stderr);
    va_end(args);
}
