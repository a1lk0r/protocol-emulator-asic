; UART receiver on ui3: 8 data bits, optional parity, 1 stop bit.
; Host FIFO out: each good byte. With STATUS = 1, every frame gives two bytes,
; the data and a status: bit 0 framing error, bit 1 parity error.
.equ BAUD   115200
.equ PARITY 0                     ; 0 none, 1 odd, 2 even
.equ STATUS 0
.equ BIT    (CLK + BAUD/2) / BAUD ; clock cycles per bit; at least 20
.pin RX ui3

        li     r2, BIT
        period r2
        li     r3, BIT/2 - 1      ; from the start edge to the middle of the bit
resync: wait   RX, 1              ; the line must be idle first
idle:   wait   RX, 0              ; start bit; a level, so a late return cannot miss it
        phase  r3
        ldi    r0, 0
        ldi    r1, 8
.if PARITY
        addi   r1, 1              ; shift the parity bit in as well
.endif
        tst.s  RX, 0              ; still low in the middle?
        jnf    idle               ; no, it was a glitch
bits:   in.s   r0, RX
        djnz   r1, bits           ; leaves r1 = 0, no errors so far
        tst.s  RX, 1              ; stop bit
        jf     stopok
        ldi    r1, 1
stopok:
.if PARITY
        par    r0                 ; over data and parity bit together
        shl    r0, r0             ; drop the parity bit
.if PARITY % 2
        jf     parok              ; odd parity: an odd count is right
.else
        jnf    parok
.endif
        addi   r1, 2
parok:
.endif
.if STATUS
        push   r0, hi
        push   r1
        cmpi   r1, 0
        jf     idle
        jmp    resync
.else
        cmpi   r1, 0
        jnf    resync
        push   r0, hi
        jmp    idle
.endif
