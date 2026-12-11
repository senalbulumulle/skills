/*
 * Serve the OpenAI-compatible endpoints and /v1/hybrid using the supplied configuration.
 * Connection workers share that configuration until the listener drains on shutdown.
 */
#ifndef HYBRID_SERVER_H
#define HYBRID_SERVER_H

#include "config.h"

int server_main(const config *c);

#endif
