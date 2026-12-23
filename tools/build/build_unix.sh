#!/usr/bin/env bash
# Linux and macOS build of the replay driver, with the Windows build's flags.
#
# tools/build/build_windows.sh is the reference: the same sources, the same
# code generators reading the committed tools/build/ppc_layout.json (no
# PowerPC cross toolchain), the same compile flags, so the drivers compute
# the same bits on every host. What differs is the host's own:
#
#   * no win_shim: the host has sys/mman.h, dlfcn.h and link.h
#   * no core shared library: only the drivers are built
#   * the link is an executable for the host's linker (GNU ld or ld64);
#     on Linux it is static (-static), so it needs no particular glibc, and
#     tools/build/unix_static_shim gives the core the dladdr() a static
#     program lacks
#   * sincosf, which the compiler makes of a sinf and a cosf, is the core's
#     sinf and cosf as on Windows (tools/build/unix_libm.c)
#   * x86-64 gets the two drivers the Windows build makes (replay_drive and
#     replay_drive_fma3); any other processor (arm64) gets replay_drive
#     alone, whose fused operations are the hardware's own fma there, and
#     the trig files lose -ffp-contract=fast (arm64 has fused instructions
#     at the baseline, so the compiler would fuse what the x86-64 baseline
#     build computes in two roundings)
#
# Writes only into the gitignored build/ tree. Run it from anywhere:
#
#   bash tools/build/build_unix.sh
#
# Environment:
#   CC        host compiler (default: cc)
#   PY        Python for the code generators (default: python3)
#   OPT       optimization level for the core (default: -O2)
#   JOBS      parallel compiles (default: 8)
#   STATIC    1 (default on Linux) links the drivers with -static
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CORE="$ROOT/src"
BUILD="$ROOT/build/melee_core"
GEN="$BUILD/native/generated"
OBJ="$BUILD/python/obj"

CC="${CC:-cc}"
PY="${PY:-python3}"
OPT="${OPT:--O2}"
JOBS="${JOBS:-8}"
OS="$(uname -s)"
ARCH="$(uname -m)"
case "$OS" in
  Linux) STATIC="${STATIC:-1}" ;;
  *) STATIC=0 ;;
esac

# The same preprocessor and compile flags as build_windows.sh, less the
# win_shim include path.
CPPFLAGS=(
  -DMSL_REPLAY_ARITHMETIC=1
  -DBUGFIX
  -include "$CORE/platform/compat.h"
  -I"$CORE" -I"$CORE/platform/include" -I"$CORE/melee"
  -I"$CORE/melee/ft/chara" -I"$CORE/sysdolphin" -I"$CORE/Runtime"
  -I"$CORE/extern/dolphin/include"
)
if [ "$STATIC" = 1 ]; then
  # glibc's dladdr() finds nothing in a static program (unix_static_shim)
  CPPFLAGS+=(-I"$ROOT/tools/build/unix_static_shim")
fi
NATIVE_CPPFLAGS=("${CPPFLAGS[@]}" -DMSL_CORE_NATIVE -I"$GEN")
PYTHON_CPPFLAGS=("${NATIVE_CPPFLAGS[@]}" -DMSL_CORE_SHARED -D_GNU_SOURCE)
CFLAGS=("$OPT" -g -std=gnu11 -fgnu89-inline -fno-short-enums
        -fno-aggressive-loop-optimizations -fno-delete-null-pointer-checks
        -fwrapv
        -fno-strict-aliasing -ffp-contract=off -ffunction-sections
        -fdata-sections -w
        -Werror=implicit-function-declaration -Wno-int-conversion
        -Wno-incompatible-pointer-types -fno-pie -fPIC -fvisibility=hidden)
FAST_CFLAGS=(-O2 -ffp-contract=fast -fno-builtin-sinf -fno-builtin-cosf)
X86=0
case "$ARCH" in
  x86_64|amd64) X86=1 ;;
  *)
    # The x86-64 baseline has no fused instruction, so there the fast
    # contraction above fuses nothing; here it would. Explicit fused
    # operations (__builtin_fma(f)) stay fused.
    FAST_CFLAGS+=(-ffp-contract=off)
    # char is signed on x86-64 (and on Apple's arm64); Linux arm64's
    # default is unsigned.
    CFLAGS+=(-fsigned-char)
    ;;
esac
if [ "$OS" = Darwin ]; then
  # every arm64 macOS program is position independent
  CFLAGS=("${CFLAGS[@]/-fno-pie/}")
fi
if "$CC" --version 2>/dev/null | grep -qi clang; then
  # clang knows the GCC-only optimizer switches by name but warns; it has
  # no -fno-aggressive-loop-optimizations equivalent to drop.
  CFLAGS+=(-Wno-unknown-warning-option -Wno-ignored-optimization-argument)
fi

if [ "$OS" = Darwin ]; then
  GC_FLAGS=(-Wl,-dead_strip)
  LINK_TAIL=(-lm)
else
  GC_FLAGS=(-no-pie -Wl,--gc-sections)
  LINK_TAIL=(-lm)
  [ "$STATIC" = 1 ] && GC_FLAGS+=(-static)
fi

mkdir -p "$GEN" "$OBJ" "$BUILD/python"
step() { printf '\n== %s\n' "$*"; }

step "host DWARF types"
"$CC" "${NATIVE_CPPFLAGS[@]}" -g -gdwarf-4 -w -fno-eliminate-unused-debug-types \
  -std=gnu11 -c "$ROOT/tools/build/native_dat_types.c" \
  -o "$GEN/native_dat_types_native.o"

step "generated command accessors and DAT layout"
"$PY" "$ROOT/tools/build/generate_command_accessors.py" \
  --ppc "$ROOT/tools/build/ppc_layout.json" --output "$GEN/msl_command_fields.h"
"$PY" "$ROOT/tools/build/generate_native_dat_layout.py" \
  --ppc "$ROOT/tools/build/ppc_layout.json" --native "$GEN/native_dat_types_native.o" \
  --output "$GEN/native_dat_layout.c"

step "generated match relocation layout"
"$CC" "${NATIVE_CPPFLAGS[@]}" -g -gdwarf-4 -w -fno-eliminate-unused-debug-types \
  -std=gnu11 -c "$ROOT/tools/build/match_reloc_types.c" \
  -o "$GEN/match_reloc_types.o"
"$PY" "$ROOT/tools/build/generate_match_reloc_layout.py" \
  --object "$GEN/match_reloc_types.o" \
  --types "$CORE/runtime/relocation_types.def" \
  --output "$GEN/match_reloc_layout.c"

step "enumerating sources"
mapfile -t SRCS < <(
  cd "$ROOT"
  git ls-files --cached --others --exclude-standard -- src |
    grep '\.c$' | grep -v '^src/runtime/main\.c$'
) 2>/dev/null || {
  # (bash 3 on macOS has no mapfile)
  SRCS=()
  while IFS= read -r line; do SRCS+=("$line"); done < <(
    cd "$ROOT"
    git ls-files --cached --others --exclude-standard -- src |
      grep '\.c$' | grep -v '^src/runtime/main\.c$'
  )
}
SRCS+=("build/melee_core/native/generated/native_dat_layout.c")
SRCS+=("build/melee_core/native/generated/match_reloc_layout.c")
echo "${#SRCS[@]} translation units"

step "compiling ($JOBS jobs, $OPT)"
# (each source handed to its compile as $1, not by xargs -I: macOS's xargs builds an -I command of at most
# 255 bytes and refused this one)
printf '%s\0' "${SRCS[@]}" | xargs -0 -P "$JOBS" -n 1 bash -c '
  rel="$1"; out="'"$OBJ"'/${rel%.c}.o"; mkdir -p "$(dirname "$out")"
  extra=""
  case "$rel" in
    src/MSL/trigf.c|src/runtime/math.c)
      extra="'"${FAST_CFLAGS[*]}"'" ;;
  esac
  "'"$CC"'" '"${PYTHON_CPPFLAGS[*]}"' '"${CFLAGS[*]}"' \
    -I"'"$ROOT"'/$(dirname "$rel")" $extra \
    -c "'"$ROOT"'/$rel" -o "$out" 2>"$out.log" \
    || { echo "FAILED $rel"; head -20 "$out.log"; exit 1; }
' _ || { echo "compile step failed"; exit 1; }

if [ "$X86" = 1 ]; then
  step "fma and fmaf for any processor"
  # The Windows build's own (win_fma.c): the FMA3 instruction where the
  # processor has it, the same bits in software where it does not. Defined
  # ahead of libm's, as on Windows.
  mkdir -p "$OBJ/tools/build"
  "$CC" -O2 -g -std=gnu11 -ffp-contract=off -fno-pie -fPIC -w \
    -c "$ROOT/tools/build/win_fma.c" -o "$OBJ/tools/build/win_fma.o"
fi

step "the C library math the Windows build takes from the core"
# sincosf (Apple: __sincosf_stret) as mingw-w64's: the core's sinf and cosf
# (tools/build/unix_libm.c).
mkdir -p "$OBJ/tools/build"
"$CC" -O1 -g -std=gnu11 -fno-builtin -ffp-contract=off -fPIC -w \
  -c "$ROOT/tools/build/unix_libm.c" -o "$OBJ/tools/build/unix_libm.o"

step "replay driver"
find "$OBJ" -name '*.o' | sort > "$BUILD/python/objects.txt"
# (-ffp-contract=off: nothing on x86-64, where the baseline has no fused
# instruction; on arm64 the compiler would otherwise fuse here too)
"$CC" "${NATIVE_CPPFLAGS[@]}" -O2 -g -std=gnu11 -w -ffp-contract=off \
  -c "$ROOT/tools/replay/replay_drive.c" -o "$BUILD/python/replay_drive.o"

# Link one driver; a reference the linker cannot drop (none is expected on
# ELF, whose --gc-sections drops the unreachable upstream branches) gets the
# Windows build's abort stub.
missing="$BUILD/python/missing.txt"
stub_c="$BUILD/python/unix_stubs.c"
stub_o="$BUILD/python/unix_stubs.o"
: > "$missing"
printf '/* no stubs */\n' > "$stub_c"
"$CC" -O0 -w -c "$stub_c" -o "$stub_o"
link_driver() {  # <output> <objects list> [extra objects...]
  local exe="$1" list="$2"; shift 2
  local attempt
  for attempt in 1 2 3 4 5 6; do
    if "$CC" -g "${GC_FLAGS[@]}" "$BUILD/python/replay_drive.o" $(cat "$list") \
        "$@" "$stub_o" "${LINK_TAIL[@]}" -o "$exe" > "$exe.link.log" 2>&1; then
      echo "linked $(basename "$exe") with $(wc -l < "$missing" | tr -d ' ') stubbed branches"
      return 0
    fi
    # GNU ld: undefined reference to `name'; ld64: "_name", referenced from:
    { grep -o "undefined reference to \`[A-Za-z0-9_]*'" "$exe.link.log" |
        sed "s/.*\`//; s/'//" || true
      grep -o '^ *"_[A-Za-z0-9_]*", referenced from' "$exe.link.log" |
        sed 's/^ *"_//; s/".*//' || true
    } >> "$missing"
    sort -u "$missing" -o "$missing"
    [ -s "$missing" ] || break
    "$PY" "$ROOT/tools/build/generate_win_stubs.py" "$missing" "$stub_c" > /dev/null
    "$CC" -O0 -w -c "$stub_c" -o "$stub_o"
  done
  cat "$exe.link.log"
  return 1
}
link_driver "$BUILD/python/replay_drive" "$BUILD/python/objects.txt"

if [ "$X86" = 1 ]; then
  step "replay driver for processors with FMA3"
  # As build_windows.sh: math.c and trigf.c built for FMA3, only explicit
  # fused operations fused (-ffp-contract=off), the same bits as the
  # baseline driver.
  FMA3="$BUILD/python/fma3"
  mkdir -p "$FMA3"
  for rel in src/MSL/trigf.c src/runtime/math.c; do
    "$CC" "${PYTHON_CPPFLAGS[@]}" "${CFLAGS[@]}" -I"$ROOT/$(dirname "$rel")" \
      "${FAST_CFLAGS[@]}" -ffp-contract=off -mfma \
      -c "$ROOT/$rel" -o "$FMA3/$(basename "${rel%.c}").o"
  done
  grep -v -e '/src/MSL/trigf\.o$' -e '/src/runtime/math\.o$' "$BUILD/python/objects.txt" > "$FMA3/objects.txt"
  link_driver "$BUILD/python/replay_drive_fma3" "$FMA3/objects.txt" "$FMA3/trigf.o" "$FMA3/math.o"
fi

ls -la "$BUILD/python/replay_drive"*
