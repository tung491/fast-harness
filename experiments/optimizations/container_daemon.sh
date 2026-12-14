#!/bin/sh
# Pure-POSIX/bash single-connection RPC fallback when python3 is absent in a container (e.g. sqlite-with-gcov).
# Line protocol (base64 fields so arbitrary bytes/newlines are safe):
#   Request:  <id> <op> <arg1_b64> [arg2_b64] [arg3_b64]
#   Response: <id> OK <b64>
#             <id> ERR <b64>
RCWD="${1:-/}"
cd "$RCWD" 2>/dev/null || cd /

b64e() { base64 | tr -d '\n'; }
b64d() { printf '%s' "$1" | base64 -d; }

while IFS=' ' read -r id op a1 a2 a3; do
  [ -z "$id" ] && continue
  case "$id" in
    '{"id":'*'"op":"ping"'*)
      pid=$(printf '%s' "$id" | sed 's/.*"id":\([0-9]*\).*/\1/')
      out=$(printf 'shell_fallback' | b64e)
      printf '%s OK %s\n' "${pid:-1}" "$out"
      continue
      ;;
  esac
  case "$op" in
    ping)
      out=$(printf 'shell_fallback' | b64e)
      printf '%s OK %s\n' "$id" "$out"
      ;;
    access)
      p=$(b64d "$a1")
      if [ -r "$p" ]; then
        printf '%s OK \n' "$id"
      else
        err=$(printf 'not readable: %s' "$p" | b64e)
        printf '%s ERR %s\n' "$id" "$err"
      fi
      ;;
    read_file)
      p=$(b64d "$a1")
      if [ -r "$p" ] && [ ! -d "$p" ]; then
        out=$(base64 < "$p" | tr -d '\n')
        printf '%s OK %s\n' "$id" "$out"
      else
        err=$(printf 'cannot read: %s' "$p" | b64e)
        printf '%s ERR %s\n' "$id" "$err"
      fi
      ;;
    write_file)
      p=$(b64d "$a1")
      d=$(dirname "$p")
      mkdir -p "$d" 2>/dev/null
      if printf '%s' "$a2" | base64 -d > "$p" 2>/dev/null; then
        printf '%s OK \n' "$id"
      else
        err=$(printf 'cannot write: %s' "$p" | b64e)
        printf '%s ERR %s\n' "$id" "$err"
      fi
      ;;
    mkdir)
      p=$(b64d "$a1")
      if mkdir -p "$p" 2>/dev/null; then
        printf '%s OK \n' "$id"
      else
        err=$(printf 'cannot mkdir: %s' "$p" | b64e)
        printf '%s ERR %s\n' "$id" "$err"
      fi
      ;;
    warm_search)
      q=$(b64d "$a1")
      sp=$(b64d "$a2")
      [ -z "$sp" ] && sp="$RCWD"
      out=$(grep -rnF -- "$q" "$sp" 2>/dev/null | head -n 50 | b64e)
      printf '%s OK %s\n' "$id" "$out"
      ;;
    bash)
      cmd=$(b64d "$a1")
      cwd=$(b64d "$a2")
      persist="$a3"
      tmp="/tmp/.fh_bout_$$"
      if [ "$persist" = "1" ]; then
        cd "${cwd:-$RCWD}" 2>/dev/null || true
        eval "$cmd" </dev/null > "$tmp" 2>&1
        rc=$?
      else
        ( cd "${cwd:-$RCWD}" 2>/dev/null || true; eval "$cmd" ) </dev/null > "$tmp" 2>&1
        rc=$?
      fi
      out=$(base64 < "$tmp" | tr -d '\n')
      rm -f "$tmp"
      printf '%s BASH %s %s\n' "$id" "$rc" "$out"
      ;;
    shutdown)
      printf '%s OK \n' "$id"
      exit 0
      ;;
    *)
      err=$(printf 'unknown op: %s' "$op" | b64e)
      printf '%s ERR %s\n' "$id" "$err"
      ;;
  esac
done
