# WaterRace Linux port, P0: compile and link the retail English game against Pomme.
# Source list, exclusions and -fpermissive files come from port/*.txt (see port/check-compile.sh).
cmake_minimum_required(VERSION 3.22)
project(WaterRace CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Debug CACHE STRING "Debug, Release, RelWithDebInfo or MinSizeRel" FORCE)
endif()
option(SANITIZE "Build the game, Pomme and the tests with ASan and UBSan; any report is fatal" OFF)
if(SANITIZE)
  add_compile_options(-fsanitize=address,undefined -fno-sanitize-recover=all)
  add_link_options(-fsanitize=address,undefined)
endif()
option(WATERRACE_TESTING "Build the test driver into the game: WaterRace --test-script FILE" OFF)
find_package(SDL3 CONFIG REQUIRED)
find_package(OpenGL REQUIRED)

# Pomme: Mac API layer. Sound mixer, video and QD3D stay off, as in PORTING.md §5.5.
set(POMME_NO_SOUND_MIXER ON CACHE BOOL "")
set(POMME_NO_VIDEO ON CACHE BOOL "")
set(POMME_NO_QD3D ON CACHE BOOL "")
add_subdirectory(Pomme)

function(read_list file out)
  file(STRINGS "${CMAKE_SOURCE_DIR}/${file}" lines REGEX "^[^#].*")
  set(${out} ${lines} PARENT_SCOPE)
endfunction()
read_list(port/excluded.txt EXCLUDED)
read_list(port/permissive.txt PERMISSIVE)

# Original directories that do not build without warnings yet. Take a directory off the list once it does.
set(NOISY_DIRS "Common code/Audio" "Common code/Interface" "Common code/Screen" "Infinity Engine/Core"
    "Infinity Engine/MetaFile" "Infinity Engine/Post FX" "Infinity Engine/Shaders" "Infinity Engine/Utils" "WaterRace final")

file(GLOB_RECURSE ALL_SOURCES CONFIGURE_DEPENDS
     "${CMAKE_SOURCE_DIR}/Source/*.cp" "${CMAKE_SOURCE_DIR}/Source/*.c")
set(GAME_SOURCES "")
foreach(src IN LISTS ALL_SOURCES)
  file(RELATIVE_PATH rel "${CMAKE_SOURCE_DIR}/Source" "${src}")
  set_source_files_properties("${src}" PROPERTIES LANGUAGE CXX)
  if(NOT rel IN_LIST EXCLUDED)
    list(APPEND GAME_SOURCES "${src}")
  endif()
  set(options "")
  get_filename_component(dir "${rel}" DIRECTORY)
  if(dir IN_LIST NOISY_DIRS AND NOT rel STREQUAL "Infinity Engine/Core/OGL_Support.cp")  # written for the port
    list(APPEND options -w)
  endif()
  if(rel IN_LIST PERMISSIVE)
    list(APPEND options -fpermissive)
  endif()
  set_source_files_properties("${src}" PROPERTIES COMPILE_OPTIONS "${options}")
endforeach()

file(GLOB_RECURSE SOURCE_DIRS LIST_DIRECTORIES true "${CMAKE_SOURCE_DIR}/Source/*")
set(INCLUDE_DIRS "${CMAKE_SOURCE_DIR}/Source")
foreach(d IN LISTS SOURCE_DIRS)
  if(IS_DIRECTORY "${d}")
    list(APPEND INCLUDE_DIRS "${d}")
  endif()
endforeach()

list(LENGTH GAME_SOURCES N_GAME)
message(STATUS "game sources: ${N_GAME}")

# Include paths, definitions and options shared by the game and the tests
add_library(WaterRaceCommon INTERFACE)
target_include_directories(WaterRaceCommon SYSTEM INTERFACE ${INCLUDE_DIRS})  # SYSTEM: no warnings from original headers
target_include_directories(WaterRaceCommon INTERFACE port port/stubs Pomme/src)
target_compile_definitions(WaterRaceCommon INTERFACE POMME_NO_SOUND_MIXER POMME_NO_VIDEO POMME_NO_QD3D)
target_compile_options(WaterRaceCommon INTERFACE -Wall -Wextra
  -Wno-multichar        # Mac four-character codes
  -fno-strict-aliasing  # the original code type-puns
  -include MacHeadersPPC++)
target_link_libraries(WaterRaceCommon INTERFACE Pomme SDL3::SDL3 OpenGL::GL)

# Every game file but Boot.cp, which holds main(). A static library: a test that defines a function itself
# leaves the game's file for it out of the link.
set(BOOT_SOURCE "${CMAKE_SOURCE_DIR}/Source/WaterRace final/Boot.cp")
list(REMOVE_ITEM GAME_SOURCES "${BOOT_SOURCE}")
add_library(WaterRaceGame STATIC ${GAME_SOURCES} port/TextureLoader.cpp port/link-stubs.cpp)
target_link_libraries(WaterRaceGame PUBLIC WaterRaceCommon)
if(WATERRACE_TESTING)
  target_sources(WaterRaceGame PRIVATE port/TestDriver.cpp)
  target_compile_definitions(WaterRaceGame PUBLIC WATERRACE_TESTING)  # PUBLIC: Boot.cp calls the driver too
endif()

add_executable(WaterRace "${BOOT_SOURCE}")
target_link_libraries(WaterRace PRIVATE WaterRaceGame)

# The game's data next to the binary, as links. "WaterRace Data" itself is a real folder: the game writes to it.
file(GLOB DATA_FILES CONFIGURE_DEPENDS RELATIVE "${CMAKE_SOURCE_DIR}" "${CMAKE_SOURCE_DIR}/WaterRace Data/*")
file(MAKE_DIRECTORY "${CMAKE_BINARY_DIR}/WaterRace Data")
foreach(name IN LISTS DATA_FILES ITEMS "WaterRace 1.0.1 [English].rsrc")
  file(CREATE_LINK "${CMAKE_SOURCE_DIR}/${name}" "${CMAKE_BINARY_DIR}/${name}" SYMBOLIC)
endforeach()

enable_testing()
find_package(Python3 REQUIRED COMPONENTS Interpreter)

# waterrace_add_test(NAME name COMMAND command [arg...] [GL14] [PENDING]): add_test() with no display, no sound card and a timeout.
# PENDING marks a test for behaviour that does not exist yet: CTest then expects it to fail, and fails if it passes.
# Such a test must exit with 1. CTest does not take a crash or a timeout as the expected failure.
# GL14 gives it a strict OpenGL 1.4 driver, which refuses textures whose size is not a power of two (#89).
function(waterrace_add_test)
  cmake_parse_arguments(PARSE_ARGV 0 arg "GL14;PENDING" "NAME" "")
  add_test(NAME ${arg_NAME} ${arg_UNPARSED_ARGUMENTS})
  set_tests_properties(${arg_NAME} PROPERTIES
    TIMEOUT 300
    WILL_FAIL ${arg_PENDING}
    ENVIRONMENT "SDL_VIDEO_DRIVER=offscreen;SDL_AUDIO_DRIVER=dummy;LIBGL_ALWAYS_SOFTWARE=1"
    ENVIRONMENT_MODIFICATION "DISPLAY=unset:;WAYLAND_DISPLAY=unset:")
  if(arg_GL14)
    set_property(TEST ${arg_NAME} APPEND PROPERTY ENVIRONMENT "MESA_GL_VERSION_OVERRIDE=1.4"
                 "MESA_EXTENSION_OVERRIDE=-GL_ARB_texture_non_power_of_two")
  endif()
  if(SANITIZE)
    # No leak detection: the original code keeps its data until it exits.
    set_property(TEST ${arg_NAME} APPEND PROPERTY ENVIRONMENT "ASAN_OPTIONS=detect_leaks=0")
  endif()
endfunction()

foreach(test IN ITEMS texture-loader textures ogl-support metafile text-engine terrain datacheck player fx bitmap text-lines previews)
  add_executable(test-${test} port/test-${test}.cpp)
  target_compile_definitions(test-${test} PRIVATE "WATERRACE_ROOT=\"${CMAKE_SOURCE_DIR}\""
                             "WATERRACE_TEXTURES_DIR=\"${CMAKE_SOURCE_DIR}/WaterRace Data/Textures\"")
  target_link_libraries(test-${test} PRIVATE WaterRaceGame)
endforeach()

# PNG texture loader
waterrace_add_test(NAME texture-loader COMMAND test-texture-loader)

# Headless Textures.cp test: real MetaFiles -> Texture_NewFromCompressedTexture -> TQAImage chain vs manifest.json
waterrace_add_test(NAME textures COMMAND test-textures)

# OGL_Support.cp test: RAVE Gouraud triangles, meshes, lines and real textures on GL, checked per pixel.
waterrace_add_test(NAME ogl-support COMMAND test-ogl-support)

# MetaFile Read.cp test: Logo Intro tag table and its 16 shapes read from the big-endian layout (PORTING.md 5.2)
waterrace_add_test(NAME metafile COMMAND test-metafile)

# Text Engine.cp test (#64): text lines on 32-bit pixels in a 32-bit colour, checked per pixel
waterrace_add_test(NAME text-engine COMMAND test-text-engine)

# Whole letters in every font definition of the game (#94), compared with the bitmaps of Pomme's font
waterrace_add_test(NAME text-lines COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-text.py lines $<TARGET_FILE:test-text-lines>)

# Ship and location previews (#74): converted to PNG, loaded by the preload, compared with Pomme's decoding of the PICTs
waterrace_add_test(NAME previews COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-previews.py $<TARGET_FILE:test-previews>
         ${CMAKE_SOURCE_DIR})

# Practice Zone load test (#45): Terrain, TerrainMesh, SeaMesh, View and the texture lists read from the big-endian layout
waterrace_add_test(NAME terrain COMMAND test-terrain)

# P4 data check (#70): every MetaFile through the game's loaders, dump diffed against tools/metadump.py.
# Not its physics lines: the ship-physics test compares them. LC_ALL=C: the names are raw Mac bytes.
waterrace_add_test(NAME datacheck COMMAND sh -c "\"$1\" tools/metadump.py 'WaterRace Data' > \"$3/metadump.txt\" && \"$2\" > \"$3/datacheck.txt\" && LC_ALL=C sed '/^physics /d' \"$3/metadump.txt\" | diff - \"$3/datacheck.txt\""
         sh ${Python3_EXECUTABLE} $<TARGET_FILE:test-datacheck> ${CMAKE_CURRENT_BINARY_DIR} WORKING_DIRECTORY ${CMAKE_SOURCE_DIR})

# The build itself (#84): presets, registered tests, waterrace_add_test(). Builds the game once per preset.
add_test(NAME presets COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-presets.py ${CMAKE_SOURCE_DIR} ${CMAKE_CURRENT_BINARY_DIR}/presets)
set_tests_properties(presets PROPERTIES TIMEOUT 1200 RUN_SERIAL TRUE)

# A fresh clone starts the game without the CD (#85): clones HEAD to a temporary directory and builds it there
waterrace_add_test(NAME fresh-clone COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-fresh-clone.py ${CMAKE_SOURCE_DIR})
set_tests_properties(fresh-clone PROPERTIES TIMEOUT 900 RUN_SERIAL TRUE)

# Test driver (#86): the game plays scripts, headless. Needs a build with it, so not in the release preset.
if(NOT DEFINED WATERRACE_TESTING OR WATERRACE_TESTING)
  waterrace_add_test(NAME test-driver COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-driver.py $<TARGET_FILE:WaterRace>)
  set_tests_properties(test-driver PROPERTIES TIMEOUT 600 PROCESSORS 4)

  # One present function (#87): fades over 3D, 2D-only screens, events and quit
  waterrace_add_test(NAME present COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-present.py $<TARGET_FILE:WaterRace>)
  set_tests_properties(present PROPERTIES TIMEOUT 900 PROCESSORS 6)

  # What the player sees from start to character screen, in two window sizes, and a flight over the Practice Zone (#88)
  add_executable(test-flythrough "${BOOT_SOURCE}" port/test-flythrough.cpp)
  target_link_libraries(test-flythrough PRIVATE WaterRaceGame)
  waterrace_add_test(NAME screens COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-screens.py $<TARGET_FILE:WaterRace>
           $<TARGET_FILE:test-flythrough>)
  set_tests_properties(screens PROPERTIES TIMEOUT 900 PROCESSORS 6)

  # The reference images of those screens (#91): a deliberately broken picture does not match, another rasterizer does.
  # test-fault and test-fault-flythrough are the two programs above with a fault in what they draw.
  add_executable(test-fault "${BOOT_SOURCE}" port/test-gl-fault.cpp)
  add_executable(test-fault-flythrough "${BOOT_SOURCE}" port/test-flythrough.cpp port/test-gl-fault.cpp)
  target_link_libraries(test-fault PRIVATE WaterRaceGame)
  target_link_libraries(test-fault-flythrough PRIVATE WaterRaceGame)
  waterrace_add_test(NAME references COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-references.py ${CMAKE_SOURCE_DIR}
           $<TARGET_FILE:test-fault> $<TARGET_FILE:test-fault-flythrough>)
  set_tests_properties(references PROPERTIES TIMEOUT 3000 RUN_SERIAL TRUE)

  # The Browser, from the character screen to the Practice button (#75). test-browser-practice prints the game that would start.
  add_executable(test-browser-practice "${BOOT_SOURCE}" port/test-browser.cpp)
  target_link_libraries(test-browser-practice PRIVATE WaterRaceGame)
  target_link_options(test-browser-practice PRIVATE -Wl,--wrap=_Z8Game_Newv)
  waterrace_add_test(NAME browser COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-browser.py $<TARGET_FILE:WaterRace>
           $<TARGET_FILE:test-browser-practice>)
  waterrace_add_test(NAME references-browser COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-references.py --browser
           ${CMAKE_SOURCE_DIR} $<TARGET_FILE:test-fault>)
  set_tests_properties(browser PROPERTIES TIMEOUT 900 PROCESSORS 6)
  set_tests_properties(references-browser PROPERTIES TIMEOUT 3000 RUN_SERIAL TRUE)

  # The Practice race (#76): pictures of it, 60 s of it, and ships where a player can hardly steer them.
  add_executable(test-race "${BOOT_SOURCE}" port/test-race.cpp)
  add_executable(test-fault-race "${BOOT_SOURCE}" port/test-race.cpp port/test-gl-fault.cpp)
  add_executable(test-race-physics "${BOOT_SOURCE}" port/test-race-physics.cpp)
  foreach(program IN ITEMS test-race test-fault-race test-race-physics)
    target_link_libraries(${program} PRIVATE WaterRaceGame)
  endforeach()
  target_link_options(test-race PRIVATE -Wl,--wrap=_Z10Draw_FrameP5State)
  target_link_options(test-fault-race PRIVATE -Wl,--wrap=_Z10Draw_FrameP5State)
  waterrace_add_test(NAME race COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-race.py $<TARGET_FILE:test-race>
           $<TARGET_FILE:WaterRace>)
  waterrace_add_test(NAME race-physics COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-race.py --physics
           $<TARGET_FILE:test-race-physics>)
  waterrace_add_test(NAME references-race COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-references.py --race
           ${CMAKE_SOURCE_DIR} $<TARGET_FILE:test-fault-race>)
  set_tests_properties(race PROPERTIES TIMEOUT 1200 PROCESSORS 6)
  set_tests_properties(references-race PROPERTIES TIMEOUT 3000 RUN_SERIAL TRUE)

  # The keyboard in the race (#77). test-race-keys has six ships and a location with cameras.
  add_executable(test-race-keys "${BOOT_SOURCE}" port/test-race-keys.cpp)
  target_link_libraries(test-race-keys PRIVATE WaterRaceGame)
  target_link_options(test-race-keys PRIVATE -Wl,--wrap=_Z8Game_Newv)
  waterrace_add_test(NAME race-keys COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-race-keys.py $<TARGET_FILE:WaterRace>
           $<TARGET_FILE:test-race-keys>)
  set_tests_properties(race-keys PROPERTIES TIMEOUT 1200 PROCESSORS 6)

  # A gamepad in the race (#80)
  waterrace_add_test(NAME race-pad COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-race-pad.py $<TARGET_FILE:WaterRace>)
  waterrace_add_test(NAME race-pad-brake COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-race-pad.py --brake $<TARGET_FILE:WaterRace>
           PENDING)
  set_tests_properties(race-pad race-pad-brake PROPERTIES TIMEOUT 1200 PROCESSORS 6)

  # A whole Practice race (#78): the HUD, a lap that the test steers, the way back to the Browser, and the pause
  foreach(case IN ITEMS hud lap leave)
    waterrace_add_test(NAME race-${case} COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-race-game.py ${case} $<TARGET_FILE:WaterRace>)
  endforeach()
  waterrace_add_test(NAME race-pause COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-race-game.py pause $<TARGET_FILE:WaterRace> PENDING)
  set_tests_properties(race-hud race-lap race-leave race-pause PROPERTIES TIMEOUT 1200 PROCESSORS 6)

  # Physics parameters of the ships (#109): the game's after World_InstallShip against tools/metadump.py, and damaged ones
  add_executable(test-ship-physics "${BOOT_SOURCE}" port/test-ship-physics.cpp)
  target_link_libraries(test-ship-physics PRIVATE WaterRaceGame)
  waterrace_add_test(NAME ship-physics COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-ship-physics.py
           $<TARGET_FILE:test-ship-physics> ${CMAKE_SOURCE_DIR})
  set_tests_properties(ship-physics PROPERTIES TIMEOUT 900)

  # Whole letters on the New Pilot and character screens, and biographies that stay in their panel (#94)
  waterrace_add_test(NAME text-screens COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-text.py screens $<TARGET_FILE:WaterRace>)
  set_tests_properties(text-screens PROPERTIES TIMEOUT 900 PROCESSORS 2)

  # Boot.cp split by purpose, without the debug hooks that the test driver replaces (#88)
  waterrace_add_test(NAME no-hooks COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-no-hooks.py ${CMAKE_SOURCE_DIR}
           $<TARGET_FILE:WaterRace>)
endif()

# A build without WATERRACE_TESTING has no test driver (#86). Builds the release preset.
waterrace_add_test(NAME test-driver-off COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-driver-off.py ${CMAKE_SOURCE_DIR}
         ${CMAKE_CURRENT_BINARY_DIR}/test-driver-off)
set_tests_properties(test-driver-off PROPERTIES TIMEOUT 900 RUN_SERIAL TRUE)

# Logo Intro load test (#43): InfinityPlayer_LoadAnimation with the default texture set, on GL
waterrace_add_test(NAME player COMMAND test-player)

# FX shaders on GL (#46): sky, sprite, particle bursts, lens, wireframe and Post FX lens flare through the engine's shaders,
# checked against a software composite of the submitted quads; writes fx-scene.png.
waterrace_add_test(NAME fx COMMAND test-fx)

# Bitmaps and backgrounds of 312x178 pixels, compared pixel for pixel (#89)
waterrace_add_test(NAME bitmap COMMAND test-bitmap)

# The rendering tests again, on a strict OpenGL 1.4 driver (#89)
foreach(test IN ITEMS ogl-support player fx bitmap)
  waterrace_add_test(NAME ${test}-gl14 COMMAND test-${test} GL14)
endforeach()
if(NOT DEFINED WATERRACE_TESTING OR WATERRACE_TESTING)
  waterrace_add_test(NAME test-driver-gl14 COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-driver.py $<TARGET_FILE:WaterRace>
           GL14)
  waterrace_add_test(NAME present-gl14 COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-present.py $<TARGET_FILE:WaterRace>
           GL14)
  waterrace_add_test(NAME screens-gl14 COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-screens.py $<TARGET_FILE:WaterRace>
           $<TARGET_FILE:test-flythrough> GL14)
  set_tests_properties(test-driver-gl14 PROPERTIES TIMEOUT 600 PROCESSORS 4)
  set_tests_properties(present-gl14 screens-gl14 PROPERTIES TIMEOUT 900 PROCESSORS 6)

  # The game on a driver that is too old, that reports an error or that has no multisampling, and in a 1280x960 window (#89)
  add_executable(test-gl-driver "${BOOT_SOURCE}" port/test-gl-driver.cpp)
  target_link_libraries(test-gl-driver PRIVATE WaterRaceGame)
  foreach(case IN ITEMS version error preview multisample)
    waterrace_add_test(NAME gl-${case} COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-gl.py ${case} $<TARGET_FILE:test-gl-driver>)
    set_tests_properties(gl-${case} PROPERTIES TIMEOUT 600 PROCESSORS 3)
  endforeach()
  waterrace_add_test(NAME gl-preview-gl14 COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-gl.py preview
           $<TARGET_FILE:test-gl-driver> GL14)
  set_tests_properties(gl-preview-gl14 PROPERTIES TIMEOUT 600 PROCESSORS 3)

  # What the game says when a data file is cut short, or when a subsystem is not ported (#90)
  foreach(case IN ITEMS preload message subsystems)
    waterrace_add_test(NAME gaps-${case} COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/port/test-gaps.py ${case}
             $<TARGET_FILE:test-gl-driver> ${CMAKE_SOURCE_DIR})
    set_tests_properties(gaps-${case} PROPERTIES TIMEOUT 600 PROCESSORS 2)
  endforeach()
endif()
