#ifndef ARCHIWA_STREAMS_H
#define ARCHIWA_STREAMS_H
#include "engine.h"
bool parts_open_read(struct archive *,const W *,Operation *);
bool pqa_open_read(struct archive *,const W *,Operation *);
bool pqa_open_write(struct archive *,const W *,unsigned,Operation *);
#endif
