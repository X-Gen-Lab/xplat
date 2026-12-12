/* The vector table also supports applications that do not select USART2.
 * Drivers that enable the line provide a strong handler. */
void __attribute__((weak)) USART2_IRQHandler(void) {
    for (;;) {
    }
}
