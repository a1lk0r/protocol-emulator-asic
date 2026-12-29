; SWD host (debug probe side) for ARM debug ports. SWDIO needs a pull-up resistor.
;
; Host FIFO in, one command at a time:
;   1-127, then that many bytes    send raw bits, LSB first (line reset, JTAG-to-SWD switch)
;   an SWD request byte (128-255)  run one whole transaction; for a write, the four
;                                  data bytes follow, least significant byte first
; Host FIFO out, for each transaction:
;   the ACK: 1 OK, 2 WAIT, 4 FAULT, 7 nobody answered
;   after a read with OK: four data bytes, then 0, or 1 if the parity was wrong
; After any ACK but OK, the data of a write is thrown away, so the host can simply retry.
; Every transaction ends with 8 idle clocks, so the clock may stop between commands.
; Overrun detection (ORUNDETECT) is not supported.
.equ HALF 25                      ; clock cycles per half SWCLK period; at least 3
.pin SWCLK uio4
.pin SWDIO uio5

        set    SWCLK
        set    SWDIO
        drv    SWCLK, SWDIO
        li     r0, HALF
        period r0
next:   pull   r0
        ldi    r1, 0x80
        and    r1, r0
        cmpi   r1, 0
        jf     raw

        ; ---- request, turnaround, ACK ----
        mov    r2, r0
        ldi    r1, 8
        call   send
        ldi    r0, 0
        ldi    r1, 4              ; the turnaround clock and three ACK bits
        call   recv
        ldi    r1, 13             ; move the ACK down to bits 2:0
down:   shr    r0, r0
        djnz   r1, down
        cmpi   r0, 1              ; F = OK, and stays so until the jump below
        push   r0
        ldi    r1, 4
        and    r1, r2             ; not 0 for a read
        jnf    failed
        cmpi   r1, 0
        jf     write

        ; ---- read: 32 data bits, parity, turnaround ----
        ldi    r2, 0
        ldi    r3, 2
rword:  ldi    r1, 16
        call   recv
        xor    r2, r0
        push   r0
        push   r0, hi
        djnz   r3, rword
        ldi    r0, 0
        ldi    r1, 2
        call   recv
        shl    r0, r0             ; drop the turnaround bit, keep the parity bit
        xor    r2, r0
        par    r2
        getf   r2
        ldi    r0, 0
        ldi    r1, 8
        call   send               ; idle clocks first: the push may wait for the host
        push   r2
        jmp    next

        ; ---- write: turnaround, 32 data bits, parity ----
write:  ldi    r1, 1
        call   recv
        ldi    r2, 0
        ldi    r3, 2
wword:  pull   r0
        pull   r1, hi
        or     r0, r1
        xor    r2, r0
        ldi    r1, 16
        call   send
        djnz   r3, wword
        par    r2
        getf   r0
        ldi    r1, 1
        call   send
idle:   ldi    r0, 0
        ldi    r1, 8
        call   send
        jmp    next

        ; ---- no OK: turnaround, then drop the data of a write ----
failed: cmpi   r1, 0
        ldi    r1, 1
        call   recv
        ldi    r0, 0
        ldi    r1, 8
        call   send               ; idle clocks first: the pull may wait for the host
        jnf    next
        ldi    r1, 4
drop:   pull   r0
        djnz   r1, drop
        jmp    next

raw:    mov    r3, r0
rbyte:  pull   r0
        ldi    r1, 8
        call   send
        djnz   r3, rbyte
        jmp    next

        ; ---- send r1 bits from r0; the target samples on the rising edge ----
send:   start
sbit:   clr.s  SWCLK
        out    SWDIO, r0
        drv    SWDIO
        set.s  SWCLK
        djnz   r1, sbit
        ret

        ; ---- receive r1 bits into r0; the target changes SWDIO after the rising edge ----
recv:   start
rbit:   clr.s  SWCLK
        rel    SWDIO
        set.s  SWCLK
        in     r0, SWDIO          ; sees the pin as it was just before the edge
        djnz   r1, rbit
        ret
