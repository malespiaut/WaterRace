// The game on a GL driver that test-gl.py controls (#89). Linked with the whole game: the program's own SDL functions below
// hide those of libSDL3 from it. They change nothing that the game does, and print to stderr:
// - "Message box: TITLE: MESSAGE" in place of each message box, which SDL can't show without a display;
// - "Window samples: N" (GL_SAMPLES) when the first frame is presented;
// - "GL error raised" after frame 10 if the variable TEST_GL_ERROR is set. A call with a wrong argument really raises it.

#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>

#include <SDL3/SDL.h>
#include <SDL3/SDL_opengl.h>

bool SDL_ShowSimpleMessageBox(SDL_MessageBoxFlags, const char* title, const char* message, SDL_Window*)
{
	fprintf(stderr, "Message box: %s: %s\n", title, message);
	return true;
}

bool SDL_ShowMessageBox(const SDL_MessageBoxData* box, int* button)
{
	if(button != nullptr)
	*button = box->numbuttons > 0 ? box->buttons[0].buttonID : -1;
	return SDL_ShowSimpleMessageBox(box->flags, box->title, box->message, box->window);
}

bool SDL_GL_SwapWindow(SDL_Window* window)
{
	static const auto swap = (bool (*)(SDL_Window*)) dlsym(RTLD_NEXT, "SDL_GL_SwapWindow");
	static int frame = 0;
	GLint samples = 0;
	bool swapped;

	if(frame++ == 0) {
		glGetIntegerv(GL_SAMPLES, &samples);
		fprintf(stderr, "Window samples: %d\n", samples);
	}
	swapped = swap(window);
	if(frame == 10 && getenv("TEST_GL_ERROR") != nullptr) {
		glEnable(0xFFFF);
		fprintf(stderr, "GL error raised\n");
	}
	return swapped;
}
