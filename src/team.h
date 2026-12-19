#ifndef HYBRID_TEAM_H
#define HYBRID_TEAM_H
#include "config.h"
#include "json.h"

json *cloud_team_exchange(const config *cfg, const json *args, char *err, size_t cap);
json *team_exchange(const config *cfg, const json *args, char *err, size_t cap);
void team_shutdown(void);
#endif
