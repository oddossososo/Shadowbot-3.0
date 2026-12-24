cmake_minimum_required(VERSION 3.20)
project(Shadowbot VERSION 3.0.0 LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
# UPDATED: Default single-configuration generators to an optimized Release build.
if(NOT CMAKE_CONFIGURATION_TYPES AND NOT CMAKE_BUILD_TYPE)
 set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()
include(FetchContent)
FetchContent_Declare(chess_library GIT_REPOSITORY https://github.com/Disservin/chess-library.git GIT_TAG e6ef6b7a54a38534864f4cdafe8354162cd3e23e)
FetchContent_Declare(fathom GIT_REPOSITORY https://github.com/jdart1/Fathom.git GIT_TAG master GIT_SHALLOW TRUE)
FetchContent_GetProperties(fathom)
if(NOT fathom_POPULATED)
 FetchContent_Populate(fathom)
endif()
add_library(fathom STATIC ${fathom_SOURCE_DIR}/src/tbprobe.c)
target_include_directories(fathom PUBLIC ${fathom_SOURCE_DIR}/src)
if(NOT EMSCRIPTEN)
 find_package(Threads REQUIRED)
 target_link_libraries(fathom PUBLIC Threads::Threads)
endif()
FetchContent_GetProperties(chess_library)
if(NOT chess_library_POPULATED)
 FetchContent_Populate(chess_library)
endif()
add_executable(shadowbot src/main.cpp src/bitboard.cpp src/attacks.cpp src/position.cpp src/movegen.cpp src/nnue.cpp)
# Standalone native bitboard core/perft validation; intentionally independent
# of the legacy chess::Board engine until the Step 1B integration.
add_executable(native_perft_test
    tests/native_perft.cpp
    src/bitboard.cpp
    src/attacks.cpp
    src/position.cpp
    src/movegen.cpp
)
target_include_directories(native_perft_test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/src)
target_compile_options(native_perft_test PRIVATE
    $<$<CXX_COMPILER_ID:GNU,Clang>:-Wall -Wextra -Wpedantic>
    $<$<AND:$<CONFIG:Release>,$<CXX_COMPILER_ID:GNU,Clang>>:-O3 -DNDEBUG>
)
add_test(NAME native_perft COMMAND native_perft_test)
add_executable(nnue_incremental_test tests/nnue_incremental.cpp src/nnue.cpp src/bitboard.cpp src/attacks.cpp src/position.cpp src/movegen.cpp)
target_include_directories(nnue_incremental_test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/src)
target_compile_options(nnue_incremental_test PRIVATE $<$<CXX_COMPILER_ID:GNU,Clang>:-Wall -Wextra -Wpedantic>)
add_test(NAME nnue_incremental COMMAND nnue_incremental_test)
add_executable(nnue3_test tests/nnue3_test.cpp src/nnue3.cpp src/bitboard.cpp src/attacks.cpp src/position.cpp src/movegen.cpp)
target_include_directories(nnue3_test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/src)
target_compile_options(nnue3_test PRIVATE $<$<CXX_COMPILER_ID:GNU,Clang>:-Wall -Wextra -Wpedantic>)
add_test(NAME nnue3 COMMAND nnue3_test)
add_executable(tt_stress_test tests/tt_stress.cpp)
target_include_directories(tt_stress_test PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/src)
if(NOT EMSCRIPTEN)
 target_link_libraries(tt_stress_test PRIVATE Threads::Threads)
endif()
add_test(NAME tt_stress COMMAND tt_stress_test)
target_include_directories(shadowbot PRIVATE ${chess_library_SOURCE_DIR}/include)
target_link_libraries(shadowbot PRIVATE fathom)
# Keep the default binary portable across GitHub-hosted x86_64 and ARM runners.
# ISA-specific kernels must use per-function target attributes and runtime
# dispatch; never compile the whole engine for the build host's CPU.
option(SHADOWBOT_NATIVE_OPTIMIZATIONS "Build for the local CPU (not portable)" OFF)
target_compile_options(shadowbot PRIVATE
    $<$<CXX_COMPILER_ID:GNU,Clang>:-Wall -Wextra -Wpedantic>
    $<$<AND:$<CONFIG:Release>,$<CXX_COMPILER_ID:GNU,Clang>>:-O3 -DNDEBUG -flto>
)
if(SHADOWBOT_NATIVE_OPTIMIZATIONS AND CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(shadowbot PRIVATE $<$<CONFIG:Release>:-march=native -mtune=native>)
endif()
target_link_options(shadowbot PRIVATE
    $<$<AND:$<CONFIG:Release>,$<CXX_COMPILER_ID:GNU,Clang>>:-flto>
)
enable_testing()
set(SHADOWBOT_BOOK_PATH "${CMAKE_CURRENT_SOURCE_DIR}/book.bin")
if(NOT EMSCRIPTEN AND NOT EXISTS "${SHADOWBOT_BOOK_PATH}")
    file(DOWNLOAD
        "https://raw.githubusercontent.com/michaeldv/donna_opening_books/master/gm2001.bin"
        "${SHADOWBOT_BOOK_PATH}"
        STATUS SHADOWBOT_BOOK_DOWNLOAD_STATUS
        TLS_VERIFY ON
    )
    list(GET SHADOWBOT_BOOK_DOWNLOAD_STATUS 0 SHADOWBOT_BOOK_DOWNLOAD_CODE)
    if(NOT SHADOWBOT_BOOK_DOWNLOAD_CODE EQUAL 0)
        message(WARNING "Could not download default Polyglot book: ${SHADOWBOT_BOOK_DOWNLOAD_STATUS}")
    endif()
endif()
if(EMSCRIPTEN)
    target_compile_definitions(shadowbot PRIVATE SHADOWBOT_DEFAULT_BOOK_PATH="")
    # Enable WebAssembly SIMD in supported browsers to accelerate the browser build.
    target_compile_options(shadowbot PRIVATE -msimd128)
    target_link_options(shadowbot PRIVATE
        "-msimd128"
        "-sALLOW_MEMORY_GROWTH=1"
        "-sENVIRONMENT=worker"
        "-sEXIT_RUNTIME=1"
        "-sSTACK_SIZE=8388608"
    )
    set_target_properties(shadowbot PROPERTIES SUFFIX ".js")
else()
    target_compile_definitions(shadowbot PRIVATE SHADOWBOT_DEFAULT_BOOK_PATH="${SHADOWBOT_BOOK_PATH}")
endif()

# Standalone, dependency-free Shadowbot 4 target.
add_subdirectory(shadowbot4)
