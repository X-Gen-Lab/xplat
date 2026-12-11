get_filename_component(platform "${CMAKE_CURRENT_LIST_DIR}/../../../../../../platform" ABSOLUTE)
set(link "${platform}/components/adapters/link-v1")
set(crc "${platform}/components/foundation.crc16")
idf_component_register(SRCS "${link}/src/xplat_link.c"
                       INCLUDE_DIRS "${link}/include"
                       PRIV_INCLUDE_DIRS "${crc}/include")
