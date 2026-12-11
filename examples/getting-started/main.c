#include <stdio.h>

int main(void)
{
    return puts("xplat host ready") < 0 ? 1 : 0;
}
