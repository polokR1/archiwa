/* Direct exercise of the exact objects used by Archiwa.exe. */
#include "engine.h"
#include <stdio.h>
#include <wchar.h>

int wmain(int argc,W **argv) {
    if(argc<3) return 2;
    Operation op={0};
    bool ok=false;
    if(equal(argv[1],L"pack") && argc>=5) {
        Format format=equal(argv[3],L"pqmem") ? PQMEM :
            equal(argv[3],L"7z") ? SEVEN_Z : equal(argv[3],L"tgz") ? TAR_GZ : ZIP;
        ok=make_archive(argv[2],(const W *const *)(argv+4),argc-4,format,6,
                        equal(argv[3],L"aes") ? L"test-password" : L"",&op);
    } else if(equal(argv[1],L"test")) {
        ok=test_archive(argv[2],argc>3 ? argv[3] : L"",&op);
    } else if(equal(argv[1],L"unpack") && argc>=4) {
        ok=unpack_archive(argv[2],argc>4 ? argv[4] : L"",argv[3],NULL,NULL,&op);
    } else return 2;
    if(!ok) fwprintf(stderr,L"Operation failed (%d) %ls\n",(int)op.code,op.detail);
    return ok ? 0 : 1;
}
