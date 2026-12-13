#ifndef ENGINE_H
#define ENGINE_H
#include "win.h"

/* Keep the first three indices stable for existing preferences. */
typedef enum {
    ZIP, SEVEN_Z, TAR_GZ, PQMEM, ZIP_64, TAR_PLAIN, TAR_BZ2, TAR_XZ, TAR_ZST, TAR_LZ4,
    ISO_IMAGE, PQA, SINGLE_GZ, SINGLE_BZ2, SINGLE_XZ, SINGLE_ZST, SINGLE_LZ4, FORMAT_COUNT
} Format;
typedef struct { const W *label, *suffix, *filter; } FormatInfo;
extern const FormatInfo format_info[FORMAT_COUNT];
static inline bool single_file(Format f) { return f>=SINGLE_GZ && f<FORMAT_COUNT; }
static inline bool supports_password(Format f) { return f==ZIP || f==ZIP_64; }
static inline bool supports_level(Format f) { return f!=TAR_PLAIN && f!=ISO_IMAGE; }
typedef enum {
    SUCCESS, ARCHIVE_ERROR, IO_ERROR, NO_MEMORY, PASSWORD_ERROR,
    UNSUPPORTED_ENCRYPTION, UNSAFE_NAME, EXISTS, CANCELED, DUPLICATE_INPUT, SOURCE_LINK,
    NO_MATCHES, SOURCE_CHANGED, MEMORY_INPUT, SINGLE_INPUT, BAD_PARTS, WIM_ERROR, RECOVERY_ERROR, SPLIT_SIZE,
    ISO_NAME
} Error;
typedef struct { W *name; uint64_t size, stamp; bool folder, encrypted; } Entry;
typedef struct { Entry *items; unsigned count, capacity; } Entries;
typedef struct {
    Error code;
    W detail[384];
    volatile LONG *cancel;
    bool (*progress)(void *,unsigned);
    void (*fileProgress)(void *,uint64_t,uint64_t);
    void *progressData;
} Operation;

void entries_free(Entries *);
struct archive;
bool pqmem_write(struct archive *,const W *const *,unsigned,unsigned,Operation *);
bool read_archive(const W *,const W *,Entries *,Operation *);
bool unpack_archive(const W *,const W *,const W *,const Entries *,const bool *,Operation *);
bool test_archive(const W *,const W *,Operation *);
bool split_archive(const W *,const W *,uint64_t,Operation *);
bool recover_zip(const W *,const W *,unsigned *,Operation *);
bool make_archive(const W *,const W *const *,unsigned,Format,unsigned,const W *,Operation *);
bool make_profile_zip(const W *,const W *,const Entries *,unsigned,Operation *);
bool valid_filename(const W *);
#endif
