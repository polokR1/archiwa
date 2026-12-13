/* Direct exercise of the exact objects used by Archiwa.exe. */
#include "engine.h"
#include <stdio.h>
#include <wchar.h>

int wmain(int argc,W **argv) {
    if(argc<3) return 2;
    Operation op={0};
    bool ok=false;
    if(equal(argv[1],L"pack") && argc>=5) {
        Format format=FORMAT_COUNT;
        for(Format i=ZIP;i<FORMAT_COUNT;i++)
            if(equal(argv[3],format_info[i].label)) { format=i; break; }
        if(equal(argv[3],L"tgz")) format=TAR_GZ;
        if(equal(argv[3],L"pqmem")) format=PQMEM;
        if(equal(argv[3],L"aes")) format=ZIP;
        if(equal(argv[3],L"aes64")) format=ZIP_64;
        if(format==FORMAT_COUNT) return 2;
        ok=make_archive(argv[2],(const W *const *)(argv+4),argc-4,format,6,
                        (equal(argv[3],L"aes") || equal(argv[3],L"aes64")) ? L"test-password" : L"",&op);
    } else if(equal(argv[1],L"recover") && argc==4) {
        unsigned n=0;
        ok=recover_zip(argv[2],argv[3],&n,&op);
    } else if(equal(argv[1],L"split") && argc==5) {
        ok=split_archive(argv[2],argv[3],_wcstoui64(argv[4],NULL,10),&op);
    } else if(equal(argv[1],L"list")) {
        Entries files={0};
        ok=read_archive(argv[2],L"",&files,&op);
        if(ok) printf("%u\n",files.count);
        entries_free(&files);
    } else if(equal(argv[1],L"test")) {
        ok=test_archive(argv[2],argc>3 ? argv[3] : L"",&op);
    } else if(equal(argv[1],L"unpack") && argc>=4) {
        ok=unpack_archive(argv[2],argc>4 ? argv[4] : L"",argv[3],NULL,NULL,&op);
    } else return 2;
    if(!ok) fwprintf(stderr,L"Operation failed (%d) %ls\n",(int)op.code,op.detail);
    return ok ? 0 : 1;
}
