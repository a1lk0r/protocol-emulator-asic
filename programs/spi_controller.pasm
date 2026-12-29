; SPI controller, modes 0-3, on the Pmod SPI pins.
; Host FIFO in: a length n (1-255), then n bytes to send. CS stays low for all of them.
; Host FIFO out: the n bytes received. If the host is slow, SCK simply pauses.
.equ MODE 0                       ; bit 1 is CPOL, bit 0 is CPHA
.equ LSB  0                       ; 1 sends the least significant bit first
.equ HALF 25                      ; clock cycles per half SCK period; at least 3
.equ CPOL MODE / 2
.equ CPHA MODE % 2
.pin CS   uio0
.pin MOSI uio1
.pin MISO uio2
.pin SCK  uio3

        pins   0, 0b1011, CPOL*8 + 1  ; CS high, MOSI low, SCK idle
        drv    CS, MOSI, SCK
        li     r0, HALF
        period r0
xfer:   pull   r3
        clr    CS
byte:
.if LSB
        pull   r0
.else
        pull   r0, hi
.endif
        ldi    r1, 8
.if CPHA
        start                     ; first edge half a period from here
bit:    pins.s 0, 8, 8 - CPOL*8   ; leading edge
.if LSB
        out    MOSI, r0
.else
        out    MOSI, r0, msb
.endif
        pins.s 0, 8, CPOL*8       ; trailing edge
.if LSB
        in     r2, MISO           ; sees the pin as it was just before the edge
.else
        in     r2, MISO, msb
.endif
.else
.if LSB
        out    MOSI, r0
.else
        out    MOSI, r0, msb
.endif
        start                     ; first edge half a period from here
bit:    pins.s 0, 8, 8 - CPOL*8   ; leading edge
.if LSB
        in     r2, MISO           ; sees the pin as it was just before the edge
.else
        in     r2, MISO, msb
.endif
        pins.s 0, 8, CPOL*8       ; trailing edge
.if LSB
        out    MOSI, r0
.else
        out    MOSI, r0, msb
.endif
.endif
        djnz   r1, bit
.if LSB
        push   r2, hi
.else
        push   r2
.endif
        djnz   r3, byte
        start
        set.s  CS                 ; hold CS for half a period
        nop.s                     ; and keep it high for at least as long
        jmp    xfer
