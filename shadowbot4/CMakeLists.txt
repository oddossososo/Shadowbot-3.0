cmake_minimum_required(VERSION 3.20)
project(Shadowbot4 VERSION 4.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
  message(FATAL_ERROR "Shadowbot 4.0 requires a 64-bit x86_64 toolchain")
endif()
if(NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64)$")
  message(FATAL_ERROR "Shadowbot 4.0 supports x86_64 only; got ${CMAKE_SYSTEM_PROCESSOR}")
endif()

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

# Static MSVC runtime (/MT) or fully static MinGW runtime for portable Windows builds.
if(MSVC)
  set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()

find_package(Threads REQUIRED)

# Detect and prepare the optional embedded network before creating targets.
# GNU/Clang assemblers support .incbin on Linux and MinGW.
set(SHADOWBOT4_NNUE_ARTIFACT "${CMAKE_CURRENT_SOURCE_DIR}/../training/artifacts/shadowbot4-sbnnue3.nnue")
set(SHADOWBOT4_EMBEDDED_SOURCE "")
if(EXISTS "${SHADOWBOT4_NNUE_ARTIFACT}")
  enable_language(ASM)
  file(TO_CMAKE_PATH "${SHADOWBOT4_NNUE_ARTIFACT}" SHADOWBOT4_NNUE_ARTIFACT_ASM)
  file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/embedded_nnue3.S"
    ".section .rodata\n.balign 16\n.global shadowbot4_nnue3_start\n.global shadowbot4_nnue3_end\nshadowbot4_nnue3_start:\n.incbin \"${SHADOWBOT4_NNUE_ARTIFACT_ASM}\"\nshadowbot4_nnue3_end:\n")
  set(SHADOWBOT4_EMBEDDED_SOURCE "${CMAKE_CURRENT_BINARY_DIR}/embedded_nnue3.S")
  message(STATUS "Embedding promoted SNN3 network: ${SHADOWBOT4_NNUE_ARTIFACT}")
else()
  message(STATUS "No promoted SNN3 artifact found; using handcrafted evaluation fallback")
endif()

add_library(shadowbot4_core
  bitboard.cpp attacks.cpp position.cpp movegen.cpp nnue3.cpp engine.cpp
  ${SHADOWBOT4_EMBEDDED_SOURCE}
)
target_include_directories(shadowbot4_core PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
if(SHADOWBOT4_EMBEDDED_SOURCE)
  target_compile_definitions(shadowbot4_core PUBLIC SHADOWBOT_HAS_EMBEDDED_NNUE3=1)
endif()
target_compile_options(shadowbot4_core PRIVATE
  $<$<CXX_COMPILER_ID:GNU,Clang>:-Wall -Wextra -Wpedantic>
  $<$<AND:$<CONFIG:Release>,$<CXX_COMPILER_ID:GNU,Clang>>:-O3 -DNDEBUG>
)

add_executable(shadowbot4 main.cpp)
target_link_libraries(shadowbot4 PRIVATE shadowbot4_core Threads::Threads)
target_compile_options(shadowbot4 PRIVATE
  $<$<CXX_COMPILER_ID:GNU,Clang>:-Wall -Wextra -Wpedantic>
  $<$<AND:$<CONFIG:Release>,$<CXX_COMPILER_ID:GNU,Clang>>:-O3 -DNDEBUG>
)

if(WIN32)
  set_target_properties(shadowbot4 PROPERTIES OUTPUT_NAME "shadowbot4-win64")
  if(MINGW OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
    target_link_options(shadowbot4 PRIVATE -static -static-libgcc -static-libstdc++)
  endif()
endif()

enable_testing()
add_executable(shadowbot4_perft_test perft_test.cpp)
target_link_libraries(shadowbot4_perft_test PRIVATE shadowbot4_core)
add_test(NAME shadowbot4_startpos_perft5 COMMAND shadowbot4_perft_test)

add_executable(shadowbot4_mate_safety_test mate_safety_test.cpp)
target_link_libraries(shadowbot4_mate_safety_test PRIVATE shadowbot4_core)
add_test(NAME shadowbot4_mate_safety COMMAND shadowbot4_mate_safety_test)

add_executable(shadowbot4_nnue3_test nnue3_test.cpp)
target_link_libraries(shadowbot4_nnue3_test PRIVATE shadowbot4_core)
add_test(NAME shadowbot4_nnue3_incremental COMMAND shadowbot4_nnue3_test)

add_executable(shadowbot4_uci_legality_test uci_legality_test.cpp)
target_link_libraries(shadowbot4_uci_legality_test PRIVATE shadowbot4_core)
add_test(NAME shadowbot4_uci_root_legality COMMAND shadowbot4_uci_legality_test)

# Prevent a pathological search regression from hanging CI indefinitely.
set_tests_properties(
  shadowbot4_startpos_perft5
  shadowbot4_mate_safety
  shadowbot4_nnue3_incremental
  shadowbot4_uci_root_legality
  PROPERTIES TIMEOUT 240
)
