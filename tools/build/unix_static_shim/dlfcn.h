/* Static Linux build: dladdr() for the one image there is.
 *
 * The core maps a static pointer to an image-relative HSD id offset with
 * dladdr() (sysdolphin/baselib/id.c; savestate.c on macOS). A statically
 * linked glibc program has no link map for dladdr() to search, so it finds
 * nothing and the id lookup aborts. Here the program is the only image: an
 * address between its ELF header and its end is in it, and the image base
 * is the header's address, which is what glibc's dladdr() gives for the
 * main program of a dynamically linked build (its first mapped byte).
 *
 * tools/build/build_unix.sh puts this folder on the include path only for
 * its static link (STATIC=1, Linux). */
#ifndef MSL_UNIX_STATIC_DLFCN_H
#define MSL_UNIX_STATIC_DLFCN_H

#include_next <dlfcn.h>

extern const char __ehdr_start[];
extern char _end[];

static inline int msl_static_dladdr(const void* address, Dl_info* info)
{
    const char* p = (const char*) address;
    if (info == NULL || p < __ehdr_start || p >= _end) {
        return 0;
    }
    info->dli_fname = "";
    info->dli_fbase = (void*) __ehdr_start;
    info->dli_sname = NULL;
    info->dli_saddr = NULL;
    return 1;
}

#define dladdr msl_static_dladdr

#endif
