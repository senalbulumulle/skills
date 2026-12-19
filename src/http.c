#define _POSIX_C_SOURCE 200809L
#include "http.h"

#include <curl/curl.h>
#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>

_Thread_local atomic_int *http_cancel;
static int interrupted(void *ctx, curl_off_t a, curl_off_t b, curl_off_t c, curl_off_t d)
{
    return atomic_load((atomic_int *)ctx);
}

static pthread_once_t once = PTHREAD_ONCE_INIT;
static CURLcode curl_ready;
static void init_curl(void) { curl_ready = curl_global_init(CURL_GLOBAL_DEFAULT); }

/*
 * libcurl invokes this callback for each response fragment. Returning zero for a fragment
 * that would exceed the capture limit aborts the transfer and propagates a transport
 * error.
 */
static size_t receive(char *data, size_t size, size_t count, void *dest)
{
    sbuf *response = dest;
    size_t bytes = size * count;
    if (bytes > 64u * 1024 * 1024 - response->len)
        return 0;
    sb_append(response, data, bytes);
    return bytes;
}

int http_request(const char *method, const char *url, const char *headers, const char *body, size_t length,
                 int timeout, int *status, sbuf *response, char *err, size_t cap)
{
    *status = 0;
    pthread_once(&once, init_curl);
    CURL *curl = curl_ready == CURLE_OK ? curl_easy_init() : NULL;
    if (!curl) {
        snprintf(err, cap, "could not initialize HTTP client");
        return -1;
    }
    struct curl_slist *list = curl_slist_append(NULL, "Content-Type: application/json");
    char *copy = xstrdup(headers), *save = NULL;
    for (char *line = strtok_r(copy, "\r\n", &save); line; line = strtok_r(NULL, "\r\n", &save)) {
        struct curl_slist *next = curl_slist_append(list, line);
        if (!next) {
            free(copy);
            curl_slist_free_all(list);
            curl_easy_cleanup(curl);
            snprintf(err, cap, "out of memory");
            return -1;
        }
        list = next;
    }
    curl_easy_setopt(curl, CURLOPT_URL, url);
    curl_easy_setopt(curl, CURLOPT_NOPROXY, "*");
    curl_easy_setopt(curl, CURLOPT_NOSIGNAL, 1L);
    curl_easy_setopt(curl, CURLOPT_TIMEOUT, (long)timeout);
    curl_easy_setopt(curl, CURLOPT_HTTPHEADER, list);
    curl_easy_setopt(curl, CURLOPT_CUSTOMREQUEST, method);
    curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, receive);
    curl_easy_setopt(curl, CURLOPT_WRITEDATA, response);
    if (body) {
        curl_easy_setopt(curl, CURLOPT_POSTFIELDS, body);
        curl_easy_setopt(curl, CURLOPT_POSTFIELDSIZE_LARGE, (curl_off_t)length);
    }
    if (http_cancel) {
        curl_easy_setopt(curl, CURLOPT_NOPROGRESS, 0L);
        curl_easy_setopt(curl, CURLOPT_XFERINFOFUNCTION, interrupted);
        curl_easy_setopt(curl, CURLOPT_XFERINFODATA, http_cancel);
    }
    CURLcode result = curl_easy_perform(curl);
    long code = 0;
    curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &code);
    *status = (int)code;
    if (result != CURLE_OK)
        snprintf(err, cap, "HTTP request failed: %s", curl_easy_strerror(result));
    curl_easy_cleanup(curl);
    curl_slist_free_all(list);
    free(copy);
    return result == CURLE_OK ? 0 : -1;
}

const char *http_reason(int code)
{
    static const struct {
        int code;
        const char *text;
    } reasons[] = {{200, "OK"},
                   {204, "No Content"},
                   {400, "Bad Request"},
                   {401, "Unauthorized"},
                   {404, "Not Found"},
                   {405, "Method Not Allowed"},
                   {408, "Request Timeout"},
                   {411, "Length Required"},
                   {413, "Payload Too Large"},
                   {431, "Request Header Fields Too Large"},
                   {500, "Internal Server Error"},
                   {501, "Not Implemented"},
                   {502, "Bad Gateway"},
                   {503, "Service Unavailable"}};
    for (size_t i = 0; i < sizeof reasons / sizeof reasons[0]; ++i)
        if (reasons[i].code == code)
            return reasons[i].text;
    return "Unknown";
}

int write_all(int fd, const char *data, size_t length)
{
    while (length) {
        ssize_t n = write(fd, data, length);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return -1;
        data += n;
        length -= (size_t)n;
    }
    return 0;
}

int http_send(int fd, int code, const char *type, const char *body, size_t length)
{
    sbuf headers = {0};
    sb_printf(&headers,
              "HTTP/1.1 %d %s\r\nConnection: close\r\nCache-Control: no-store\r\n"
              "Content-Type: %s\r\nContent-Length: %zu\r\n\r\n",
              code, http_reason(code), type ? type : "application/json", length);
    int rc = write_all(fd, headers.s, headers.len);
    sb_free(&headers);
    return rc ? rc : write_all(fd, body, length);
}

static int read_block(int fd, char *dst, size_t max, long long deadline, size_t *count)
{
    struct pollfd p = {.fd = fd, .events = POLLIN};
    for (;;) {
        long long left = deadline - now_ms();
        if (left <= 0)
            return 408;
        int ready = poll(&p, 1, left > INT_MAX ? INT_MAX : (int)left);
        if (ready < 0 && errno == EINTR)
            continue;
        if (ready <= 0)
            return ready ? -1 : 408;
        ssize_t n = read(fd, dst, max);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return -1;
        *count = (size_t)n;
        return 0;
    }
}

static int headers(char *line, http_req *req, size_t limit, size_t *length)
{
    char *next = strstr(line, "\r\n");
    if (next) {
        *next = 0;
        next += 2;
    }
    char *path = strchr(line, ' ');
    if (!path)
        return 400;
    *path++ = 0;
    char *ver = strchr(path, ' ');
    if (!ver)
        return 400;
    *ver++ = 0;
    if ((strcmp(ver, "HTTP/1.1") && strcmp(ver, "HTTP/1.0")) || !*line || *path != '/' ||
        strlen(line) >= sizeof req->method || strlen(path) >= sizeof req->path)
        return 400;
    strcpy(req->method, line);
    strcpy(req->path, path);
    int has_length = 0;
    while (next && *next) {
        line = next;
        next = strstr(line, "\r\n");
        if (next) {
            *next = 0;
            next += 2;
        }
        char *value = strchr(line, ':');
        if (!value)
            return 400;
        *value++ = 0;
        str_trim(value);
        if (!strcasecmp(line, "Content-Length")) {
            if (has_length++ || !*value)
                return 400;
            for (; *value; ++value) {
                if (!isdigit((unsigned char)*value))
                    return 400;
                unsigned digit = (unsigned)(*value - '0');
                if (*length > limit / 10 || (*length == limit / 10 && digit > limit % 10))
                    return 413;
                *length = *length * 10 + digit;
            }
        } else if (!strcasecmp(line, "Transfer-Encoding"))
            return 501;
        else if (!strcasecmp(line, "Authorization")) {
            if (*req->authorization || strlen(value) >= sizeof req->authorization)
                return 400;
            strcpy(req->authorization, value);
        } else if (!strcasecmp(line, "Content-Type")) {
            if (strlen(value) >= sizeof req->content_type)
                return 400;
            strcpy(req->content_type, value);
        }
    }
    return 0;
}

int http_read_request(int fd, size_t limit, int timeout, http_req *req)
{
    *req = (http_req){0};
    sbuf raw = {0};
    char block[4096], *end = NULL;
    long long deadline = now_ms() + 1000LL * timeout;
    int rc = 0;
    size_t n, length = 0;
    while (!end) {
        if ((rc = read_block(fd, block, sizeof block, deadline, &n)))
            goto done;
        /*
         * The four-byte header delimiter can straddle two reads. Resume the search three
         * bytes before the old end, then retain any bytes after the delimiter as the
         * beginning of the body.
         */
        size_t start = raw.len > 3 ? raw.len - 3 : 0;
        sb_append(&raw, block, n);
        end = strstr(raw.s + start, "\r\n\r\n");
        if ((end ? (size_t)(end - raw.s) : raw.len) > 65536) {
            rc = 431;
            goto done;
        }
    }
    if (memchr(raw.s, 0, (size_t)(end - raw.s))) {
        rc = 400;
        goto done;
    }
    *end = 0;
    if ((rc = headers(raw.s, req, limit, &length)))
        goto done;
    req->body = xmalloc(length + 1);
    size_t available = raw.len - (size_t)(end + 4 - raw.s);
    req->body_len = available < length ? available : length;
    memcpy(req->body, end + 4, req->body_len);
    while (req->body_len < length) {
        rc = read_block(fd, req->body + req->body_len, length - req->body_len, deadline, &n);
        if (rc) {
            http_req_free(req);
            goto done;
        }
        req->body_len += n;
    }
    req->body[length] = 0;
done:
    sb_free(&raw);
    return rc;
}

void http_req_free(http_req *req)
{
    free(req->body);
    *req = (http_req){0};
}
