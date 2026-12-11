set(sdk_dir "${CMAKE_CURRENT_LIST_DIR}/../../../../sdk")
idf_component_register(SRCS "${sdk_dir}/src/xplat_link.c"
                       INCLUDE_DIRS "${sdk_dir}/include")
