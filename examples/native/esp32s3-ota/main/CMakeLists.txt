set(ota "${CMAKE_CURRENT_LIST_DIR}/../../../../platform/providers/native/esp-idf/ota")
idf_component_register(SRCS "main.c" "${ota}/src/ota.c"
                       INCLUDE_DIRS "." "${ota}/include"
                       PRIV_REQUIRES app_update mbedtls)
if(NOT CMAKE_BUILD_EARLY_EXPANSION)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE "XPLAT_STAGE_${XPLAT_STAGE}=1")
    if(XPLAT_STAGE STREQUAL "base")
        target_add_binary_data(${COMPONENT_LIB} "${XPLAT_OTHER}" BINARY RENAME_TO other_sector)
    endif()
    if(NOT XPLAT_STAGE STREQUAL "reject")
        target_add_binary_data(${COMPONENT_LIB} "${XPLAT_CANDIDATE}" BINARY RENAME_TO next_image)
    endif()
endif()
