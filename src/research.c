#include "research.h"
#include "local.h"
#include <stdlib.h>
#include <string.h>

extern char *hybrid_research_catalog(void);
typedef char *(*generate_fn)(const void *, const char *, const char *, int *);
extern char *hybrid_research_execute(const char *, const void *, generate_fn, void (*)(void *), int *);

static char *generate(const void *cfg, const char *system, const char *prompt, int *status)
{
    sbuf answer = {0};
    char err[1024];
    *status = local_simple(cfg, system, prompt, NULL, &answer, NULL, 0, err, sizeof err);
    if (*status) {
        sb_free(&answer);
        return xstrdup(err);
    }
    return sb_take(&answer);
}

json *research_catalog(void)
{
    char *text = hybrid_research_catalog();
    json *catalog = json_parse(text, strlen(text), NULL, 0);
    hybrid_research_free(text);
    return catalog;
}

char *research_execute(const config *cfg, const json *params, int *status)
{
    char *request = json_dump(params);
    char *text = hybrid_research_execute(request, cfg, generate, free, status);
    free(request);
    return text;
}
