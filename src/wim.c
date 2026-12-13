/* Optional read-only Windows Imaging API. No mounting or image application. */
#include "wim.h"
#include <bcrypt.h>
#include <wchar.h>

typedef struct { WIN32_FIND_DATAW file; BYTE hash[20]; } WimData;
typedef HRESULT (CALLBACK *Visitor)(WimData *,void *,void *);
typedef struct WimContext {
    HANDLE (WINAPI *open)(PCWSTR,DWORD,DWORD,DWORD,DWORD,PDWORD);
    BOOL (WINAPI *close)(HANDLE);
    BOOL (WINAPI *temp)(HANDLE,PCWSTR);
    DWORD (WINAPI *count)(HANDLE);
    HANDLE (WINAPI *load)(HANDLE,DWORD);
    BOOL (WINAPI *enumerate)(HANDLE,void *,Visitor,void *);
    HANDLE (WINAPI *file)(HANDLE,PCWSTR,DWORD,DWORD,DWORD);
    BOOL (WINAPI *read)(HANDLE,PBYTE,DWORD,PDWORD,LPOVERLAPPED);
    Operation *op;
    bool (*consume)(const WimItem *,void *);
    void *user;
    HANDLE image;
    unsigned depth, entries;
    W name[PATH_CAP];
} WimContext;

static HRESULT CALLBACK visit(WimData *data,void *token,void *user) {
    WimContext *c=user;
    const W *leaf=data->file.cFileName;
    size_t old=length(c->name);
    if(c->op->code!=SUCCESS) return E_ABORT;
    if(++c->entries>4194304 || c->depth>=100 || !wmemchr(leaf,0,MAX_PATH) ||
       !valid_filename(leaf) || !append(c->name,PATH_CAP,L"\\") || !append(c->name,PATH_CAP,leaf)) {
        c->op->code=UNSAFE_NAME; return E_ABORT;
    }
    WimItem item={c->name,((uint64_t)data->file.nFileSizeHigh<<32)|data->file.nFileSizeLow,
                  !!(data->file.dwFileAttributes&DIR),!!(data->file.dwFileAttributes&REPARSE),
                  data->hash,c};
    bool ok=c->consume(&item,c->user);
    if(ok && item.folder && !item.link) {
        c->depth++;
        ok=token && c->enumerate(c->image,token,visit,c);
        c->depth--;
    }
    c->name[old]=0;
    if(!ok && c->op->code==SUCCESS) c->op->code=WIM_ERROR;
    return ok ? S_OK : E_ABORT;
}

bool wim_walk(const W *path,bool (*consume)(const WimItem *,void *),void *user,Operation *op) {
    WimContext c={.op=op,.consume=consume,.user=user};
    HMODULE library=LoadLibraryExW(L"wimgapi.dll",NULL,LOAD_LIBRARY_SEARCH_SYSTEM32);
    HANDLE wim=NULL;
    W temp[PATH_CAP];
    bool ok=false;
    if(!library) { op->code=WIM_ERROR; return false; }
#define API(field,name) do { FARPROC fn=GetProcAddress(library,"WIM" name); \
    if(!fn) goto done; memcpy(&c.field,&fn,sizeof(fn)); } while(0)
    API(open,"CreateFile"); API(close,"CloseHandle"); API(temp,"SetTemporaryPath");
    API(count,"GetImageCount"); API(load,"LoadImage"); API(enumerate,"EnumImageFiles");
    API(file,"CreateImageFile"); API(read,"ReadImageFile");
#undef API
    DWORD n=GetTempPathW(PATH_CAP,temp);
    if(!n || n>=PATH_CAP) goto done;
    wim=c.open(path,GENERIC_READ,OPEN_EXISTING,0,0,NULL);
    if(!wim || !c.temp(wim,temp)) goto done;
    DWORD count=c.count(wim);
    if(!count || count>1024) goto done;
    for(DWORD i=1;i<=count;i++) {
        c.image=c.load(wim,i);
        if(!c.image) goto done;
        number(c.name,i);
        bool read=c.enumerate(c.image,NULL,visit,&c)!=FALSE;
        c.close(c.image);
        if(!read || op->code!=SUCCESS) goto done;
    }
    ok=true;
done:
    if(wim) c.close(wim);
    FreeLibrary(library);
    if(!ok && op->code==SUCCESS) op->code=WIM_ERROR;
    return ok;
}

bool wim_copy(const WimItem *item,HANDLE out,unsigned index,Operation *op) {
    WimContext *c=item->context;
    HANDLE file=c->file(c->image,wcschr(item->name,L'\\'),GENERIC_READ,OPEN_EXISTING,0);
    if(!file || file==INVALID_HANDLE_VALUE) { op->code=WIM_ERROR; return false; }
    BCRYPT_ALG_HANDLE alg=NULL;
    BCRYPT_HASH_HANDLE hash=NULL;
    BYTE bytes[65536],digest[20];
    if(BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA1_ALGORITHM,NULL,0)<0 ||
       BCryptCreateHash(alg,&hash,NULL,0,NULL,0,0)<0) op->code=WIM_ERROR;
    uint64_t done=0;
    while(op->code==SUCCESS && done<item->size) {
        if((op->cancel && InterlockedCompareExchange(op->cancel,0,0)) ||
           (op->progress && !op->progress(op->progressData,index))) { op->code=CANCELED; break; }
        DWORD n=0,request=(DWORD)min(sizeof(bytes),item->size-done);
        OVERLAPPED pos={0};
        pos.Offset=(DWORD)done; pos.OffsetHigh=(DWORD)(done>>32);
        if(!c->read(file,bytes,request,&n,&pos) || !n || n>request ||
           BCryptHashData(hash,bytes,n,0)<0) { op->code=WIM_ERROR; break; }
        if(out && !write_all(out,bytes,n)) { op->code=IO_ERROR; break; }
        done+=n;
        if(op->fileProgress) op->fileProgress(op->progressData,done,item->size);
    }
    if(op->code==SUCCESS && item->size && (BCryptFinishHash(hash,digest,sizeof(digest),0)<0 ||
       memcmp(item->sha1,digest,sizeof(digest)))) op->code=ARCHIVE_ERROR;
    if(hash) BCryptDestroyHash(hash);
    if(alg) BCryptCloseAlgorithmProvider(alg,0);
    c->close(file);
    return op->code==SUCCESS;
}
