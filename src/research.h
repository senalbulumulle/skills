#ifndef HYBRID_RESEARCH_H
#define HYBRID_RESEARCH_H

#include "config.h"
#include "json.h"

/* The caller owns the returned catalog. */
json *research_catalog(void);
/* Returns Rust-owned JSON text on success and a diagnostic on failure.
 * status is 0, -32602 (invalid arguments), or -32000 (execution error). */
char *research_execute(const config *cfg, const json *params, int *status);
void hybrid_research_free(char *text);
#endif
