#include "engine.h"

#define LIBARCHIVE_STATIC
#include <archive.h>
#include <archive_entry.h>
#include <zlib.h>
#include <bzlib.h>
#define LZMA_API_STATIC
#include <lzma.h>
#include <zstd.h>
#include <lz4frame.h>
#include <wchar.h>
#include "streams.h"
#include "wim.h"

#define INFO(title,ext) {L##title, L##ext, L##title L" (*." L##ext L")\0*." L##ext L"\0"}
const FormatInfo format_info[FORMAT_COUNT]={
    INFO("ZIP","zip"), INFO("7z","7z"), INFO("TAR.GZ","tar.gz"), INFO("PQMEM (AI)","pqmem"),
    INFO("ZIP64","zip"), INFO("TAR","tar"), INFO("TAR.BZ2","tar.bz2"), INFO("TAR.XZ","tar.xz"),
    INFO("TAR.ZST","tar.zst"), INFO("TAR.LZ4","tar.lz4"), INFO("ISO 9660","iso"), INFO("PQA","pqa"),
    INFO("GZ","gz"), INFO("BZ2","bz2"), INFO("XZ","xz"), INFO("ZST","zst"), INFO("LZ4","lz4")
};

static bool suffix(const W *path,const W *end) {
    size_t n=length(path), k=length(end);
    return n>=k && equal(path+n-k,end);
}

static Format single_format(const W *path) {
    const W *name=basename_w(path), *end=wcsrchr(name,L'.');
    if(!end || (end-name>=4 && CompareStringOrdinal(end-4,4,L".tar",4,TRUE)==CSTR_EQUAL)) return FORMAT_COUNT;
    for(Format i=SINGLE_GZ;i<FORMAT_COUNT;i++)
        if(equal(end+1,format_info[i].suffix)) return i;
    return FORMAT_COUNT;
}
static int codec(Format f) {
    switch(f) {
    case TAR_GZ:  case SINGLE_GZ:  return ARCHIVE_FILTER_GZIP;
    case TAR_BZ2: case SINGLE_BZ2: return ARCHIVE_FILTER_BZIP2;
    case TAR_XZ:  case SINGLE_XZ:  return ARCHIVE_FILTER_XZ;
    case TAR_ZST: case SINGLE_ZST: return ARCHIVE_FILTER_ZSTD;
    case TAR_LZ4: case SINGLE_LZ4: return ARCHIVE_FILTER_LZ4;
    default: return ARCHIVE_FILTER_NONE;
    }
}

static bool failed(Operation *op,Error code,const W *detail) {
    op->code=code;
    if(detail) copy(op->detail,ARRAY(op->detail),detail);
    return false;
}
static bool contains(const char *str,const char *word) {
    if(!str) return false;
    for(;*str;str++) {
        size_t n=0;
        while(word[n] && str[n]==word[n]) n++;
        if(!word[n]) return true;
    }
    return false;
}
static bool native_error(Operation *op,struct archive *archive) {
    const char *s=archive_error_string(archive);
    Error code=ARCHIVE_ERROR;
    if(contains(s,"not supported") && (contains(s,"ncrypt") || contains(s,"assword"))) code=UNSUPPORTED_ENCRYPTION;
    else if(contains(s,"assphrase") || contains(s,"assword")) code=PASSWORD_ERROR;
    if(s) MultiByteToWideChar(0,0,s,-1,op->detail,ARRAY(op->detail));
    return failed(op,code,0);
}
static bool report(Operation *op,unsigned value) {
    if((op->cancel && InterlockedCompareExchange(op->cancel,0,0)) ||
       (op->progress && !op->progress(op->progressData,value))) return failed(op,CANCELED,0);
    return true;
}
static void report_file(Operation *op,uint64_t done,uint64_t total) {
    if(op->fileProgress) op->fileProgress(op->progressData,done,total);
}
void entries_free(Entries *list) {
    for(unsigned i=0;i<list->count;i++) release(list->items[i].name);
    release(list->items);
    *list=(Entries){0};
}
static bool list_entry(Entries *list,const W *name,uint64_t size,bool folder,bool encrypted,Operation *op) {
    if(list->count==list->capacity) {
        unsigned capacity=list->capacity ? list->capacity*2 : 256;
        if(capacity>4194304) return failed(op,NO_MEMORY,0);
        void *next=resize(list->items,(size_t)capacity*sizeof(Entry));
        if(!next) return failed(op,NO_MEMORY,0);
        list->items=next; list->capacity=capacity;
    }
    W *saved=duplicate(name);
    if(!saved) return failed(op,NO_MEMORY,0);
    list->items[list->count++]=(Entry){.name=saved,.size=size,.folder=folder,.encrypted=encrypted};
    return true;
}
static struct archive *reader(const W *path,const W *password,Operation *op) {
    size_t n=length(path);
    if(n>=7 && path[n-4]==L'.' && wcsspn(path+n-3,L"0123456789")==3 &&
       !suffix(path,L".001") && ((n>=8 && CompareStringOrdinal(path+n-8,4,L".zip",4,TRUE)==CSTR_EQUAL) ||
       CompareStringOrdinal(path+n-7,3,L".7z",3,TRUE)==CSTR_EQUAL)) {
        failed(op,BAD_PARTS,path); return NULL;
    }
    struct archive *archive=archive_read_new();
    if(!archive) { failed(op,NO_MEMORY,0); return 0; }
    if(suffix(path,L".pqa")) {
        if(archive_read_set_format(archive,ARCHIVE_FORMAT_TAR)==ARCHIVE_OK && pqa_open_read(archive,path,op))
            return archive;
        if(op->code==SUCCESS) native_error(op,archive);
        archive_read_free(archive); return NULL;
    }
    /* Only built-in codecs. The catch-all filter can run external programs. */
    if(archive_read_support_filter_gzip(archive)!=ARCHIVE_OK ||
       archive_read_support_filter_bzip2(archive)!=ARCHIVE_OK ||
       archive_read_support_filter_lzma(archive)!=ARCHIVE_OK ||
       archive_read_support_filter_lzip(archive)!=ARCHIVE_OK ||
       archive_read_support_filter_xz(archive)!=ARCHIVE_OK ||
       archive_read_support_filter_lz4(archive)!=ARCHIVE_OK ||
       archive_read_support_filter_zstd(archive)!=ARCHIVE_OK ||
       archive_read_support_filter_compress(archive)!=ARCHIVE_OK ||
       archive_read_support_filter_uu(archive)!=ARCHIVE_OK ||
       archive_read_support_filter_rpm(archive)!=ARCHIVE_OK ||
       archive_read_support_format_all(archive)!=ARCHIVE_OK) {
        native_error(op,archive); archive_read_free(archive); return NULL;
    }
    if(*password) {
        char key[2048]={0};
        int count=WideCharToMultiByte(65001,0,password,-1,key,ARRAY(key),0,0);
        int result=count ? archive_read_add_passphrase(archive,key) : -30;
        SecureZeroMemory(key,sizeof(key));
        if(result<0) { failed(op,PASSWORD_ERROR,0); archive_read_free(archive); return 0; }
    }
    if(suffix(path,L".001")) {
        if(parts_open_read(archive,path,op)) return archive;
        if(op->code!=SUCCESS) { archive_read_free(archive); return NULL; }
    } else if(archive_read_open_filename_w(archive,path,65536)>=0) return archive;
    native_error(op,archive); archive_read_free(archive); return 0;
}
static const W *entry_name(struct archive_entry *entry,W *buffer) {
    const W *name=archive_entry_pathname_w(entry);
    if(name && *name) return name;
    const char *utf8=archive_entry_pathname_utf8(entry);
    if(utf8 && MultiByteToWideChar(65001,8,utf8,-1,buffer,PATH_CAP)>0) return buffer;
    return 0;
}
static bool root_entry(const W *name) {
    return equal(name,L".") || equal(name,L"./") || equal(name,L".\\");
}
static bool single_stream(const W *,const W *,Entries *,Operation *);
static bool wim_stream(const W *,const W *,Entries *,const Entries *,const bool *,Operation *);
bool read_archive(const W *path,const W *password,Entries *list,Operation *op) {
    if(single_file(single_format(path))) return single_stream(path,NULL,list,op);
    if(suffix(path,L".wim")) return wim_stream(path,NULL,list,NULL,NULL,op);
    W buffer[PATH_CAP];
    struct archive *archive=reader(path,password,op);
    if(!archive) return false;
    struct archive_entry *entry;
    int status;
    while(report(op,list->count) && (status=archive_read_next_header(archive,&entry))!=1) {
        if(status < -20) { native_error(op,archive); break; }
        const W *name=entry_name(entry,buffer);
        if(!name) { failed(op,UNSAFE_NAME,0); break; }
        int64_t bytes=archive_entry_size(entry);
        if(!root_entry(name) && !list_entry(list,name,bytes>0 ? (uint64_t)bytes : 0,
            archive_entry_filetype(entry)==AE_IFDIR,archive_entry_is_encrypted(entry)>0,op)) break;
        if(archive_read_data_skip(archive)<-20) { native_error(op,archive); break; }
    }
    archive_read_free(archive);
    if(op->code!=SUCCESS) entries_free(list);
    return op->code==SUCCESS;
}

/* Reject Windows device names, aliases, alternate streams and traversal before writing. */
static bool safe_part(const W *part) {
    if(!*part) return false;
    size_t n=length(part);
    if(part[n-1]==L'.' || part[n-1]==L' ') return false;
    W stem[12]={0};
    for(size_t i=0; i<n; i++) {
        W c=part[i];
        if(c<32 || c==L':' || c==L'"' || c==L'<' || c==L'>' || c==L'|' || c==L'*' ||
           c==L'?' || c==L'\\' || c==L'/') return false;
    }
    size_t i=0;
    while(i<n && i<ARRAY(stem)-1 && part[i]!=L'.') { stem[i]=part[i]; i++; }
    while(i && stem[i-1]==L' ') stem[--i]=0;
    if(equal(stem,L"CON") || equal(stem,L"NUL") || equal(stem,L"AUX") || equal(stem,L"PRN") ||
       equal(stem,L"CONIN$") || equal(stem,L"CONOUT$")) return false;
    if(i==4) {
        W last=stem[3]; stem[3]=0;
        if(((last>=L'0' && last<=L'9') || last==0xb9 || last==0xb2 || last==0xb3) &&
           (equal(stem,L"COM") || equal(stem,L"LPT"))) return false;
    }
    return true;
}
bool valid_filename(const W *name) {
    return length(name)<=255 && safe_part(name);
}
static bool make_directory(const W *path) {
    if(CreateDirectoryW(path,0)) return true;
    DWORD attrs=GetFileAttributesW(path);
    return attrs!=INVALID_ATTRS && (attrs&DIR) && !(attrs&REPARSE);
}
static bool unpack_path(W *output,const W *base,const W *name,bool folder,Operation *op) {
    if(name[0]==L'/' || name[0]==L'\\' || !join(output,PATH_CAP,base,L"")) return failed(op,UNSAFE_NAME,name);
    size_t used=length(output);
    unsigned segments=0;
    while(*name) {
        W part[260];
        size_t n=0;
        while(*name && *name!=L'/' && *name!=L'\\') {
            if(n>=ARRAY(part)-1) return failed(op,UNSAFE_NAME,0);
            part[n++]=*name++;
        }
        part[n]=0;
        while(*name==L'/' || *name==L'\\') name++;
        if(equal(part,L".")) continue;
        if(!safe_part(part) || !append(output,PATH_CAP,part)) return failed(op,UNSAFE_NAME,part);
        if(++segments>125) return failed(op,UNSAFE_NAME,part);
        if(*name) {
            if(!make_directory(output)) return failed(op,IO_ERROR,output);
            if(!append(output,PATH_CAP,L"\\")) return failed(op,UNSAFE_NAME,0);
        }
    }
    if(!segments || length(output)==used) return failed(op,UNSAFE_NAME,0);
    if(folder && !make_directory(output)) return failed(op,IO_ERROR,output);
    return true;
}
static void remove_temp_tree(const W *path,unsigned depth) {
    if(depth>130) return;
    W item[PATH_CAP];
    FindData info;
    if(!join(item,PATH_CAP,path,L"*")) return;
    Handle find=FindFirstFileW(item,&info);
    if(find!=BAD_HANDLE) {
        do {
            if(equal(info.cFileName,L".") || equal(info.cFileName,L"..") || !join(item,PATH_CAP,path,info.cFileName)) continue;
            if(info.dwFileAttributes&DIR) {
                if(info.dwFileAttributes&REPARSE) RemoveDirectoryW(item); else remove_temp_tree(item,depth+1);
            } else DeleteFileW(item);
        } while(FindNextFileW(find,&info));
        FindClose(find);
    }
    RemoveDirectoryW(path);
}
static bool temp_name(W *temp,const W *target) {
    W parent[PATH_CAP], n[32];
    if(!parent_w(parent,ARRAY(parent),target) || !join(temp,PATH_CAP,parent,L".archiwa-")) return false;
    number(n,GetCurrentProcessId());
    if(!append(temp,PATH_CAP,n) || !append(temp,PATH_CAP,L"-")) return false;
    number(n,GetTickCount64());
    return append(temp,PATH_CAP,n);
}
static bool read_data(struct archive *archive,Handle output,Operation *op,unsigned index,int64_t size) {
    char bytes[65536];
    int64_t count;
    uint64_t done=0, total=size>0 ? (uint64_t)size : 0;
    report_file(op,0,total);
    while((count=archive_read_data(archive,bytes,sizeof(bytes)))>0) {
        if(!report(op,index)) return false;
        if(output && !write_all(output,bytes,(DWORD)count)) return failed(op,IO_ERROR,0);
        done+=(uint64_t)count;
        report_file(op,done,total);
    }
    return count==0 || native_error(op,archive);
}
static bool wanted(const Entries *list,const bool *selected,unsigned index,const W *name) {
    if(!selected) return true;
    if(index>=list->count || !equal(list->items[index].name,name)) return false;
    if(selected[index]) return true;
    for(unsigned i=0;i<list->count;i++) {
        if(!selected[i] || !list->items[i].folder) continue;
        const W *parent=list->items[i].name;
        size_t n=length(parent);
        while(n && (parent[n-1]==L'/' || parent[n-1]==L'\\')) n--;
        if(length(name)>n && (name[n]==L'/' || name[n]==L'\\') &&
           CompareStringOrdinal(parent,(int)n,name,(int)n,0)==2) return true;
    }
    return false;
}
/* A valid empty frame and a decoder that failed before producing any bytes
   must give different results. Require each native decoder to reach its end
   marker, including the last member of concatenated streams. */
static void decode_stream(HANDLE in,HANDLE out,Format fmt,uint64_t *done,Operation *op) {
    BYTE input[65536],data[65536];
    z_stream gz={0};
    bz_stream bz={0};
    lzma_stream xz=LZMA_STREAM_INIT;
    ZSTD_DStream *zs=NULL;
    LZ4F_dctx *lz=NULL;
    bool ok=false,ended=false,eof=false;
    switch(fmt) {
    case SINGLE_GZ: ok=inflateInit2(&gz,31)==Z_OK; break;
    case SINGLE_BZ2: ok=BZ2_bzDecompressInit(&bz,0,0)==BZ_OK; break;
    case SINGLE_XZ: ok=lzma_stream_decoder(&xz,256ULL<<20,LZMA_CONCATENATED)==LZMA_OK; break;
    case SINGLE_ZST:
        zs=ZSTD_createDStream();
        ok=zs && !ZSTD_isError(ZSTD_initDStream(zs)) &&
           !ZSTD_isError(ZSTD_DCtx_setParameter(zs,ZSTD_d_windowLogMax,28));
        break;
    case SINGLE_LZ4: ok=!LZ4F_isError(LZ4F_createDecompressionContext(&lz,LZ4F_VERSION)); break;
    default: break;
    }
    if(!ok) failed(op,NO_MEMORY,NULL);
    DWORD pos=0,got=0;
    while(ok && report(op,0)) {
        if(pos==got && !eof) {
            if(!ReadFile(in,input,sizeof(input),&got,NULL)) { failed(op,IO_ERROR,NULL); break; }
            pos=0;
            eof=!got;
        }
        if(ended) {
            if(eof) break;
            if(fmt==SINGLE_GZ) ok=inflateReset(&gz)==Z_OK;
            if(fmt==SINGLE_BZ2) {
                BZ2_bzDecompressEnd(&bz);
                bz=(bz_stream){0};
                ok=BZ2_bzDecompressInit(&bz,0,0)==BZ_OK;
            }
            if(!ok) { failed(op,NO_MEMORY,NULL); break; }
            ended=false;
        }
        const DWORD avail=got-pos;
        size_t used=0,n=0;
        BYTE *p=input+pos;
        if(fmt==SINGLE_GZ) {
            gz.next_in=p; gz.avail_in=avail;
            gz.next_out=data; gz.avail_out=sizeof(data);
            int ret=inflate(&gz,Z_NO_FLUSH);
            ended=ret==Z_STREAM_END;
            ok=ended || ret==Z_OK;
            used=avail-gz.avail_in; n=sizeof(data)-gz.avail_out;
        } else if(fmt==SINGLE_BZ2) {
            bz.next_in=(char *)p; bz.avail_in=avail;
            bz.next_out=(char *)data; bz.avail_out=sizeof(data);
            int ret=BZ2_bzDecompress(&bz);
            ended=ret==BZ_STREAM_END;
            ok=ended || ret==BZ_OK;
            used=avail-bz.avail_in; n=sizeof(data)-bz.avail_out;
        } else if(fmt==SINGLE_XZ) {
            xz.next_in=p; xz.avail_in=avail;
            xz.next_out=data; xz.avail_out=sizeof(data);
            lzma_ret ret=lzma_code(&xz,eof ? LZMA_FINISH : LZMA_RUN);
            ended=ret==LZMA_STREAM_END;
            ok=ended || ret==LZMA_OK;
            used=avail-xz.avail_in; n=sizeof(data)-xz.avail_out;
        } else if(fmt==SINGLE_ZST) {
            ZSTD_inBuffer src={p,avail,0};
            ZSTD_outBuffer dst={data,sizeof(data),0};
            size_t ret=ZSTD_decompressStream(zs,&dst,&src);
            ended=ret==0; ok=!ZSTD_isError(ret);
            used=src.pos; n=dst.pos;
        } else {
            used=avail; n=sizeof(data);
            size_t ret=LZ4F_decompress(lz,data,&n,p,&used,NULL);
            ended=ret==0; ok=!LZ4F_isError(ret);
        }
        if(!ok || (!used && !n && !(ended && eof))) { failed(op,ARCHIVE_ERROR,NULL); break; }
        if(out && n && !write_all(out,data,(DWORD)n)) { failed(op,IO_ERROR,NULL); break; }
        pos+=(DWORD)used;
        *done+=n;
    }
    if(gz.state) inflateEnd(&gz);
    if(bz.state) BZ2_bzDecompressEnd(&bz);
    lzma_end(&xz);
    if(zs) ZSTD_freeDStream(zs);
    if(lz) LZ4F_freeDecompressionContext(lz);
}

/* A single-file codec preserves exactly one byte stream, even if those bytes
   are another archive. Derive the name locally, ignoring embedded paths. */
static bool single_stream(const W *path,const W *base,Entries *list,Operation *op) {
    W name[256],target[PATH_CAP];
    Format fmt=single_format(path);
    if(!copy(name,ARRAY(name),basename_w(path))) return failed(op,UNSAFE_NAME,0);
    W *ext=wcsrchr(name,L'.');
    if(!ext) return failed(op,ARCHIVE_ERROR,0);
    *ext=0;
    if(!valid_filename(name)) return failed(op,UNSAFE_NAME,name);
    Handle out=NULL;
    if(base) {
        if(!unpack_path(target,base,name,false,op)) return false;
        out=CreateFileW(target,WRITE_ACCESS,0,NULL,CREATE_NEW,NORMAL_FILE,NULL);
        if(out==BAD_HANDLE) return failed(op,IO_ERROR,name);
    }
    uint64_t done=0;
    HANDLE in=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                          FILE_FLAG_SEQUENTIAL_SCAN,NULL);
    if(in==INVALID_HANDLE_VALUE) failed(op,IO_ERROR,path);
    else {
        decode_stream(in,out,fmt,&done,op);
        CloseHandle(in);
    }
    if(out) CloseHandle(out);
    if(op->code==SUCCESS && list) return list_entry(list,name,done,false,false,op);
    return op->code==SUCCESS;
}

typedef struct {
    const W *base;
    Entries *preview;
    const Entries *list;
    const bool *selected;
    unsigned index;
    Operation *op;
} WimJob;

static bool wim_item(const WimItem *item,void *user) {
    WimJob *job=user;
    unsigned index=job->index++;
    Operation *op=job->op;
    if(!report(op,index)) return false;
    if(job->preview) return list_entry(job->preview,item->name,item->size,item->folder,false,op);
    if(job->selected && (index>=job->list->count || wcscmp(job->list->items[index].name,item->name)))
        return failed(op,SOURCE_CHANGED,item->name);
    if(!wanted(job->list,job->selected,index,item->name)) return true;
    if(item->link) return failed(op,UNSAFE_NAME,item->name);
    W output[PATH_CAP];
    if(job->base && !unpack_path(output,job->base,item->name,item->folder,op)) return false;
    if(item->folder) return true;
    Handle file=NULL;
    if(job->base) {
        file=CreateFileW(output,WRITE_ACCESS,0,NULL,CREATE_NEW,NORMAL_FILE,NULL);
        if(file==BAD_HANDLE) return failed(op,IO_ERROR,item->name);
    }
    bool ok=wim_copy(item,file,index,op);
    if(file) CloseHandle(file);
    return ok;
}

static bool wim_stream(const W *path,const W *base,Entries *preview,const Entries *list,
                       const bool *selected,Operation *op) {
    WimJob job={base,preview,list,selected,0,op};
    bool ok=wim_walk(path,wim_item,&job,op);
    if(!ok && preview) entries_free(preview);
    if(ok && selected && job.index!=list->count) return failed(op,SOURCE_CHANGED,path);
    return ok;
}

static bool stream_archive(const W *path,const W *password,const W *base,const Entries *list,const bool *selected,Operation *op) {
    if(single_file(single_format(path))) return single_stream(path,base,NULL,op);
    if(suffix(path,L".wim")) return wim_stream(path,base,NULL,list,selected,op);
    struct archive *archive=reader(path,password,op);
    if(!archive) return false;
    struct archive_entry *entry;
    int status;
    unsigned index=0;
    W output[PATH_CAP], buffer[PATH_CAP];
    while(report(op,index) && (status=archive_read_next_header(archive,&entry))!=1) {
        if(status<-20) { native_error(op,archive); break; }
        if(!base) {
            if(!read_data(archive,0,op,index++,archive_entry_size(entry))) break;
            continue;
        }
        const W *name=entry_name(entry,buffer);
        if(!name) { failed(op,UNSAFE_NAME,0); break; }
        if(root_entry(name)) continue;
        if(selected && (index>=list->count || CompareStringOrdinal(list->items[index].name,-1,name,-1,0)!=2)) {
            failed(op,ARCHIVE_ERROR,name); break;
        }
        if(!wanted(list,selected,index++,name)) continue;
        unsigned type=archive_entry_filetype(entry);
        if((type!=0100000 && type!=0040000) || archive_entry_hardlink_w(entry) || archive_entry_hardlink_utf8(entry)) {
            failed(op,UNSAFE_NAME,name); break;
        }
        if(!unpack_path(output,base,name,type==0040000,op)) break;
        if(type==0040000) continue;
        Handle file=CreateFileW(output,WRITE_ACCESS,0,0,CREATE_NEW,NORMAL_FILE,0);
        if(file==BAD_HANDLE) { failed(op,exists(output) ? EXISTS : IO_ERROR,name); break; }
        bool result=read_data(archive,file,op,index,archive_entry_size(entry));
        if(result && archive_entry_mtime_is_set(entry)) {
            int64_t stamp=archive_entry_mtime(entry);
            if(stamp>=-11644473600LL && stamp<253402300800LL) {
                uint64_t ticks=(uint64_t)(stamp+11644473600LL)*10000000ULL;
                FileTime time={(DWORD)ticks,(DWORD)(ticks>>32)};
                SetFileTime(file,0,0,&time);
            }
        }
        CloseHandle(file);
        if(!result) break;
    }
    if(op->code==SUCCESS && selected && index!=list->count) failed(op,ARCHIVE_ERROR,0);
    archive_read_free(archive);
    return op->code==SUCCESS;
}
bool unpack_archive(const W *path,const W *password,const W *destination,const Entries *list,const bool *selected,Operation *op) {
    W temp[PATH_CAP];
    if(exists(destination)) return failed(op,EXISTS,destination);
    if(!temp_name(temp,destination) || !CreateDirectoryW(temp,0)) return failed(op,IO_ERROR,destination);
    bool ok=stream_archive(path,password,temp,list,selected,op) && report(op,list ? list->count : 0);
    if(ok && !MoveFileExW(temp,destination,0)) ok=failed(op,exists(destination) ? EXISTS : IO_ERROR,destination);
    if(!ok) remove_temp_tree(temp,0);
    return ok;
}
bool test_archive(const W *path,const W *password,Operation *op) {
    return stream_archive(path,password,0,0,0,op);
}
static bool add_source(struct archive *archive,const W *source,const W *name,const Entry *expected,
                       Operation *op,unsigned *count,unsigned depth) {
    if(depth>100 || !report(op,*count)) return op->code!=SUCCESS ? false : failed(op,IO_ERROR,source);
    if((archive_format(archive)&ARCHIVE_FORMAT_BASE_MASK)==ARCHIVE_FORMAT_ISO9660) {
        /* Joliet truncates long components and cannot encode surrogate pairs. */
        const W *part=basename_w(source);
        if(length(part)>64) return failed(op,ISO_NAME,name);
        for(;*part;part++) if(*part>=0xd800 && *part<=0xdfff) return failed(op,ISO_NAME,name);
    }
    DWORD attrs=GetFileAttributesW(source);
    if(attrs==INVALID_ATTRS) return failed(op,expected ? SOURCE_CHANGED : IO_ERROR,source);
    if(attrs&REPARSE) return failed(op,SOURCE_LINK,source);
    bool isFolder=(attrs&DIR)!=0;
    if(expected && isFolder) return failed(op,SOURCE_CHANGED,source);
    Handle file=CreateFileW(source,READ_ACCESS,SHARE_READ,0,OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT|(isFolder ? FILE_FLAG_BACKUP_SEMANTICS : NORMAL_FILE),0);
    if(file==BAD_HANDLE) return failed(op,IO_ERROR,source);
    BY_HANDLE_FILE_INFORMATION data;
    if(!GetFileInformationByHandle(file,&data)) {
        CloseHandle(file); return failed(op,IO_ERROR,source);
    }
    if(data.dwFileAttributes&REPARSE) {
        CloseHandle(file); return failed(op,SOURCE_LINK,source);
    }
    if(((data.dwFileAttributes&DIR)!=0)!=isFolder) {
        CloseHandle(file); return failed(op,SOURCE_CHANGED,source);
    }
    uint64_t size=isFolder ? 0 : ((uint64_t)data.nFileSizeHigh<<32)|data.nFileSizeLow;
    uint64_t ticks=((uint64_t)data.ftLastWriteTime.dwHighDateTime<<32)|data.ftLastWriteTime.dwLowDateTime;
    if(expected && (size!=expected->size || ticks!=expected->stamp)) {
        CloseHandle(file); return failed(op,SOURCE_CHANGED,source);
    }
    struct archive_entry *entry=archive_entry_new();
    if(!entry) { CloseHandle(file); return failed(op,NO_MEMORY,0); }
    archive_entry_copy_pathname_w(entry,name);
    archive_entry_set_filetype(entry,isFolder ? 0040000 : 0100000);
    archive_entry_set_perm(entry,isFolder ? 0755 : 0644);
    archive_entry_set_size(entry,(int64_t)size);
    archive_entry_set_mtime(entry,(int64_t)(ticks/10000000)-11644473600LL,(long)((ticks%10000000)*100));
    FindData info;
    bool ok=archive_write_header(archive,entry)==0 || native_error(op,archive);
    archive_entry_free(entry);
    if(ok && !isFolder) {
        char bytes[65536];
        uint64_t done=0;
        report_file(op,0,size);
        while(done<size && (ok=report(op,*count))) {
            uint64_t remaining=size-done;
            DWORD actual=0, request=remaining>sizeof(bytes) ? sizeof(bytes) : (DWORD)remaining;
            if(!ReadFile(file,bytes,request,&actual,0) || !actual) { ok=failed(op,IO_ERROR,source); break; }
            if(archive_write_data(archive,bytes,actual)!=(int64_t)actual) { ok=native_error(op,archive); break; }
            done+=actual;
            report_file(op,done,size);
        }
    }
    CloseHandle(file);
    if(!ok) return false;
    (*count)++;
    if(!isFolder) return true;
    W child[PATH_CAP], archived[PATH_CAP];
    if(!join(child,ARRAY(child),source,L"*")) return failed(op,IO_ERROR,source);
    Handle find=FindFirstFileW(child,&info);
    if(find==BAD_HANDLE) return GetLastError()==2 || failed(op,IO_ERROR,source);
    do {
        if(equal(info.cFileName,L".") || equal(info.cFileName,L"..")) continue;
        if(!join(child,ARRAY(child),source,info.cFileName) || !copy(archived,ARRAY(archived),name) ||
            !append(archived,ARRAY(archived),L"/") || !append(archived,ARRAY(archived),info.cFileName)) {
            ok=failed(op,IO_ERROR,source); break;
        }
        if(!add_source(archive,child,archived,0,op,count,depth+1)) { ok=false; break; }
    } while(FindNextFileW(find,&info));
    if(ok && GetLastError()!=18) ok=failed(op,IO_ERROR,source);
    FindClose(find);
    return ok;
}
static struct archive *start_archive(const W *target,W *temp,Format format,unsigned level,const W *password,Operation *op) {
    if(exists(target)) { failed(op,EXISTS,target); return 0; }
    if(!temp_name(temp,target)) { failed(op,IO_ERROR,target); return 0; }
    Handle placeholder=CreateFileW(temp,WRITE_ACCESS,0,0,CREATE_NEW,NORMAL_FILE,0);
    if(placeholder==BAD_HANDLE) { failed(op,IO_ERROR,target); return 0; }
    CloseHandle(placeholder);
    struct archive *archive=archive_write_new();
    if(!archive) { DeleteFileW(temp); failed(op,NO_MEMORY,0); return 0; }
    char quality[]="compression-level=6";
    quality[ARRAY(quality)-2]=(char)('0'+level);
    int status;
    switch(format) {
    case PQMEM:
        status=archive_write_set_format_zip(archive);
        if(!status) status=archive_write_set_options(archive,"zip:compression=store");
        break;
    case ZIP:
    case ZIP_64:
        status=archive_write_set_format_zip(archive);
        if(!status) status=archive_write_set_options(archive,"zip:hdrcharset=UTF-8");
        if(!status && format==ZIP_64) status=archive_write_set_options(archive,"zip:zip64");
        break;
    case SEVEN_Z:
        status=archive_write_set_format_7zip(archive);
        break;
    case ISO_IMAGE:
        status=archive_write_set_format_iso9660(archive);
        if(!status) status=archive_write_set_options(archive,"iso9660:!rockridge");
        break;
    default:
        if(single_file(format)) status=archive_write_set_format_raw(archive);
        else {
            status=archive_write_set_format_pax_restricted(archive);
            if(!status) status=archive_write_set_options(archive,"pax:hdrcharset=UTF-8");
        }
        if(!status && codec(format)!=ARCHIVE_FILTER_NONE)
            status=archive_write_add_filter(archive,codec(format));
    }
    if(!status && format==SEVEN_Z && level==9) status=archive_write_set_options(archive,"7zip:compression=lzma2");
    if(!status && format!=PQMEM && format!=PQA && supports_level(format)) status=archive_write_set_options(archive,quality);
    if(!status && *password && supports_password(format)) {
        char key[2048]={0};
        int n=WideCharToMultiByte(65001,0,password,-1,key,ARRAY(key),0,0);
        status=n ? archive_write_set_passphrase(archive,key) : -30;
        SecureZeroMemory(key,sizeof(key));
        if(!status) status=archive_write_set_options(archive,"zip:encryption=aes256");
    }
    if(!status && format==PQA) {
        if(pqa_open_write(archive,temp,level,op)) return archive;
        status=ARCHIVE_FATAL;
    } else if(!status) status=archive_write_open_filename_w(archive,temp);
    if(status==0) return archive;
    native_error(op,archive);
    archive_write_free(archive);
    DeleteFileW(temp);
    return 0;
}
static bool finish_archive(struct archive *archive,const W *temp,const W *target,bool ok,unsigned done,Operation *op) {
    if(ok && archive_write_close(archive)!=0) ok=native_error(op,archive);
    archive_write_free(archive);
    if(ok) ok=op->code==SUCCESS && report(op,done);
    if(ok && !MoveFileExW(temp,target,0)) ok=failed(op,exists(target) ? EXISTS : IO_ERROR,target);
    if(!ok) DeleteFileW(temp);
    return ok;
}
bool make_archive(const W *target,const W *const *paths,unsigned count,Format format,unsigned level,const W *password,Operation *op) {
    if(!count || (unsigned)format>=FORMAT_COUNT) return failed(op,IO_ERROR,0);
    if(single_file(format) && (count!=1 || directory(paths[0]))) return failed(op,SINGLE_INPUT,0);
    if(!supports_password(format) && *password) return failed(op,UNSUPPORTED_ENCRYPTION,0);
    if(format==PQMEM && count>256) return failed(op,MEMORY_INPUT,0);
    for(unsigned i=0;i<count;i++) {
        const W *name=basename_w(paths[i]);
        if(!*name) return failed(op,IO_ERROR,paths[i]);
        size_t n=length(paths[i]);
        if(directory(paths[i]) && length(target)>n && target[n]==L'\\' &&
           CompareStringOrdinal(paths[i],(int)n,target,(int)n,1)==2) return failed(op,IO_ERROR,target);
        for(unsigned j=0;j<i;j++) {
            const W *other=basename_w(paths[j]);
            /* PQMEM names are also normalized by the Unicode search index. */
            if(equal(name,other) || (format==PQMEM &&
               CompareStringEx(LOCALE_NAME_INVARIANT,NORM_IGNORECASE,name,-1,other,-1,NULL,NULL,0)==CSTR_EQUAL))
                return failed(op,DUPLICATE_INPUT,name);
        }
    }
    W temp[PATH_CAP];
    struct archive *archive=start_archive(target,temp,format,level,password,op);
    if(!archive) return false;
    if(format==PQMEM) {
        bool packed=pqmem_write(archive,paths,count,level,op);
        return finish_archive(archive,temp,target,packed,count,op);
    }
    bool ok=true;
    unsigned done=0;
    for(unsigned i=0;i<count && ok;i++) ok=add_source(archive,paths[i],basename_w(paths[i]),0,op,&done,0);
    return finish_archive(archive,temp,target,ok,done,op);
}
bool make_profile_zip(const W *target,const W *root,const Entries *files,unsigned level,Operation *op) {
    if(!files->count) return failed(op,NO_MATCHES,0);
    W temp[PATH_CAP];
    struct archive *archive=start_archive(target,temp,ZIP,level,L"",op);
    if(!archive) return false;
    bool ok=true;
    unsigned done=0;
    for(unsigned i=0;i<files->count && ok;i++) {
        const Entry *file=&files->items[i];
        W path[PATH_CAP], name[PATH_CAP];
        if(!join(path,ARRAY(path),root,file->name) || !copy(name,ARRAY(name),file->name)) {
            ok=failed(op,IO_ERROR,file->name); break;
        }
        for(W *p=name;*p;p++) if(*p==L'\\') *p=L'/';
        ok=add_source(archive,path,name,file,op,&done,0);
    }
    return finish_archive(archive,temp,target,ok,done,op);
}

/* Publish the whole numbered set as one new folder. Each part is an exact
   slice, so other tools can also concatenate the original byte stream. */
bool split_archive(const W *path,const W *destination,uint64_t partSize,Operation *op) {
    W temp[PATH_CAP],part[PATH_CAP];
    if(!suffix(path,L".zip") && !suffix(path,L".7z")) return failed(op,BAD_PARTS,path);
    if(exists(destination)) return failed(op,EXISTS,destination);
    if(!partSize || !temp_name(temp,destination)) return failed(op,IO_ERROR,destination);
    HANDLE in=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                          FILE_FLAG_OPEN_REPARSE_POINT|FILE_FLAG_SEQUENTIAL_SCAN,NULL);
    if(in==INVALID_HANDLE_VALUE) return failed(op,IO_ERROR,path);
    BY_HANDLE_FILE_INFORMATION info;
    LARGE_INTEGER size={0};
    bool created=false;
    if(!GetFileInformationByHandle(in,&info) || !GetFileSizeEx(in,&size)) failed(op,IO_ERROR,path);
    else if(info.dwFileAttributes&(REPARSE|DIR)) failed(op,SOURCE_LINK,path);
    else if((uint64_t)size.QuadPart<=partSize || ((uint64_t)size.QuadPart-1)/partSize>=999)
        failed(op,SPLIT_SIZE,path);
    else if(!(created=CreateDirectoryW(temp,NULL)!=0)) failed(op,IO_ERROR,destination);
    uint64_t done=0,total=(uint64_t)size.QuadPart;
    for(unsigned i=1;op->code==SUCCESS && done<total;i++) {
        W ext[8];
        swprintf_s(ext,ARRAY(ext),L".%03u",i);
        if(!join(part,PATH_CAP,temp,basename_w(path)) || !append(part,PATH_CAP,ext)) {
            failed(op,IO_ERROR,path); break;
        }
        HANDLE out=CreateFileW(part,GENERIC_WRITE,0,NULL,CREATE_NEW,NORMAL_FILE,NULL);
        if(out==INVALID_HANDLE_VALUE) { failed(op,IO_ERROR,part); break; }
        uint64_t left=min(partSize,total-done);
        while(left && report(op,i)) {
            BYTE bytes[65536];
            DWORD n=(DWORD)min(sizeof(bytes),left),got=0;
            if(!ReadFile(in,bytes,n,&got,NULL) || got!=n || !write_all(out,bytes,n)) {
                failed(op,IO_ERROR,path); break;
            }
            left-=n; done+=n;
            report_file(op,done,total);
        }
        CloseHandle(out);
    }
    CloseHandle(in);
    if(op->code==SUCCESS && !MoveFileExW(temp,destination,0)) failed(op,IO_ERROR,destination);
    if(created && op->code!=SUCCESS) remove_temp_tree(temp,0);
    return op->code==SUCCESS;
}

static bool recoverable_name(const W *name) {
    if(!name || !*name || *name==L'/' || *name==L'\\') return false;
    while(*name) {
        size_t n=wcscspn(name,L"/\\");
        W part[256];
        if(!n || n>=ARRAY(part)) return false;
        memcpy(part,name,n*sizeof(W)); part[n]=0;
        if(!valid_filename(part)) return false;
        name+=n;
        if(*name) name++;
    }
    return true;
}

typedef struct { HANDLE file; LARGE_INTEGER size; bool ended; BYTE data[65536]; } ZipSource;

/* The streaming reader can resynchronize by skipping arbitrary bytes after
   an entry. Check the exact next boundary ourselves to detect lost headers. */
static bool zip_at(HANDLE file,int64_t offset,BYTE *data,DWORD size,DWORD *got) {
    LARGE_INTEGER zero={0},save,pos={.QuadPart=offset};
    if(offset<0 || !SetFilePointerEx(file,zero,&save,FILE_CURRENT) ||
       !SetFilePointerEx(file,pos,NULL,FILE_BEGIN)) return false;
    BOOL ok=ReadFile(file,data,size,got,NULL);
    return SetFilePointerEx(file,save,NULL,FILE_BEGIN) && ok;
}

static bool zip_boundary(ZipSource *src,int64_t *offset,int64_t start,int64_t end,
                         uint64_t raw,DWORD crc) {
    BYTE header[30],bytes[28];
    DWORD got;
    if(!zip_at(src->file,*offset,header,sizeof(header),&got) || got!=sizeof(header) ||
       memcmp(header,"PK\003\004",4)) return false;
    WORD method,name,extra;
    memcpy(&method,header+8,2);
    memcpy(&name,header+26,2);
    memcpy(&extra,header+28,2);
    if(start!=*offset+30+name+extra || end<start) return false;
    if(!method) {
        if(start>src->size.QuadPart || raw>(uint64_t)(src->size.QuadPart-start)) return false;
        end=start+(int64_t)raw;
    }
    if(end>src->size.QuadPart) return false;
    if(!zip_at(src->file,end,bytes,sizeof(bytes),&got)) return false;
    unsigned skip=0;
    if(header[6]&8) {
        /* Data descriptor with or without signature, 32- or 64-bit sizes. */
        uint64_t compressed=(uint64_t)(end-start);
        for(unsigned i=0;i<=4 && !skip;i+=4) {
            if(got<i+12 || (i && memcmp(bytes,"PK\007\010",4)) || memcmp(bytes+i,&crc,4)) continue;
            if(got>=i+20 && !memcmp(bytes+i+4,&compressed,8) && !memcmp(bytes+i+12,&raw,8)) skip=i+20;
            else if(compressed<=UINT32_MAX && raw<=UINT32_MAX &&
                    !memcmp(bytes+i+4,&compressed,4) && !memcmp(bytes+i+8,&raw,4)) skip=i+12;
        }
        if(!skip) return false;
    }
    *offset=end+skip;
    const BYTE *p=bytes+skip;
    return got==skip || (got>=skip+4 && (!memcmp(p,"PK\003\004",4) ||
        !memcmp(p,"PK\001\002",4) || !memcmp(p,"PK\005\006",4) || !memcmp(p,"PK\006\006",4)));
}

/* A stream cut exactly between the last entry and the central directory
   needs an end signature and lookahead for a possible ZIP64 descriptor. */
static la_ssize_t recovery_input(struct archive *a,void *context,const void **ptr) {
    (void)a;
    ZipSource *src=context;
    if(src->ended) return 0;
    DWORD got=0;
    if(!ReadFile(src->file,src->data,sizeof(src->data),&got,NULL)) return -1;
    *ptr=src->data;
    if(got) return got;
    src->ended=true;
    memset(src->data,0,22);
    memcpy(src->data,"PK\005\006",4);
    return 22;
}

/* The streaming ZIP reader uses local headers, independently of the central
   directory. Never publish a partial entry or modify the source. */
bool recover_zip(const W *source,const W *target,unsigned *recovered,Operation *op) {
    *recovered=0;
    struct archive *in=archive_read_new();
    if(!in) return failed(op,NO_MEMORY,NULL);
    ZipSource input={.file=CreateFileW(source,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                                      FILE_FLAG_OPEN_REPARSE_POINT,NULL)};
    if(input.file==INVALID_HANDLE_VALUE || !GetFileSizeEx(input.file,&input.size) ||
       archive_read_support_format_zip_streamable(in)!=ARCHIVE_OK ||
       archive_read_open(in,&input,NULL,recovery_input,NULL)!=ARCHIVE_OK) {
        if(input.file!=INVALID_HANDLE_VALUE) CloseHandle(input.file);
        archive_read_free(in); return failed(op,RECOVERY_ERROR,source);
    }
    W temp[PATH_CAP],namebuf[PATH_CAP];
    struct archive *out=start_archive(target,temp,ZIP,6,L"",op);
    if(!out) { archive_read_free(in); CloseHandle(input.file); return false; }
    struct archive_entry *original;
    int64_t offset=0;
    while(report(op,*recovered)) {
        int status=archive_read_next_header(in,&original);
        if(status==ARCHIVE_EOF) break;
        if(status!=ARCHIVE_OK) { failed(op,RECOVERY_ERROR,source); break; }
        const W *name=entry_name(original,namebuf);
        unsigned type=archive_entry_filetype(original);
        if(!recoverable_name(name) || (type!=AE_IFREG && type!=AE_IFDIR) ||
           archive_entry_hardlink(original) || archive_entry_symlink(original)) {
            failed(op,UNSAFE_NAME,name); break;
        }
        if(archive_entry_is_encrypted(original)) { failed(op,UNSUPPORTED_ENCRYPTION,name); break; }
        struct archive_entry *entry=archive_entry_new();
        if(!entry) { failed(op,NO_MEMORY,NULL); break; }
        archive_entry_copy_pathname_w(entry,name);
        archive_entry_set_filetype(entry,type);
        archive_entry_set_perm(entry,type==AE_IFDIR ? 0755 : 0644);
        if(archive_entry_size_is_set(original)) archive_entry_set_size(entry,archive_entry_size(original));
        if(archive_entry_mtime_is_set(original)) archive_entry_set_mtime(entry,archive_entry_mtime(original),0);
        if(archive_write_header(out,entry)!=ARCHIVE_OK) native_error(op,out);
        archive_entry_free(entry);
        int64_t start=archive_filter_bytes(in,0);
        DWORD crc=0;
        uint64_t raw=0;
        while(op->code==SUCCESS && report(op,*recovered)) {
            BYTE bytes[65536];
            la_ssize_t n=archive_read_data(in,bytes,sizeof(bytes));
            if(n<0) { failed(op,RECOVERY_ERROR,name); break; }
            if(!n) break;
            crc=crc32(crc,bytes,(unsigned)n);
            raw+=(uint64_t)n;
            if(archive_write_data(out,bytes,n)!=n) { native_error(op,out); break; }
        }
        if(op->code!=SUCCESS) break;
        if(!zip_boundary(&input,&offset,start,archive_filter_bytes(in,0),raw,crc)) {
            failed(op,RECOVERY_ERROR,name); break;
        }
        if(archive_write_finish_entry(out)!=ARCHIVE_OK) { native_error(op,out); break; }
        (*recovered)++;
    }
    archive_read_free(in);
    CloseHandle(input.file);
    if(!*recovered && op->code==SUCCESS) failed(op,RECOVERY_ERROR,source);
    return finish_archive(out,temp,target,op->code==SUCCESS,*recovered,op);
}
