/* Read-only AI-FS snapshot. ZIP stores the manifest and unique PQPFS001
   objects. Compression belongs to the objects, not to the ZIP layer. */
#include "engine.h"
#define LIBARCHIVE_STATIC
#include <archive.h>
#include <archive_entry.h>
#include <bcrypt.h>
#include <zstd.h>
#include <stdio.h>
#include <stdarg.h>
#include <wchar.h>

enum { CHUNK = 65536, MAX_DOC = 2*1024*1024, MAX_TOTAL = 64*1024*1024,
       MAX_FILES = 256, MAX_BLOCKS = MAX_TOTAL/CHUNK+MAX_FILES, HEADER = 49 };

typedef struct {
    BCRYPT_ALG_HANDLE sha;
    unsigned char raw[MAX_DOC], block[HEADER + ZSTD_COMPRESSBOUND(CHUNK)];
    char seen[MAX_BLOCKS][65];
    unsigned unique;
    char manifest[512*1024];
    size_t written;
} Snapshot;

static bool digest(Snapshot *s,unsigned char *data,DWORD size,char hex[65],unsigned char bytes[32]) {
    static const char digits[]="0123456789abcdef";
    if(BCryptHash(s->sha,NULL,0,data,size,bytes,32)<0) return false;
    for(unsigned i=0;i<32;i++) {
        hex[2*i]=digits[bytes[i]>>4]; hex[2*i+1]=digits[bytes[i]&15];
    }
    hex[64]=0;
    return true;
}

static bool record(Snapshot *s,const char *format,...) {
    va_list args;
    va_start(args,format);
    size_t left=sizeof(s->manifest)-s->written;
    int n=vsnprintf(s->manifest+s->written,left,format,args);
    va_end(args);
    if(n<0 || (size_t)n>=left) return false;
    s->written+=(size_t)n;
    return true;
}

static bool store(struct archive *out,const char *name,const void *bytes,size_t size) {
    struct archive_entry *entry=archive_entry_new();
    if(!entry) return false;
    archive_entry_set_pathname(entry,name);
    archive_entry_set_filetype(entry,AE_IFREG);
    archive_entry_set_perm(entry,0644);
    archive_entry_set_size(entry,(int64_t)size);
    bool ok=archive_write_header(out,entry)==ARCHIVE_OK &&
            archive_write_data(out,bytes,size)==(la_ssize_t)size &&
            archive_write_finish_entry(out)==ARCHIVE_OK;
    archive_entry_free(entry);
    return ok;
}

static bool object(Snapshot *s,struct archive *out,unsigned char *data,DWORD n,int level,bool first) {
    char hash[65], path[96];
    if(!digest(s,data,n,hash,s->block+17) ||
       !record(s,"%s\"%s\"",first ? "" : ",",hash)) return false;
    for(unsigned i=0;i<s->unique;i++) if(!strcmp(hash,s->seen[i])) return true;
    if(s->unique>=MAX_BLOCKS) return false;
    memcpy(s->seen[s->unique++],hash,65);
    memcpy(s->block,"PQPFS001",8);
    size_t z=ZSTD_compress(s->block+HEADER,sizeof(s->block)-HEADER,data,n,level);
    if(ZSTD_isError(z)) return false;
    bool use=z*100<=n*97;
    DWORD stored=use ? (DWORD)z : n;
    s->block[8]=use ? 1 : 0;
    memcpy(s->block+9,&n,4); /* little-endian uint32 on Windows x64 */
    memcpy(s->block+13,&stored,4);
    if(!use) memcpy(s->block+HEADER,data,n);
    sprintf_s(path,sizeof(path),"objects/%.2s/%s.pqb",hash,hash);
    return store(out,path,s->block,HEADER+stored);
}

static Error document(Snapshot *s,struct archive *out,const W *source,unsigned index,
                      DWORD *total,int level,Operation *op) {
    const W *name=basename_w(source), *ext=wcsrchr(name,L'.');
    char utf8[256], hash[65];
    unsigned char bytes[32];
    /* A valid Windows basename contains no JSON delimiters requiring escaping. */
    if(!valid_filename(name) || !ext || (!equal(ext,L".txt") && !equal(ext,L".md")) ||
       !WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,name,-1,utf8,sizeof(utf8),NULL,NULL))
        return MEMORY_INPUT;
    for(const W *c=name;*c;c++) if(*c==127) return MEMORY_INPUT;
    HANDLE file=CreateFileW(source,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                            FILE_FLAG_OPEN_REPARSE_POINT,NULL);
    if(file==INVALID_HANDLE_VALUE) return directory(source) ? MEMORY_INPUT : IO_ERROR;
    BY_HANDLE_FILE_INFORMATION info;
    DWORD got=0;
    Error error=SUCCESS;
    if(!GetFileInformationByHandle(file,&info)) error=IO_ERROR;
    else if(info.dwFileAttributes&FILE_ATTRIBUTE_REPARSE_POINT) error=SOURCE_LINK;
    else if(info.nFileSizeHigh || info.nFileSizeLow>MAX_DOC || !info.nFileSizeLow ||
            info.nFileSizeLow>MAX_TOTAL-*total || (info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY))
        error=MEMORY_INPUT;
    else if(!ReadFile(file,s->raw,info.nFileSizeLow,&got,NULL) || got!=info.nFileSizeLow) error=IO_ERROR;
    CloseHandle(file);
    if(error!=SUCCESS) return error;
    if(memchr(s->raw,0,got) || !MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,(char *)s->raw,got,NULL,0))
        return MEMORY_INPUT;
    *total+=got;
    if(!digest(s,s->raw,got,hash,bytes) ||
       !record(s,"%s{\"path\":\"knowledge/%s\",\"size\":%lu,\"sha256\":\"%s\",\"blocks\":[",
               index ? "," : "",utf8,got,hash)) return IO_ERROR;
    for(DWORD start=0;start<got;start+=CHUNK) {
        if((op->cancel && InterlockedCompareExchange(op->cancel,0,0)) ||
           (op->progress && !op->progress(op->progressData,index))) return CANCELED;
        DWORD n=got-start>CHUNK ? CHUNK : got-start;
        if(!object(s,out,s->raw+start,n,level,start==0)) return IO_ERROR;
        if(op->fileProgress) op->fileProgress(op->progressData,start+n,got);
    }
    return record(s,"]}") ? SUCCESS : IO_ERROR;
}

bool pqmem_write(struct archive *out,const W *const *paths,unsigned count,unsigned level,Operation *op) {
    if(!count || count>MAX_FILES) { op->code=MEMORY_INPUT; return false; }
    Snapshot *s=memory(sizeof(*s));
    if(!s) { op->code=NO_MEMORY; return false; }
    DWORD total=0;
    if(BCryptOpenAlgorithmProvider(&s->sha,BCRYPT_SHA256_ALGORITHM,NULL,0)<0 ||
       !record(s,"{\"format\":\"PQMEM1\",\"block_bytes\":%u,\"files\":[",CHUNK)) op->code=IO_ERROR;
    for(unsigned i=0;i<count && op->code==SUCCESS;i++) {
        op->code=document(s,out,paths[i],i,&total,(int)level,op);
        if(op->code!=SUCCESS) copy(op->detail,ARRAY(op->detail),basename_w(paths[i]));
    }
    if(op->code==SUCCESS && (!record(s,"]}\n") || !store(out,"poloqp.json",s->manifest,s->written)))
        op->code=IO_ERROR;
    if(s->sha) BCryptCloseAlgorithmProvider(s->sha,0);
    SecureZeroMemory(s,sizeof(*s));
    release(s);
    return op->code==SUCCESS;
}
