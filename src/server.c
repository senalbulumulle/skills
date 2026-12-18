#define _POSIX_C_SOURCE 200809L
#include "server.h"
#include "research.h"
#include "http.h"
#include "hybrid.h"
#include "local.h"
#include "ui_events.h"

#include <errno.h>
#include <math.h>
#include <netdb.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

typedef struct {
    const config *cfg;
    pthread_mutex_t lock;
    pthread_cond_t drained;
    int active;
} listener;
typedef struct {
    listener *owner;
    int fd;
} connection;

static volatile sig_atomic_t stopping;
static atomic_ulong sequence;
static void shutdown_signal(int sig)
{
    (void)sig;
    stopping = 1;
}

static void send_object(int fd, int code, json *data)
{
    char *wire = json_dump(data);
    http_send(fd, code, "application/json", wire, strlen(wire));
    free(wire);
    json_free(data);
}
static void error_response(int fd, int code, const char *type, const char *message)
{
    ui_http_fault(code, type);
    json *e = json_new_obj(), *obj = json_new_obj();
    json_set_str(e, "message", message);
    json_set_str(e, "type", type);
    json_set(obj, "error", e);
    send_object(fd, code, obj);
}
static void add_model(json *list, const char *name, const char *owner)
{
    json *entry = json_new_obj();
    json_set_str(entry, "object", "model");
    json_set_str(entry, "id", name);
    json_set_num(entry, "created", (double)time(NULL));
    json_set_str(entry, "owned_by", owner);
    json_push(list, entry);
}
static json *model_list_response(const config *c)
{
    json *list = json_new_arr(), *result = json_new_obj();
    add_model(list, "hybrid", "hybrid-llms");
    for (strategy s = S_AUTO; s <= S_COMPRESS; ++s) {
        char route[64];
        snprintf(route, sizeof route, "hybrid/%s", strategy_name(s));
        add_model(list, route, "hybrid-llms");
    }
    add_model(list, "local", "hybrid-llms");
    add_model(list, "cloud/codex", "hybrid-llms");
    char err[256];
    json *models = local_models_json(c, err, sizeof err);
    for (size_t i = 0; models && i < models->len; ++i) {
        sbuf name = {0};
        sb_printf(&name, "local/%s", json_get_str(models->items[i], "name"));
        add_model(list, name.s, "local");
        sb_free(&name);
    }
    json_free(models);
    json_set_str(result, "object", "list");
    json_set(result, "data", list);
    return result;
}

static int options(hybrid_req *q, const json *params)
{
    if (params && params->t != J_OBJ)
        return -1;
    const char *s = json_get_str(params, "strategy"), *cloud = json_get_str(params, "cloud");
    if (json_get(params, "strategy") && strategy_parse(s, &q->strat))
        return -1;
    if (json_get(params, "cloud") && cloud_parse(cloud, &q->cloud))
        return -1;
    const json *threshold = json_get(params, "threshold");
    if (threshold) {
        if (threshold->t != J_NUM || threshold->n < 0 || threshold->n > 100 ||
            floor(threshold->n) != threshold->n)
            return -1;
        q->threshold = (int)threshold->n;
    }
    q->context = json_get_str(params, "context");
    if (json_get(params, "local_model"))
        q->local_model = json_get_str(params, "local_model");
    return 0;
}

static int route(const char *name, hybrid_req *q, int *local)
{
    if (!strcmp(name, "hybrid"))
        return 0;
    if (!strcmp(name, "local") || !strncmp(name, "local/", 6)) {
        *local = 1;
        q->local_model = name[5] ? name + 6 : NULL;
        return 0;
    }
    if (!strcmp(name, "codex") || !strcmp(name, "cloud/codex")) {
        q->strat = S_CLOUD;
        q->cloud = CLOUD_CODEX;
        return 0;
    }
    if (strncmp(name, "hybrid/", 7))
        return -1;
    const char *slash = strchr(name + 7, '/');
    if (!slash)
        return strategy_parse(name + 7, &q->strat);
    char *part = xstrndup(name + 7, (size_t)(slash - name - 7));
    int rc = strategy_parse(part, &q->strat) || cloud_parse(slash + 1, &q->cloud);
    free(part);
    return rc;
}

static json *conversation(const json *source, sbuf *system, sbuf *prompt, size_t *bytes)
{
    json *messages = json_new_arr();
    if (!source || source->t != J_ARR)
        return messages;
    const char *last = NULL;
    size_t turns = 0;
    for (size_t i = 0; i < source->len; ++i) {
        const json *item = source->items[i], *content = json_get(item, "content");
        const char *role = json_get_str(item, "role");
        if (!role)
            continue;
        if (!strcmp(role, "developer"))
            role = "system";
        if (strcmp(role, "user") && strcmp(role, "assistant") && strcmp(role, "system"))
            continue;
        sbuf value = {0};
        const char *text = json_get_str(item, "content");
        if (text)
            sb_puts(&value, text);
        else if (content && content->t == J_ARR) {
            for (size_t j = 0; j < content->len; ++j) {
                const char *part = json_get_str(content->items[j], "text"),
                           *type = json_get_str(content->items[j], "type");
                if (part && (!type || !strcmp(type, "text")))
                    sb_printf(&value, "%s%s", value.len ? "\n" : "", part);
            }
        }
        json *msg = json_new_obj();
        json_set_str(msg, "role", role);
        json_set_str(msg, "content", value.s);
        json_push(messages, msg);
        text = json_get_str(msg, "content");
        if (!strcmp(role, "system"))
            sb_printf(system, "%s%s", system->len ? "\n\n" : "", text);
        else {
            ++turns;
            last = !strcmp(role, "user") ? text : NULL;
            sb_printf(prompt, "%s: %s\n", role, text);
        }
        *bytes += value.len;
        sb_free(&value);
    }
    if (turns == 1 && last) {
        sb_reset(prompt);
        sb_puts(prompt, last);
    }
    return messages;
}

/*
 * Inference has already produced the full answer at this point. For streaming clients,
 * package it as one content event followed by a stop event and the end-of-stream marker.
 */
static void completion(int fd, const char *model, const char *answer, int stream, size_t input,
                       json *metadata)
{
    json *result = json_new_obj(), *choices = json_new_arr(), *choice = json_new_obj(),
         *message = json_new_obj();
    time_t now = time(NULL);
    char id[80];
    snprintf(id, sizeof id, "chatcmpl-hybrid-%lld-%lu", (long long)now, atomic_fetch_add(&sequence, 1));
    json_set_str(result, "id", id);
    json_set_str(result, "model", model);
    json_set_num(result, "created", (double)now);
    json_set_str(result, "object", stream ? "chat.completion.chunk" : "chat.completion");
    json_set_str(message, "role", "assistant");
    json_set_str(message, "content", answer);
    json_set_num(choice, "index", 0);
    json_set_str(choice, "finish_reason", "stop");
    json_set(choice, stream ? "delta" : "message", message);
    json_push(choices, choice);
    json_set(result, "choices", choices);
    if (stream) {
        json_set(choice, "finish_reason", json_new_null());
        char *text = json_dump(result);
        sbuf data = {0};
        sb_printf(&data, "data: %s\n\n", text);
        free(text);
        json_set_str(choice, "finish_reason", "stop");
        json_set(choice, "delta", json_new_obj());
        text = json_dump(result);
        sb_printf(&data, "data: %s\n\ndata: [DONE]\n\n", text);
        http_send(fd, 200, "text/event-stream", data.s, data.len);
        sb_free(&data);
        free(text);
        json_free(result);
        json_free(metadata);
    } else {
        json *usage = json_new_obj();
        size_t in = est_tokens(input), out = est_tokens(strlen(answer));
        json_set_num(usage, "prompt_tokens", (double)in);
        json_set_num(usage, "completion_tokens", (double)out);
        json_set_num(usage, "total_tokens", (double)(in + out));
        json_set(result, "usage", usage);
        if (metadata)
            json_set(result, "hybrid", metadata);
        send_object(fd, 200, result);
    }
}

static void inference(int fd, const config *c, const json *data, int chat)
{
    hybrid_req q = {.threshold = -1};
    strategy_parse(c->default_strategy, &q.strat);
    cloud_parse(c->default_cloud, &q.cloud);
    const char *name = json_get_str(data, "model");
    if (!name || !*name)
        name = "hybrid";
    int local = 0;
    if ((chat && route(name, &q, &local)) || options(&q, chat ? json_get(data, "hybrid") : data)) {
        error_response(fd, 400, "invalid_request_error", "Invalid model or hybrid options");
        return;
    }
    sbuf prompt = {0}, system = {0}, answer = {0};
    json *messages = NULL, *result = NULL;
    size_t input = 0;
    if (chat) {
        messages = conversation(json_get(data, "messages"), &system, &prompt, &input);
        q.prompt = prompt.s;
        q.system = system.s;
    } else {
        q.prompt = json_get_str(data, "prompt");
        q.system = json_get_str(data, "system");
    }
    if (!(local && messages && messages->len) && (!q.prompt || !*q.prompt)) {
        error_response(fd, 400, "invalid_request_error", "Missing prompt or chat messages");
        goto done;
    }
    char err[1024];
    int rc;
    if (local) {
        ui_run ui = ui_direct_start("local");
        rc = local_chat(c, messages, q.local_model, &answer, NULL, 0, err, sizeof err);
        ui_direct_end(&ui, rc);
    } else {
        hybrid_res r;
        rc = hybrid_run(c, &q, &r, err, sizeof err);
        if (!rc) {
            result = hybrid_res_json(&r, &q);
            if (chat) {
                sb_puts(&answer, r.answer);
                json_set(result, "answer", json_new_null());
            }
        }
        hybrid_res_free(&r);
    }
    if (rc)
        error_response(fd, 502, "backend_error", err);
    else if (chat)
        completion(fd, name, answer.s, json_get_bool(data, "stream", 0), input, result);
    else
        send_object(fd, 200, result);
done:
    json_free(messages);
    sb_free(&prompt);
    sb_free(&system);
    sb_free(&answer);
}

static int authorized(const config *c, const char *header)
{
    if (!*c->token)
        return 1;
    if (strncmp(header, "Bearer ", 7))
        return 0;
    const char *given = header + 7;
    size_t actual = strlen(given), expected = strlen(c->token);
    unsigned diff = (actual != expected);
    for (size_t i = 0; i < expected; ++i)
        diff |= (unsigned char)c->token[i] ^ (i < actual ? (unsigned char)given[i] : 0);
    return diff == 0;
}

static void handle(connection *conn, http_req *req)
{
    int fd = conn->fd;
    const config *c = conn->owner->cfg;
    char *path = req->path;
    path[strcspn(path, "?")] = 0;
    if (!strcmp(path, "/health")) {
        json *r = json_new_obj();
        json_set_str(r, "status", "ok");
        json_set_str(r, "version", HYBRID_VERSION);
        send_object(fd, 200, r);
        return;
    }
    if (!authorized(c, req->authorization)) {
        error_response(fd, 401, "authentication_error", "Invalid bearer token");
        return;
    }
    int models = !strcmp(path, "/v1/models") || !strcmp(path, "/models");
    int status = !strcmp(path, "/v1/status"), hybrid = !strcmp(path, "/v1/hybrid");
    int chat = !strcmp(path, "/v1/chat/completions") || !strcmp(path, "/chat/completions");
    int research = !strcmp(path, "/v1/research");
    if (!models && !status && !hybrid && !chat && !research) {
        error_response(fd, 404, "not_found", "Unknown endpoint");
        return;
    }
    if (strcmp(req->method, (models || status) ? "GET" : "POST")) {
        error_response(fd, 405, "invalid_request_error", "Unsupported method");
        return;
    }
    config request_config;
    config_for_request(&request_config, c);
    c = &request_config;
    if (models)
        send_object(fd, 200, model_list_response(c));
    else if (status) {
        json *r = json_new_obj();
        json_set_str(r, "version", HYBRID_VERSION);
        json_set(r, "local", local_status_json(c));
        json_set(r, "cloud", cloud_status_json(c));
        json_set_str(r, "default_cloud", c->default_cloud);
        json_set_str(r, "default_strategy", c->default_strategy);
        send_object(fd, 200, r);
    } else {
        json *body = json_parse(req->body, req->body_len, NULL, 0);
        if (!body || body->t != J_OBJ)
            error_response(fd, 400, "invalid_request_error", "Expected a JSON object");
        else if (research) {
            int code;
            char *text = research_execute(c, body, &code);
            if (!code)
                http_send(fd, 200, "application/json", text, strlen(text));
            else if (code == -32602)
                error_response(fd, 400, "invalid_request_error", text);
            else
                error_response(fd, 502, "backend_error", text);
            hybrid_research_free(text);
        } else
            inference(fd, c, body, chat);
        json_free(body);
    }
}

static void *work(void *opaque)
{
    connection *conn = opaque;
    http_req req;
    int rc = http_read_request(conn->fd, conn->owner->cfg->max_body, 30, &req);
    if (!rc) {
        handle(conn, &req);
        http_req_free(&req);
    } else if (rc > 0)
        error_response(conn->fd, rc, "invalid_request_error", http_reason(rc));
    close(conn->fd);
    listener *s = conn->owner;
    free(conn);
    pthread_mutex_lock(&s->lock);
    --s->active;
    pthread_cond_signal(&s->drained);
    pthread_mutex_unlock(&s->lock);
    return NULL;
}

static int bind_port(const config *c)
{
    struct addrinfo hints = {.ai_family = AF_UNSPEC, .ai_socktype = SOCK_STREAM}, *addresses;
    char port[16];
    snprintf(port, sizeof port, "%d", c->port);
    int rc = getaddrinfo(c->listen_addr, port, &hints, &addresses);
    if (rc) {
        fprintf(stderr, "listen: %s\n", gai_strerror(rc));
        return -1;
    }
    int fd = -1, one = 1;
    for (struct addrinfo *p = addresses; p; p = p->ai_next) {
        fd = socket(p->ai_family, p->ai_socktype, p->ai_protocol);
        if (fd < 0)
            continue;
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
        if (!bind(fd, p->ai_addr, p->ai_addrlen) && !listen(fd, 64))
            break;
        close(fd);
        fd = -1;
    }
    freeaddrinfo(addresses);
    if (fd < 0)
        perror("listen");
    return fd;
}
int server_main(const config *c)
{
    int fd = bind_port(c);
    if (fd < 0)
        return 1;
    listener s = {.cfg = c, .lock = PTHREAD_MUTEX_INITIALIZER, .drained = PTHREAD_COND_INITIALIZER};
    struct sigaction sa = {.sa_handler = shutdown_signal};
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);
    struct pollfd p = {fd, POLLIN, 0};
    while (!stopping) {
        int ready = poll(&p, 1, 200);
        if (ready < 0 && errno == EINTR)
            continue;
        if (ready < 0)
            break;
        if (!ready)
            continue;
        int client = accept(fd, NULL, NULL);
        if (client < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        struct timeval timeout = {.tv_sec = 30};
        setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout);
        pthread_mutex_lock(&s.lock);
        int busy = s.active >= c->max_conns;
        if (!busy)
            ++s.active;
        pthread_mutex_unlock(&s.lock);
        if (busy) {
            error_response(client, 503, "server_busy", "Too many active requests");
            close(client);
            continue;
        }
        connection *conn = xmalloc(sizeof *conn);
        *conn = (connection){.owner = &s, .fd = client};
        pthread_t t;
        if (!pthread_create(&t, NULL, work, conn))
            pthread_detach(t);
        else
            work(conn);
    }
    close(fd);
    pthread_mutex_lock(&s.lock);
    /*
     * Workers retain a pointer to the listener on this stack. Wait for the final worker to
     * release its slot before destroying the synchronization objects and returning.
     */
    while (s.active)
        pthread_cond_wait(&s.drained, &s.lock);
    pthread_mutex_unlock(&s.lock);
    pthread_mutex_destroy(&s.lock);
    pthread_cond_destroy(&s.drained);
    return stopping ? 0 : 1;
}
