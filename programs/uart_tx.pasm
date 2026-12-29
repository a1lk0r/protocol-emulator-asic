; UART transmitter on uio0: 8 data bits, optional parity, 1 stop bit.
; Host FIFO in: bytes to send.
.equ BAUD   115200
.equ PARITY 0                     ; 0 none, 1 odd, 2 even
.equ BIT    (CLK + BAUD/2) / BAUD ; clock cycles per bit, rounded; at least 3
.pin TX uio0

        set    TX
        drv    TX
        li     r2, BIT
        period r2
        ldi    r3, 1
next:   pull   r0
        ldi    r1, 8
.if PARITY
        par    r0
        getf   r2
.if PARITY % 2
        xor    r2, r3
.endif
.endif
        phase  r3                 ; first deadline is the very next cycle
        clr.s  TX                 ; start bit
bits:   out.s  TX, r0             ; data bits, LSB first
        djnz   r1, bits
.if PARITY
        out.s  TX, r2
.endif
        set.s  TX                 ; stop bit
        nop.s                     ; hold it for a full bit
        jmp    next
