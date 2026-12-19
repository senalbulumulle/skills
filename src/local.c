#include "local.h"
#include "engine.h"
#include "http.h"

#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Negative disables the per-round cap and usage collection for ordinary calls. */
_Thread_local int local_team_tokens = -1;

static json *exchange(const config *c, const char *base, const char *route, const json *body, char *err,
                      size_t cap)
{
    size_t n = strlen(base);
    if (n >= 3 && !strcmp(base + n - 3, "/v1") && !strncmp(route, "/v1/", 4))
        route += 3;
    sbuf url = {0}, auth = {0}, reply = {0};
    sb_printf(&url, "%s%s", base, route);
    if (*c->local_api_key && strcmp(c->local_api, "managed"))
        sb_printf(&auth, "Authorization: Bearer %s\r\n", c->local_api_key);
    char *payload = body ? json_dump(body) : NULL;
    int status;
    int rc = http_request(body ? "POST" : "GET", url.s, auth.s, payload, payload ? strlen(payload) : 0,
                          body ? c->local_timeout : 10, &status, &reply, err, cap);
    json *result = NULL;
    if (!rc && status >= 200 && status < 300) {
        result = json_parse(reply.s ? reply.s : "", reply.len, err, cap);
        if (!result || result->t != J_OBJ) {
            json_free(result);
            result = NULL;
            snprintf(err, cap, "local backend returned an invalid JSON object");
        }
    } else if (!rc)
        snprintf(err, cap, "local backend HTTP %d: %.300s", status, reply.s ? reply.s : "");
    free(payload);
    sb_free(&reply);
    sb_free(&auth);
    sb_free(&url);
    return result;
}

int local_chat(const config *c, const json *messages, const char *model, sbuf *answer, char *used,
               size_t used_cap, char *err, size_t cap)
{
    const char *name = model && *model ? model : c->local_model;
    int ollama = !strcmp(c->local_api, "ollama");
    const char *base = c->local_url;
    char address[128], engine_model[4200];
    model_info info = {0};
    int lease = -1;
    /*
     * A managed request holds the engine lease through the HTTP exchange. Releasing it
     * after the reply allows another process to switch models without interrupting this
     * request.
     */
    if (!strcmp(c->local_api, "managed")) {
        if (models_resolve(c, name, &info, err, cap))
            return -1;
        lease =
            engine_acquire(c, &info, address, sizeof address, engine_model, sizeof engine_model, err, cap);
        if (lease < 0) {
            model_info_free(&info);
            return -1;
        }
        base = address;
        name = engine_model;
    }
    if (!*name) {
        snprintf(err, cap, "set local_model for the %s backend", c->local_api);
        return -1;
    }
    if (used)
        snprintf(used, used_cap, "%s", info.name ? info.name : name);
    json *body = json_new_obj();
    json_set_str(body, "model", name);
    json_set(body, "messages", json_clone(messages));
    json_set_bool(body, "stream", 0);
    json *opts = body;
    if (ollama) {
        opts = json_new_obj();
        json_set(body, "options", opts);
        if (c->local_num_ctx)
            json_set_num(opts, "num_ctx", c->local_num_ctx);
    }
    if (local_team_tokens >= 0)
        json_set_num(opts, ollama ? "num_predict" : "max_tokens", 768);
    if (c->local_temperature >= 0)
        json_set_num(opts, "temperature", c->local_temperature);
    json *reply = exchange(c, base, ollama ? "/api/chat" : "/v1/chat/completions", body, err, cap);
    if (lease >= 0)
        close(lease);
    model_info_free(&info);
    json_free(body);
    if (!reply)
        return -1;
    if (local_team_tokens >= 0) {
        double total = ollama ? json_get_num(reply, "prompt_eval_count", 0) + json_get_num(reply, "eval_count", 0)
                              : json_get_num(json_get(reply, "usage"), "total_tokens", 0);
        if (total > 0 && total < 10000000)
            local_team_tokens = (int)total;
    }
    json *choices = json_get(reply, "choices");
    json *choice = ollama ? reply : choices && choices->t == J_ARR && choices->len ? choices->items[0] : NULL;
    const char *content = json_get_str(json_get(choice, "message"), "content");
    char *text = xstrdup(content);
    json_free(reply);
    if (c->strip_think)
        str_strip_think(text);
    int rc = 0;
    /*
     * Check for visible content without trimming the reply. Leading indentation and
     * trailing newlines can be part of a generated code fragment.
     */
    if (text[strspn(text, " \t\r\n\v\f")])
        sb_puts(answer, text);
    else {
        snprintf(err, cap, "local backend returned no answer text");
        rc = -1;
    }
    free(text);
    return rc;
}

static void message(json *messages, const char *role, const char *content)
{
    json *m = json_new_obj();
    json_set_str(m, "role", role);
    json_set_str(m, "content", content);
    json_push(messages, m);
}

int local_simple(const config *c, const char *system, const char *prompt, const char *model, sbuf *out,
                 char *used, size_t size, char *err, size_t cap)
{
    json *messages = json_new_arr();
    if (system && *system)
        message(messages, "system", system);
    message(messages, "user", prompt);
    int rc = local_chat(c, messages, model, out, used, size, err, cap);
    json_free(messages);
    return rc;
}

static json *model_inventory(const config *c, json *status, char *err, size_t cap)
{
    json *result = json_new_arr();
    if (!strcmp(c->local_api, "managed")) {
        model_list models;
        if (models_scan(c, &models, err, cap)) {
            json_free(result);
            return NULL;
        }
        for (size_t i = 0; i < models.n; ++i) {
            json *entry = json_new_obj();
            json_set_str(entry, "name", models.v[i].name);
            json_set_str(entry, "kind", model_kind_name(models.v[i].kind));
            json_set_num(entry, "size_gb", models.v[i].size / 1e9);
            json_push(result, entry);
        }
        if (status) {
            const model_info *selected = models_match(models, c->local_model, NULL, 0);
            if (selected)
                json_set_str(status, "selected_model", selected->name);
        }
        models_free(&models);
    } else {
        int ollama = !strcmp(c->local_api, "ollama");
        json *reply = exchange(c, c->local_url, ollama ? "/api/tags" : "/v1/models", NULL, err, cap);
        json *models = json_get(reply, ollama ? "models" : "data");
        if (!models || models->t != J_ARR) {
            if (reply)
                snprintf(err, cap, "local backend returned no model list");
            json_free(reply);
            json_free(result);
            return NULL;
        }
        for (size_t i = 0; i < models->len; ++i) {
            const char *name = json_get_str(models->items[i], ollama ? "name" : "id");
            if (!name)
                continue;
            json *entry = json_new_obj();
            json_set_str(entry, "name", name);
            json_push(result, entry);
        }
        json_free(reply);
        if (status && *c->local_model)
            json_set_str(status, "selected_model", c->local_model);
    }
    return result;
}

json *local_models_json(const config *c, char *err, size_t cap)
{
    return model_inventory(c, NULL, err, cap);
}

json *local_status_json(const config *c)
{
    json *status = json_new_obj();
    json_set_str(status, "backend", c->local_api);
    json_set_str(status, "configured_model", *c->local_model ? c->local_model : "(first model found)");
    if (!strcmp(c->local_api, "managed")) {
        char dir[2048];
        expand_home(c->models_dir, dir, sizeof dir);
        json_set_str(status, "models_dir", dir);
        json_set(status, "engine", engine_status_json(c));
    } else
        json_set_str(status, "url", c->local_url);
    char err[512];
    json *models = model_inventory(c, status, err, sizeof err);
    json_set_bool(status, "reachable", models != NULL);
    if (models)
        json_set(status, "models", models);
    else
        json_set_str(status, "error", err);
    return status;
}
