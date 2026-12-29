; I2C controller (single master) with clock stretching and repeated start.
; Both lines are open drain and need pull-up resistors: the program only ever
; drives them low or releases them.
;
; Host FIFO in, one command at a time:
;   0        STOP
;   1        START, or repeated START if the bus is in use
;   2, byte  transfer 9 bits: the byte, then drive the ACK bit low (reading, more to come)
;   3, byte  transfer 9 bits: the byte, then release the ACK bit (writing, or the last read)
; Host FIFO out, after each transfer: the byte seen on the bus, then the ACK bit (0 = ACK).
; To read, send the byte 0xFF. When writing, a returned byte that differs from the one
; sent means that another device was driving the bus.
; SCL is held low between transfers for as long as the host takes.
.equ RATE 400000
.equ T    CLK / RATE              ; clock cycles per SCL period
.equ LOW  (T*11 + 19) / 20        ; the I2C specification wants SCL low for longer than high
.equ HIGH T - LOW - 5             ; the program adds 1 cycle to the low and 4 to the high time
.pin SCL uio2
.pin SDA uio3

        li     r0, LOW
        period r0                 ; 'start' times a low phase
        li     r3, HIGH           ; 'phase r3' times a high phase
next:   pull   r1
        cmpi   r1, 0
        jf     stop
        cmpi   r1, 1
        jf     begin

        ; ---- 9 bits out and in at the same time; SCL is low here ----
        pull   r0, hi
        ldi    r2, 0x80
        cmpi   r1, 3
        jnf    ack
        or     r0, r2             ; ninth bit: 1 releases SDA
ack:    ldi    r1, 9
        start
bit:    out    SDA, r0, msb, od
        rel.s  SCL
        wait   SCL, 1             ; the target may stretch the clock
        phase  r3
        in     r2, SDA, msb
        drv.s  SCL
        start
        wait   SCL, 0             ; change SDA only after SCL has really fallen
        djnz   r1, bit
        shr    r0, r2
        push   r0
        ldi    r0, 1
        and    r2, r0
        push   r2
        jmp    next

begin:  rel    SDA
        start
        rel.s  SCL
        wait   SCL, 1
        start                     ; bus free time, or setup time of a repeated START
        drv.s  SDA
        phase  r3
        drv.s  SCL
        jmp    next

stop:   drv    SDA
        start
        rel.s  SCL
        wait   SCL, 1
        phase  r3
        rel.s  SDA
        jmp    next
