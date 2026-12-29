; Square wave on uio0. Each half period is exactly HALF clock cycles.
.equ HALF 25
.pin OUT uio0

        li     r0, HALF
        period r0
        drv    OUT
        start
loop:   set.s  OUT
        clr.s  OUT
        jmp    loop
