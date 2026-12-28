// Test driver (#86), only in a build with WATERRACE_TESTING. Boot.cp, Port Events.cp and Port Screen.cp call it.
// The calls do nothing until a script starts.
#pragma once
#include <SDL3/SDL_stdinc.h>

// Starts to play a script: a virtual clock, a fixed random seed and a deadline. Returns false if it can't be read.
bool TestDriver_Start(const char* path);

// The virtual clock. Both return false when no script plays: use the real time.
bool TestDriver_GetTicksNS(Uint64* now);
bool TestDriver_DelayNS(Uint64 duration);

// The size of the window to open: changes them only if the script starts with "window W H".
void TestDriver_GetWindowSize(int* width, int* height);

void TestDriver_PumpEvents();	// before the event queue is read: pushes the script's events
void TestDriver_PresentFrame();	// before the buffers are swapped
void TestDriver_ScreenReady(const char* screen);
