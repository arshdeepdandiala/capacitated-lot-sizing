include(GoogleTest)

add_executable(lsengine_tests test_instance.cpp test_decoder.cpp test_state.cpp test_evaluate.cpp test_search.cpp)
target_link_libraries(lsengine_tests PRIVATE lsengine_lib lse_options GTest::gtest_main)
target_compile_definitions(lsengine_tests PRIVATE LSE_INSTANCE_DIR="${PROJECT_SOURCE_DIR}/instances"
                                                  LSE_TEST_DATA_DIR="${CMAKE_CURRENT_SOURCE_DIR}/data")
gtest_discover_tests(lsengine_tests)

# Own binary: it replaces the global operator new to count heap allocations.
add_executable(lsengine_alloc_tests test_no_allocation.cpp)
target_link_libraries(lsengine_alloc_tests PRIVATE lsengine_lib lse_options GTest::gtest_main)
target_compile_definitions(lsengine_alloc_tests PRIVATE LSE_INSTANCE_DIR="${PROJECT_SOURCE_DIR}/instances")
gtest_discover_tests(lsengine_alloc_tests)
