#ifndef ARCHIWA_WIM_H
#define ARCHIWA_WIM_H
#include "engine.h"
typedef struct WimItem {
    const W *name;
    uint64_t size;
    bool folder, link;
    const unsigned char *sha1;
    struct WimContext *context;
} WimItem;
bool wim_walk(const W *,bool (*)(const WimItem *,void *),void *,Operation *);
bool wim_copy(const WimItem *,HANDLE,unsigned,Operation *);
#endif
