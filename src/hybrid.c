#include "hybrid.h"
#include "local.h"
#include "ui_events.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

static const char *const strategies[] = {"auto",         "local",        "cloud",   "cascade",
                                         "draft-review", "plan-execute", "compress"};

const char *strategy_name(strategy s)
{
    return (unsigned)s < sizeof strategies / sizeof strategies[0] ? strategies[s] : "auto";
}

int strategy_parse(const char *text, strategy *out)
{
    if (!text)
        return -1;
    for (size_t i = 0; i < sizeof strategies / sizeof strategies[0]; ++i) {
        const char *p = text, *q = strategies[i];
        while (*p && *q && (*p == '_' ? '-' : tolower((unsigned char)*p)) == *q) {
            ++p;
            ++q;
        }
        if (!*p && !*q) {
            *out = (strategy)i;
            return 0;
        }
    }
    return -1;
}

typedef struct {
    const config *cfg;
    const hybrid_req *req;
    hybrid_res *res;
    char *err;
    size_t cap;
    ui_run ui;
} run;

static void review(run *r, const char *why)
{
    free(r->res->note);
    r->res->note = xstrdup(why);
    r->res->needs_host = 1;
}

static void section(sbuf *text, const char *tag, const char *value)
{
    if (value && *value)
        sb_printf(text, "\n<%s>\n%s\n</%s>\n", tag, value, tag);
}

static int generate(run *r, int codex, const char *step, const char *instruction, const char *input,
                    sbuf *out)
{
    sbuf system = {0}, prompt = {0};
    if (r->req->system)
        sb_puts(&system, r->req->system);
    if (instruction)
        sb_printf(&system, "\n%s", instruction);
    char model[512] = "codex";
    int rc;
    long long start = now_ms();
    size_t in;
    const char *backend = codex ? "cloud" : "local";
    ui_step(&r->ui, "step-start", backend, step, 0);
    if (r->req->progress)
        r->req->progress(r->req->progress_context, codex ? "Started cloud step" : "Started local step", step);
    if (codex) {
        sb_puts(&prompt, "Answer directly without calling the hybrid server.\n");
        section(&prompt, "instructions", system.s);
        sb_puts(&prompt, input);
        for (char *p = prompt.s; *p; ++p)
            if ((*p == '@' || *p == '$') && !strncasecmp(p + 1, "hybrid", 6))
                *p = ' ';
        in = prompt.len;
        rc = cloud_ask(r->cfg, r->req->cloud, prompt.s, out, r->err, r->cap);
        r->res->cloud_chars += in + out->len;
    } else {
        model[0] = 0;
        in = system.len + strlen(input);
        rc = local_simple(r->cfg, system.s, input, r->req->local_model, out, model, sizeof model, r->err,
                          r->cap);
        r->res->local_chars += in + out->len;
    }
    if (r->req->progress)
        r->req->progress(r->req->progress_context, rc ? "Failed step" : "Finished step", step);
    long long elapsed = now_ms() - start;
    ui_step(&r->ui, rc ? "step-failed" : "step-done", backend, step, elapsed);
    json *event = json_new_obj();
    json_set_str(event, "step", step);
    json_set_str(event, "backend", backend);
    json_set_str(event, "model", model);
    json_set_num(event, "ms", (double)elapsed);
    json_set_num(event, "chars_in", (double)in);
    json_set_num(event, "chars_out", (double)out->len);
    json_set_bool(event, "ok", !rc);
    if (rc)
        json_set_str(event, "error", r->err);
    json_push(r->res->trace, event);
    sb_free(&system);
    sb_free(&prompt);
    return rc;
}

/*
 * The final line carries the optional cascade score. Remove it only after validating the
 * entire line so ordinary answer text survives a missing or malformed score.
 */
static int confidence(char *draft)
{
    char *line = strrchr(draft, '\n');
    line = line ? line + 1 : draft;
    while (isspace((unsigned char)*line))
        ++line;
    if (strncasecmp(line, "confidence:", 11))
        return -1;
    char *end;
    long value = strtol(line + 11, &end, 10);
    if (end == line + 11 || value < 0 || value > 100)
        return -1;
    if (*end == '%')
        ++end;
    while (isspace((unsigned char)*end))
        ++end;
    if (*end)
        return -1;
    *line = 0;
    str_trim(draft);
    return (int)value;
}

static int draft(run *r, sbuf *input, sbuf *answer)
{
    int cascade = r->res->used == S_CASCADE, can_spawn = r->req->cloud == CLOUD_CODEX;
    const char *instruction = cascade
                                  ? "Answer the request. End with a separate line CONFIDENCE: N (0 to 100)."
                                  : "Write a complete draft answer.";
    int rc = generate(r, 0, cascade ? "local-attempt" : "local-draft", instruction, input->s, answer);
    if (rc) {
        if (!can_spawn)
            return rc;
        r->res->escalated = cascade;
        r->res->note = xstrdup(r->err);
        return generate(r, 1, "answer", NULL, input->s, answer);
    }
    if (cascade) {
        r->res->confidence = confidence(answer->s);
        answer->len = strlen(answer->s);
        int threshold = r->req->threshold < 0 ? r->cfg->cascade_threshold : r->req->threshold;
        if (answer->len && r->res->confidence >= threshold)
            return 0;
    }
    if (!can_spawn) {
        review(r, "Review the local draft before replying.");
        return 0;
    }
    section(input, cascade ? "local_draft" : "draft", answer->s);
    sbuf checked = {0};
    r->res->escalated = cascade;
    if (generate(r, 1, cascade ? "cloud-escalation" : "cloud-review",
                 "Review the draft and return the final answer.", input->s, &checked))
        review(r, r->err);
    else {
        sb_free(answer);
        *answer = checked;
        return 0;
    }
    sb_free(&checked);
    return 0;
}

static int plan(run *r, sbuf *input, sbuf *answer)
{
    if (r->req->cloud == CLOUD_CODEX) {
        sbuf steps = {0};
        if (!generate(r, 1, "cloud-plan", "Write a short plan for completing this request.", input->s,
                      &steps))
            section(input, "plan", steps.s);
        else
            r->res->note = xstrdup(r->err);
        sb_free(&steps);
    } else
        review(r, "Review the local answer to the supplied plan.");
    int rc = generate(r, 0, "local-execute", "Carry out the request using the plan when available.", input->s,
                      answer);
    if (rc && r->req->cloud == CLOUD_CODEX)
        rc = generate(r, 1, "answer", NULL, input->s, answer);
    return rc;
}

static int compress(run *r, const char *full, sbuf *answer)
{
    int has_context = r->req->context && *r->req->context;
    const char *material = has_context ? r->req->context : r->req->prompt;
    int codex = r->req->cloud == CLOUD_CODEX, rc = 0;
    size_t left = strlen(material);
    if (left <= r->cfg->compress_threshold) {
        if (!codex)
            review(r, "Review the local answer.");
        return generate(r, codex, "answer", NULL, full, answer);
    }
    sbuf notes = {0}, request = {0};
    unsigned chunks = 0;
    while (left) {
        if (++chunks > 200) {
            snprintf(r->err, r->cap, "context exceeds 200 chunks");
            rc = -1;
            break;
        }
        size_t take = left < r->cfg->chunk_chars ? left : r->cfg->chunk_chars;
        while (take < left && take && ((unsigned char)material[take] & 0xc0) == 0x80)
            --take;
        if (!take)
            take = left < r->cfg->chunk_chars ? left : r->cfg->chunk_chars;
        sbuf part = {0}, summary = {0};
        if (has_context)
            section(&part, "request", r->req->prompt);
        sb_append(&part, material, take);
        rc = generate(r, 0, "condense",
                      "Condense this material, preserving facts and requirements relevant to the request.",
                      part.s, &summary);
        if (!rc)
            sb_printf(&notes, "%s%s", notes.len ? "\n" : "", summary.s);
        sb_free(&summary);
        sb_free(&part);
        if (rc)
            break;
        material += take;
        left -= take;
    }
    if (rc) {
        if (codex)
            rc = generate(r, 1, "answer", NULL, full, answer);
    } else if (codex) {
        if (has_context) {
            sb_puts(&request, r->req->prompt);
            section(&request, "context", notes.s);
        } else
            sb_puts(&request, notes.s);
        rc = generate(r, 1, "cloud-answer", NULL, request.s, answer);
        if (rc) {
            review(r, r->err);
            rc = generate(r, 0, "answer", NULL, request.s, answer);
        }
    } else {
        review(r, "Answer the request using the condensed context.");
        sb_puts(answer, notes.s);
    }
    sb_free(&request);
    sb_free(&notes);
    return rc;
}

/*
 * Resolve auto routing from the combined byte lengths of the prompt and context. The
 * result records the selected strategy so each frontend can report which path handled the
 * request.
 */
int hybrid_run(const config *c, const hybrid_req *q, hybrid_res *result, char *err, size_t cap)
{
    *result = (hybrid_res){.trace = json_new_arr(), .confidence = -1, .used = q->strat};
    if (!q->prompt || !*q->prompt) {
        snprintf(err, cap, "prompt is required");
        return -1;
    }
    run r = {.cfg = c, .req = q, .res = result, .err = err, .cap = cap};
    sbuf input = {0}, answer = {0};
    sb_puts(&input, q->prompt);
    section(&input, "context", q->context);
    if (result->used == S_AUTO)
        result->used = strlen(q->prompt) + (q->context ? strlen(q->context) : 0) > c->compress_threshold
                           ? S_COMPRESS
                           : S_CASCADE;
    r.ui = ui_run_start(strategy_name(result->used));
    if (q->progress)
        q->progress(q->progress_context, "Selected strategy", strategy_name(result->used));
    int rc;
    switch (result->used) {
    case S_LOCAL:
        rc = generate(&r, 0, "answer", NULL, input.s, &answer);
        break;
    case S_CLOUD:
        if (q->cloud == CLOUD_HOST) {
            review(&r, "Codex should answer the supplied request directly.");
            sb_puts(&answer, input.s);
            rc = 0;
        } else
            rc = generate(&r, 1, "answer", NULL, input.s, &answer);
        break;
    case S_CASCADE:
    case S_DRAFT_REVIEW:
        rc = draft(&r, &input, &answer);
        break;
    case S_PLAN_EXECUTE:
        rc = plan(&r, &input, &answer);
        break;
    case S_COMPRESS:
        rc = compress(&r, input.s, &answer);
        break;
    default:
        snprintf(err, cap, "unknown strategy");
        rc = -1;
    }
    ui_run_end(&r.ui, rc ? "failed" : result->needs_host ? "host-review" : "complete");
    if (!rc)
        result->answer = sb_take(&answer);
    sb_free(&answer);
    sb_free(&input);
    return rc;
}

void hybrid_res_free(hybrid_res *r)
{
    free(r->answer);
    free(r->note);
    json_free(r->trace);
    *r = (hybrid_res){0};
}

static const char *local_model(const hybrid_res *r)
{
    for (size_t i = 0; i < r->trace->len; ++i) {
        const json *event = r->trace->items[i];
        if (!strcmp(json_get_str(event, "backend"), "local"))
            return json_get_str(event, "model");
    }
    return NULL;
}

json *hybrid_res_json(const hybrid_res *r, const hybrid_req *q)
{
    json *obj = json_new_obj(), *usage = json_new_obj();
    json_set_str(obj, "strategy", strategy_name(r->used));
    json_set_str(obj, "requested_strategy", strategy_name(q->strat));
    json_set_str(obj, "cloud", cloud_name(q->cloud));
    json_set_str(obj, "answer", r->answer);
    if (r->note)
        json_set_str(obj, "note", r->note);
    const char *name = local_model(r);
    if (name && *name)
        json_set_str(obj, "local_model", name);
    if (r->confidence >= 0)
        json_set_num(obj, "local_confidence", r->confidence);
    json_set_bool(obj, "needs_host_review", r->needs_host);
    json_set_bool(obj, "escalated", r->escalated);
    json_set_num(usage, "local_tokens_est", (double)est_tokens(r->local_chars));
    json_set_num(usage, "cloud_tokens_est", (double)est_tokens(r->cloud_chars));
    json_set(obj, "usage", usage);
    json_set(obj, "trace", json_clone(r->trace));
    return obj;
}

char *hybrid_res_summary(const hybrid_res *r, const hybrid_req *q)
{
    sbuf line = {0};
    sb_printf(&line, "[hybrid] strategy=%s cloud=%s", strategy_name(r->used), cloud_name(q->cloud));
    const char *name = local_model(r);
    if (name && *name)
        sb_printf(&line, " local_model=%s", name);
    if (r->confidence >= 0)
        sb_printf(&line, " confidence=%d", r->confidence);
    sb_printf(&line, " escalated=%s needs_host_review=%s local_tokens~%zu cloud_tokens~%zu",
              r->escalated ? "yes" : "no", r->needs_host ? "true" : "false", est_tokens(r->local_chars),
              est_tokens(r->cloud_chars));
    if (r->note)
        sb_printf(&line, "\n%s", r->note);
    return sb_take(&line);
}
