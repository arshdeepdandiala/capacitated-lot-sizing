cmake_minimum_required(VERSION 3.25)
project(lsengine VERSION 2.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

option(LSE_BUILD_TESTS "Build the GoogleTest suite" ON)
option(LSE_BUILD_BENCHMARKS "Build the Google Benchmark micro-benchmarks" OFF)
option(LSE_SANITIZE "Build with AddressSanitizer and UndefinedBehaviorSanitizer" OFF)
option(LSE_WARNINGS_AS_ERRORS "Treat compiler warnings as errors" OFF)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

include(FetchContent)
FetchContent_Declare(
  nlohmann_json
  URL https://github.com/nlohmann/json/releases/download/v3.11.3/json.tar.xz
  URL_HASH SHA256=d6c65aca6b1ed68e7a182f4757257b107ae403032760ed6ef121c9d55e81757d
  DOWNLOAD_EXTRACT_TIMESTAMP TRUE
  SYSTEM)
FetchContent_MakeAvailable(nlohmann_json)

# Warnings and sanitizers for this project's targets only.
add_library(lse_options INTERFACE)
target_compile_options(lse_options INTERFACE -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wsign-conversion
                                             -Wnon-virtual-dtor -Wold-style-cast -Woverloaded-virtual)
if(LSE_WARNINGS_AS_ERRORS)
  target_compile_options(lse_options INTERFACE -Werror)
endif()
if(LSE_SANITIZE)
  target_compile_options(lse_options INTERFACE -fsanitize=address,undefined -fno-omit-frame-pointer
                                               -fno-sanitize-recover=all)
  target_link_options(lse_options INTERFACE -fsanitize=address,undefined)
endif()

add_library(lsengine_lib src/instance.cpp src/evaluate.cpp src/state.cpp src/search.cpp)
target_include_directories(lsengine_lib PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)
target_link_libraries(lsengine_lib PUBLIC nlohmann_json::nlohmann_json PRIVATE lse_options)

add_executable(lsengine apps/lsengine_cli.cpp)
target_link_libraries(lsengine PRIVATE lsengine_lib lse_options)

if(LSE_BUILD_TESTS)
  enable_testing()
  FetchContent_Declare(
    googletest
    GIT_REPOSITORY https://github.com/google/googletest.git
    GIT_TAG v1.15.2
    GIT_SHALLOW TRUE
    SYSTEM)
  set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
  set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)
  FetchContent_MakeAvailable(googletest)
  add_subdirectory(tests)
endif()

if(LSE_BUILD_BENCHMARKS)
  FetchContent_Declare(
    benchmark
    GIT_REPOSITORY https://github.com/google/benchmark.git
    GIT_TAG v1.9.1
    GIT_SHALLOW TRUE
    SYSTEM)
  set(BENCHMARK_ENABLE_TESTING OFF CACHE BOOL "" FORCE)
  set(BENCHMARK_ENABLE_GTEST_TESTS OFF CACHE BOOL "" FORCE)
  set(BENCHMARK_ENABLE_INSTALL OFF CACHE BOOL "" FORCE)
  FetchContent_MakeAvailable(benchmark)
  add_executable(lsengine_bench bench/bench_moves.cpp)
  target_link_libraries(lsengine_bench PRIVATE lsengine_lib lse_options benchmark::benchmark)
  target_compile_definitions(lsengine_bench PRIVATE LSE_INSTANCE_DIR="${CMAKE_CURRENT_SOURCE_DIR}/instances")
endif()
