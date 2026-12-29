; UART transmitter, 8N1, on uio0. Bytes come from the host FIFO.
.equ BAUD 115200
.equ BIT  (CLK + BAUD/2) / BAUD   ; clock cycles per bit, rounded
.pin TX uio0

        set    TX
        drv    TX
        li     r2, BIT
        period r2
        ldi    r3, 1
next:   pull   r0
        ldi    r1, 8
        phase  r3                 ; first deadline is the very next cycle
        clr.s  TX                 ; start bit
bits:   out.s  TX, r0             ; data bits, LSB first
        djnz   r1, bits
        set.s  TX                 ; stop bit
        nop.s                     ; hold it for a full bit
        jmp    next
