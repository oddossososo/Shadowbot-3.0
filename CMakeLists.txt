cmake_minimum_required(VERSION 3.20)
project(Marlin VERSION 2.0.0 LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
include(FetchContent)
FetchContent_Declare(chess_library GIT_REPOSITORY https://github.com/Disservin/chess-library.git GIT_TAG e6ef6b7a54a38534864f4cdafe8354162cd3e23e)
FetchContent_GetProperties(chess_library)
if(NOT chess_library_POPULATED)
 FetchContent_Populate(chess_library)
endif()
add_executable(marlin src/main.cpp)
target_include_directories(marlin PRIVATE ${chess_library_SOURCE_DIR}/include)
target_compile_options(marlin PRIVATE
    $<$<CXX_COMPILER_ID:GNU,Clang>:-Wall -Wextra -Wpedantic -O3 -march=native -flto>
)
target_link_options(marlin PRIVATE $<$<CXX_COMPILER_ID:GNU,Clang>:-flto>)
enable_testing()
set(MARLIN_BOOK_PATH "${CMAKE_CURRENT_SOURCE_DIR}/book.bin")
if(NOT EXISTS "${MARLIN_BOOK_PATH}")
    file(DOWNLOAD
        "https://raw.githubusercontent.com/michaeldv/donna_opening_books/master/gm2001.bin"
        "${MARLIN_BOOK_PATH}"
        STATUS MARLIN_BOOK_DOWNLOAD_STATUS
        TLS_VERIFY ON
    )
    list(GET MARLIN_BOOK_DOWNLOAD_STATUS 0 MARLIN_BOOK_DOWNLOAD_CODE)
    if(NOT MARLIN_BOOK_DOWNLOAD_CODE EQUAL 0)
        message(WARNING "Could not download default Polyglot book: ${MARLIN_BOOK_DOWNLOAD_STATUS}")
    endif()
endif()
target_compile_definitions(marlin PRIVATE MARLIN_DEFAULT_BOOK_PATH="${MARLIN_BOOK_PATH}")
