/* Split volumes and the PQA1 block layer. The inner TAR uses the same
   pathname handling and extraction policy as ordinary archives. */
#include "streams.h"
#define LIBARCHIVE_STATIC
#include <archive.h>
#include <bcrypt.h>
#include <zstd.h>
#include <wchar.h>

/* A contiguous sequence may still be missing its last volume. A normal ZIP
   ends with a 22-byte directory record followed by up to 65535 comment bytes.
   The record may span multiple volumes. */
static bool zip_has_end(const W *const *files,unsigned count) {
    BYTE tail[22+65535];
    DWORD start=sizeof(tail);
    while(start && count) {
        HANDLE file=CreateFileW(files[--count],GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                                FILE_FLAG_OPEN_REPARSE_POINT,NULL);
        if(file==INVALID_HANDLE_VALUE) return false;
        LARGE_INTEGER size={0};
        bool ok=GetFileSizeEx(file,&size)!=0 && size.QuadPart>0;
        DWORD n=(DWORD)min(size.QuadPart,start),got=0;
        LARGE_INTEGER pos={.QuadPart=size.QuadPart-n};
        start-=n;
        ok=ok && SetFilePointerEx(file,pos,NULL,FILE_BEGIN) &&
            ReadFile(file,tail+start,n,&got,NULL) && got==n;
        CloseHandle(file);
        if(!ok) return false;
    }
    for(DWORD i=start;i<=sizeof(tail)-22;i++) {
        if(tail[i]=='P' && !memcmp(tail+i,"PK\005\006",4) &&
           i+22+tail[i+20]+256*tail[i+21]==sizeof(tail)) return true;
    }
    return false;
}

bool parts_open_read(struct archive *a,const W *path,Operation *op) {
    const W *files[1000]={0};
    W part[PATH_CAP];
    size_t n=length(path);
    bool zip=n>=8 && equal(path+n-8,L".zip.001");
    if((!zip && (n<7 || !equal(path+n-7,L".7z.001"))) || !copy(part,ARRAY(part),path)) {
        op->code=BAD_PARTS; return false;
    }
    copy(part+n-3,4,L"???");
    FindData data;
    HANDLE search=FindFirstFileW(part,&data);
    if(search==BAD_HANDLE) { op->code=BAD_PARTS; return false; }
    unsigned top=0;
    do {
        const W *ext=wcsrchr(data.cFileName,L'.');
        if(!ext || length(ext)!=4 || wcsspn(ext+1,L"0123456789")!=3) continue;
        unsigned index=(ext[1]-L'0')*100+(ext[2]-L'0')*10+ext[3]-L'0';
        if(!index) continue;
        if((data.dwFileAttributes&(DIR|REPARSE)) || !(data.nFileSizeHigh|data.nFileSizeLow) ||
           files[index-1]) { op->code=BAD_PARTS; break; }
        copy(part+n-3,4,ext+1);
        files[index-1]=duplicate(part);
        if(!files[index-1]) { op->code=NO_MEMORY; break; }
        if(top<index) top=index;
    } while(FindNextFileW(search,&data));
    if(op->code==SUCCESS && (top<2 || GetLastError()!=ERROR_NO_MORE_FILES)) op->code=BAD_PARTS;
    FindClose(search);
    for(unsigned i=0;i<top;i++) if(!files[i]) op->code=BAD_PARTS;
    if(op->code==SUCCESS && zip && !zip_has_end(files,top)) op->code=BAD_PARTS;
    bool ok=op->code==SUCCESS && archive_read_open_filenames_w(a,files,65536)==ARCHIVE_OK;
    for(unsigned i=0;i<top;i++) release((void *)files[i]);
    return ok;
}

enum { BLOCK=262144, PREFIX=48 };
typedef struct {
    HANDLE file;
    Operation *op;
    BCRYPT_ALG_HANDLE alg;
    BCRYPT_HASH_HANDLE hash;
    unsigned level;
    uint64_t size, done;
    unsigned char header[PREFIX], raw[BLOCK], compressed[ZSTD_COMPRESSBOUND(BLOCK)];
} Pqa;

static int error_pqa(Pqa *s,Error code) {
    if(s->op->code==SUCCESS) s->op->code=code;
    return ARCHIVE_FATAL;
}

static bool exact(HANDLE file,void *ptr,DWORD size) {
    DWORD got=0;
    return ReadFile(file,ptr,size,&got,NULL) && got==size;
}

static void dispose(Pqa *s) {
    if(s->hash) BCryptDestroyHash(s->hash);
    if(s->alg) BCryptCloseAlgorithmProvider(s->alg,0);
    if(s->file!=INVALID_HANDLE_VALUE) CloseHandle(s->file);
    release(s);
}

static Pqa *begin(const W *path,unsigned level,Operation *op) {
    Pqa *s=memory(sizeof(*s));
    if(!s) { op->code=NO_MEMORY; return NULL; }
    s->level=level;
    s->op=op;
    s->file=CreateFileW(path,level ? GENERIC_WRITE : GENERIC_READ,level ? 0 : FILE_SHARE_READ,NULL,
                        level ? TRUNCATE_EXISTING : OPEN_EXISTING,FILE_FLAG_OPEN_REPARSE_POINT,NULL);
    BY_HANDLE_FILE_INFORMATION info;
    if(s->file==INVALID_HANDLE_VALUE || !GetFileInformationByHandle(s->file,&info) ||
       (info.dwFileAttributes&(DIR|REPARSE)) ||
       BCryptOpenAlgorithmProvider(&s->alg,BCRYPT_SHA256_ALGORITHM,NULL,0)<0 ||
       BCryptCreateHash(s->alg,&s->hash,NULL,0,NULL,0,0)<0) {
        op->code=IO_ERROR; dispose(s); return NULL;
    }
    return s;
}

static la_ssize_t push(struct archive *a,void *context,const void *bytes,size_t n) {
    (void)a;
    Pqa *s=context;
    if(!n || n>BLOCK || n>UINT64_MAX-s->done) return error_pqa(s,IO_ERROR);
    size_t z=ZSTD_compress(s->compressed,sizeof(s->compressed),bytes,n,(int)s->level);
    if(ZSTD_isError(z)) return error_pqa(s,IO_ERROR);
    DWORD stored=(DWORD)z;
    if(BCryptHashData(s->hash,(PUCHAR)bytes,(ULONG)n,0)<0 ||
       !write_all(s->file,&stored,sizeof(stored)) || !write_all(s->file,s->compressed,stored))
        return error_pqa(s,IO_ERROR);
    s->done+=n;
    return (la_ssize_t)n;
}

static int seal(struct archive *a,void *context) {
    (void)a;
    Pqa *s=context;
    memcpy(s->header,"PQPARCH1",8);
    memcpy(s->header+8,&s->done,8);
    if(BCryptFinishHash(s->hash,s->header+16,32,0)<0 ||
       SetFilePointer(s->file,0,NULL,FILE_BEGIN)!=0 || !write_all(s->file,s->header,PREFIX))
        return error_pqa(s,IO_ERROR);
    return ARCHIVE_OK;
}

static int free_writer(struct archive *a,void *context) {
    (void)a;
    dispose(context);
    return ARCHIVE_OK;
}

bool pqa_open_write(struct archive *a,const W *path,unsigned level,Operation *op) {
    Pqa *s=begin(path,level ? level : 1,op);
    if(!s) return false;
    if(!write_all(s->file,s->header,PREFIX) || archive_write_set_bytes_per_block(a,BLOCK)!=ARCHIVE_OK ||
       archive_write_set_bytes_in_last_block(a,1)!=ARCHIVE_OK) {
        dispose(s); return false;
    }
    return archive_write_open2(a,s,NULL,push,seal,free_writer)==ARCHIVE_OK;
}

static la_ssize_t pull(struct archive *a,void *context,const void **bytes) {
    (void)a;
    Pqa *s=context;
    if(s->op->cancel && InterlockedCompareExchange(s->op->cancel,0,0)) return error_pqa(s,CANCELED);
    if(s->done==s->size) return 0;
    DWORD stored;
    if(!exact(s->file,&stored,sizeof(stored)) || stored==0 || stored>sizeof(s->compressed) ||
       !exact(s->file,s->compressed,stored)) return error_pqa(s,ARCHIVE_ERROR);
    size_t n=ZSTD_decompress(s->raw,BLOCK,s->compressed,stored);
    uint64_t left=s->size-s->done;
    if(n!=(left>BLOCK ? BLOCK : (size_t)left) || BCryptHashData(s->hash,s->raw,(ULONG)n,0)<0)
        return error_pqa(s,ARCHIVE_ERROR);
    s->done+=n;
    *bytes=s->raw;
    return (la_ssize_t)n;
}

static int finish_read(struct archive *a,void *context) {
    Pqa *s=context;
    unsigned char sum[32], extra;
    DWORD got=0;
    int status=ARCHIVE_OK;
    /* TAR can stop at the first zero record at the end of the last block. */
    if(s->op->code==SUCCESS && s->size-s->done<=1024 && s->size>s->done) {
        const void *bytes;
        if(pull(a,s,&bytes)<0) status=ARCHIVE_FATAL;
    }
    if(s->op->code==SUCCESS && (s->done!=s->size || !ReadFile(s->file,&extra,1,&got,NULL) || got ||
       BCryptFinishHash(s->hash,sum,sizeof(sum),0)<0 || memcmp(sum,s->header+16,sizeof(sum))))
        status=error_pqa(s,ARCHIVE_ERROR);
    dispose(s);
    return status;
}

bool pqa_open_read(struct archive *a,const W *path,Operation *op) {
    Pqa *s=begin(path,0,op);
    if(!s) return false;
    if(!exact(s->file,s->header,PREFIX) || memcmp(s->header,"PQPARCH1",8)) {
        op->code=ARCHIVE_ERROR; dispose(s); return false;
    }
    memcpy(&s->size,s->header+8,8);
    if(s->size<1024 || s->size%512) { op->code=ARCHIVE_ERROR; dispose(s); return false; }
    return archive_read_open(a,s,NULL,pull,finish_read)==ARCHIVE_OK;
}
