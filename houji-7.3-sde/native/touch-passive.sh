#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Optional, one-shot readiness summary for houji-tcm (0079 + 0091).
# No event, raw or recovery access. A registered input class device or
# native report does not establish that Linux received usable contacts.
(
    sys=/sys
    bound=unknown input=unknown
    driver=$sys/bus/spi/drivers/houji-tcm
    if [ -d "$driver" ] && [ -r "$driver" ] && [ -x "$driver" ]; then
        bound=no
        for dev in "$driver"/spi[0-9]*.[0-9]*; do
            [ -L "$dev" ] || continue
            case ${dev##*/spi} in *[!0-9.]*|*.*.*) continue ;; esac
            if [ -d "$dev" ]; then bound=yes; break; fi
            bound=unknown
        done
    fi

    class=$sys/class/input
    if [ -d "$class" ] && [ -r "$class" ] && [ -x "$class" ]; then
        input=no
        for dev in "$class"/input[0-9]*; do
            case ${dev##*/input} in *[!0-9]*) continue ;; esac
            if [ -f "$dev/name" ] && [ ! -L "$dev/name" ] && [ -r "$dev/name" ] &&
               IFS= read -r name <"$dev/name" && [ -n "$name" ]; then
                if [ "$name" = "Xiaomi 14 Synaptics Touchscreen" ]; then
                    input=yes
                    break
                fi
            else
                input=unknown
            fi
        done
    fi

    # Only inspect the transport prefix. native_11 includes parse errors.
    # Manual recovery is also possible, so recoveries is not an error flag.
    f=$sys/kernel/debug/houji-touch/counters
    flags='c0=unknown native_11=unknown errors=unknown'
    if [ -f "$f" ] && [ ! -L "$f" ] && [ -r "$f" ] &&
       got=$(LC_ALL=C awk '
        # Split u64 packet totals into decimal halves for exact validation
        # even with BusyBox awk floating-point numbers.
        function packets(field, key,   s) {
            if (index(field, key "=") != 1) exit 1
            s=substr(field, length(key)+2)
            if (s !~ /^(0|[1-9][0-9]*)$/ || length(s)>20 ||
                (length(s)==20 && "v" s > "v18446744073709551615")) exit 1
            return substr("00000000000000000000",1,20-length(s)) s
        }
        function lo(n) { return substr(n,11)+0 }
        function hi(n) { return substr(n,1,10)+0 }
        function flag(n) { return n+0 ? "yes" : "no" }
        {
            if (NR!=1 || NF!=14) exit 1
            irq=packets($1,"irq")
            c=packets($2,"c0")
            full=packets($3,"c0_1564")
            n=packets($4,"native_11")
            other=packets($5,"other")
            msg=packets($6,"message_errors")
            err=packets($7,"parse_errors")
            low=lo(c)+lo(n)+lo(other)+lo(msg)
            high=hi(c)+hi(n)+hi(other)+hi(msg)+int(low/1e10)
            if (irq+0==0 || ("v" full > "v" c) || ("v" err > "v" n) ||
                hi(irq)!=high || lo(irq)!=low%1e10) exit 1
            print "c0=" flag(c), "native_11=" flag(n), "errors=" flag(msg+err)
        }' "$f") && [ -n "$got" ]; then
        flags=$got
    fi
    printf 'HOUJI-TOUCH: passive bound=%s input=%s %s\n' "$bound" "$input" "$flags"
) 2>/dev/null
