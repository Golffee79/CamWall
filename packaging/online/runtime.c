/* SPDX-License-Identifier: GPL-3.0-only
 * Extraction-only AppImage type-2 launcher. Uses system unsquashfs.
 * No bundled library code; dynamically links system libc.
 */
#define _GNU_SOURCE
#include <elf.h>
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
static int run(char *const args[]) {
    pid_t p = fork(); int status;
    if (p < 0) return 1;
    if (!p) { execvp(args[0], args); perror(args[0]); _exit(127); }
    while (waitpid(p, &status, 0) < 0) { if (errno != EINTR) return 1; }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
int main(int argc, char **argv) {
    char self[PATH_MAX], offset[32], temp[]="/tmp/camwall-image-XXXXXX";
    char dir[PATH_MAX], app[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", self, sizeof self-1);
    if(n < 0 || n >= (ssize_t)sizeof self-1) return 1;
    self[n]=0;
    FILE *f=fopen(self,"rb"); Elf64_Ehdr h;
    if(!f) return 1;
    if(fread(&h,sizeof h,1,f)!=1) { fclose(f); return 1; }
    fclose(f);
    snprintf(offset,sizeof offset,"%llu",(unsigned long long)(h.e_shoff+(unsigned long long)h.e_shentsize*h.e_shnum));
    if(argc==2 && !strcmp(argv[1],"--appimage-offset")) { puts(offset); return 0; }
    if(argc==2 && !strcmp(argv[1],"--appimage-version")) { puts("CamWall extraction-only type-2 runtime 1"); return 0; }
    if(argc==2 && !strcmp(argv[1],"--appimage-extract")) {
        if(access("squashfs-root",F_OK)==0) { fputs("squashfs-root already exists\n",stderr); return 1; }
        char *a[]={"unsquashfs","-no-progress","-o",offset,"-d","squashfs-root",self,NULL};
        return run(a);
    }
    if(!mkdtemp(temp)) { perror("mkdtemp"); return 1; }
    snprintf(dir,sizeof dir,"%s/root",temp);
    snprintf(app,sizeof app,"%s/root/AppRun",temp);
    char *extract[]={"unsquashfs","-no-progress","-o",offset,"-d",dir,self,NULL};
    int rc=run(extract);
    if(!rc) {
        int first=argc>1 && !strcmp(argv[1],"--appimage-extract-and-run") ? 2 : 1;
        char **a=calloc((size_t)argc+1,sizeof *a);
        if(!a) rc=1;
        else { a[0]=app; for(int i=first;i<argc;i++) a[i-first+1]=argv[i]; rc=run(a); free(a); }
    }
    char *clean[]={"/bin/rm","-rf","--",temp,NULL}; run(clean);
    return rc;
}
