/* hybrid.h - strategies that combine the local model with a cloud model.
 *
 *  local         local model only
 *  cloud         cloud model only
 *  cascade       local answers with a confidence score; escalate to cloud when low
 *  draft-review  local drafts, cloud reviews and returns the final answer
 *  plan-execute  cloud writes a short plan, local carries it out
 *  compress      local condenses long context, cloud answers from the condensed text
 *  auto          compress when the input is long, otherwise cascade
 *
 * cloud = "host" means the calling Codex session is the
 * cloud model: cloud steps are handed back to it in the result instead of
 * starting another CLI. */
#ifndef HYBRID_HYBRID_H
#define HYBRID_HYBRID_H

#include "cloud.h"
#include "config.h"
#include "json.h"

typedef enum { S_AUTO, S_LOCAL, S_CLOUD, S_CASCADE, S_DRAFT_REVIEW, S_PLAN_EXECUTE, S_COMPRESS } strategy;

int strategy_parse(const char *s, strategy *out);
const char *strategy_name(strategy s);

typedef struct {
    strategy strat;
    cloud_id cloud;
    /*
     * The caller owns the required prompt and any optional system text, context or local
     * model override. A negative threshold selects the configured cascade threshold.
     */
    const char *prompt;
    const char *system;
    const char *context;
    const char *local_model;
    int threshold;
    void (*progress)(const void *context, const char *action, const char *detail);
    const void *progress_context;
} hybrid_req;

typedef struct {
    /*
     * The result owns the answer, optional host or fallback note, and trace. Release
     * them with hybrid_res_free, including after a failed run.
     */
    char *answer;
    char *note;
    /*
     * Auto routing records its resolved strategy here. A confidence of -1 means no score
     * was recorded. escalated records a cloud handoff and needs_host requests follow-up
     * from the calling session.
     */
    strategy used;
    int confidence;
    int escalated;
    int needs_host;
    /*
     * The local and cloud counters account for input and output across generation steps.
     * The trace contains a JSON object for each recorded step.
     */
    size_t local_chars;
    size_t cloud_chars;
    json *trace;
} hybrid_res;

int hybrid_run(const config *c, const hybrid_req *req, hybrid_res *res, char *err, size_t errlen);
void hybrid_res_free(hybrid_res *res);
json *hybrid_res_json(const hybrid_res *res, const hybrid_req *req);
/*
 * One-line summary: strategy, models, escalation, token estimates.
 */
char *hybrid_res_summary(const hybrid_res *res, const hybrid_req *req);

#endif
