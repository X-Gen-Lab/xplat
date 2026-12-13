cmake_minimum_required(VERSION 3.20)
project(cube_consumer LANGUAGES C ASM)

# The project owns initialization, SDK selection, linker script, interrupt handlers and image layout.
add_executable(app.elf
    main.c
    "${STM32CUBE_ROOT}/device/Source/Templates/gcc/startup_stm32g474xx.s"
    "${STM32CUBE_ROOT}/device/Source/Templates/system_stm32g4xx.c"
    "${STM32CUBE_ROOT}/hal/Src/stm32g4xx_hal.c")
target_compile_definitions(app.elf PRIVATE USE_HAL_DRIVER STM32G474xx)
target_include_directories(app.elf PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}"
    "${STM32CUBE_ROOT}/device/Include"
    "${STM32CUBE_ROOT}/core/CMSIS/Core/Include"
    "${STM32CUBE_ROOT}/hal/Inc")
set(mcu -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard)
target_compile_options(app.elf PRIVATE ${mcu} -Os -ffunction-sections -fdata-sections)
target_link_options(app.elf PRIVATE ${mcu} -nostdlib -Wl,--gc-sections,-Map=link.map
    "-T${CMAKE_CURRENT_SOURCE_DIR}/app.ld")
set_property(TARGET app.elf APPEND PROPERTY LINK_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/app.ld")

add_subdirectory("${XPLAT_EXPORT}" xplat)
target_link_libraries(app.elf PRIVATE xplat_components c gcc)
