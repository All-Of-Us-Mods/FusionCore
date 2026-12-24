// Entry for hooks on functions that return a large struct: saves x8 and this call's return address, then goes on to the hook.
#ifdef __APPLE__
#define SYM(n) _##n
#define PAGE(s) SYM(s)@PAGE
#define PAGEOFF(s) SYM(s)@PAGEOFF
.section __TEXT,__text,regular,pure_instructions
#else
#define SYM(n) n
#define PAGE(s) s
#define PAGEOFF(s) :lo12:s
.text
#endif

.globl SYM(fusion_bridge_thunks)
.p2align 3
SYM(fusion_bridge_thunks):
.set i, 0
.rept 2048
    movz x17, #i
    b bridge_common
.set i, i + 1
.endr

.p2align 2
bridge_common:
    sub sp, sp, #224
    stp x0, x1, [sp]
    stp x2, x3, [sp, #16]
    stp x4, x5, [sp, #32]
    stp x6, x7, [sp, #48]
    stp x8, x17, [sp, #64]
    stp x29, x30, [sp, #80]
    add x29, sp, #80
    stp q0, q1, [sp, #96]
    stp q2, q3, [sp, #128]
    stp q4, q5, [sp, #160]
    stp q6, q7, [sp, #192]
    mov x0, x8
    mov x1, x30
    add x2, sp, #224
    bl SYM(fusion_bridge_enter)
    ldp q0, q1, [sp, #96]
    ldp q2, q3, [sp, #128]
    ldp q4, q5, [sp, #160]
    ldp q6, q7, [sp, #192]
    ldp x0, x1, [sp]
    ldp x2, x3, [sp, #16]
    ldp x4, x5, [sp, #32]
    ldp x6, x7, [sp, #48]
    ldp x8, x17, [sp, #64]
    ldr x29, [sp, #80]
    add sp, sp, #224
    adrp x16, PAGE(fusion_bridge_detours)
    add x16, x16, PAGEOFF(fusion_bridge_detours)
    ldr x16, [x16, x17, lsl #3]
    adr x30, bridge_return
    br x16

.p2align 2
bridge_return:
    stp x0, x1, [sp, #-16]!
    bl SYM(fusion_bridge_leave)
    mov x30, x0
    ldp x0, x1, [sp], #16
    ret
