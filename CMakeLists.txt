cmake_minimum_required(VERSION 3.20)
project(Shadowbot VERSION 3.0.0 LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
include(FetchContent)
FetchContent_Declare(chess_library GIT_REPOSITORY https://github.com/Disservin/chess-library.git GIT_TAG e6ef6b7a54a38534864f4cdafe8354162cd3e23e)
FetchContent_GetProperties(chess_library)
if(NOT chess_library_POPULATED)
 FetchContent_Populate(chess_library)
endif()
add_executable(shadowbot src/main.cpp)
target_include_directories(shadowbot PRIVATE ${chess_library_SOURCE_DIR}/include)
target_compile_options(shadowbot PRIVATE
    $<$<CXX_COMPILER_ID:GNU,Clang>:-Wall -Wextra -Wpedantic -O3 -march=native -flto>
)
target_link_options(shadowbot PRIVATE $<$<CXX_COMPILER_ID:GNU,Clang>:-flto>)
enable_testing()
set(SHADOWBOT_BOOK_PATH "${CMAKE_CURRENT_SOURCE_DIR}/book.bin")
if(NOT EXISTS "${SHADOWBOT_BOOK_PATH}")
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
target_compile_definitions(shadowbot PRIVATE SHADOWBOT_DEFAULT_BOOK_PATH="${SHADOWBOT_BOOK_PATH}")
