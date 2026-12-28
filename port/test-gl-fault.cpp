// The game with one deliberate fault in its pictures, for test-references.py (#91). Linked with the whole game: the GL functions
// below hide those of the driver from it. The variable TEST_GL_FAULT chooses the fault, all the time:
// - "swap": red and blue are swapped in the snapshots;
// - "move": the whole picture is 5% of the window's width too far to the right, in the snapshots;
// - "move-3d": only what is drawn with a depth test is, which leaves the 2D interface in place;
// - "texture N": one texture is missing, as GL draws it: with the colours of the vertices only. It is the one that covered the
//   most pixels in the previous frame, for N = 0, or the Nth after it.
// Without the variable, the game draws as usual.

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <map>
#include <utility>
#include <vector>

#include <SDL3/SDL.h>
#include <SDL3/SDL_opengl.h>

#define REAL(function) static const auto real = (decltype(&function)) dlsym(RTLD_NEXT, #function)

extern SDL_Window* gSDLWindow;	// Boot.cp

static const char* const gFault = getenv("TEST_GL_FAULT") != nullptr ? getenv("TEST_GL_FAULT") : "";
static const int gRank = strncmp(gFault, "texture ", 8) == 0 ? atoi(gFault + 8) : -1;
static GLuint gMissing = 0;	// the texture, 0: none yet
static std::vector<std::pair<GLuint, GLuint>> gQueries;	// texture and query of each draw of this frame
static bool gMoved = false, gHidden = false, gCounting = false;

static PFNGLGENQUERIESPROC		GenQueries;
static PFNGLDELETEQUERIESPROC	DeleteQueries;
static PFNGLBEGINQUERYPROC		BeginQuery;
static PFNGLENDQUERYPROC		EndQuery;
static PFNGLGETQUERYOBJECTUIVPROC GetQueryObjectuiv;

static void MoveViewport(int direction)
{
	GLint	box[4];
	int		width, height;

	SDL_GetWindowSizeInPixels(gSDLWindow, &width, &height);
	glGetIntegerv(GL_VIEWPORT, box);
	glViewport(box[0] + direction * width / 20, box[1], box[2], box[3]);
}

static void BeforeDraw()
{
	GLint texture = 0;

	gMoved = strcmp(gFault, "move-3d") == 0 && glIsEnabled(GL_DEPTH_TEST);
	if(gMoved)
	MoveViewport(1);

	if(gRank < 0 || !glIsEnabled(GL_TEXTURE_2D))
	return;
	glGetIntegerv(GL_TEXTURE_BINDING_2D, &texture);
	gHidden = gMissing != 0 && (GLuint) texture == gMissing;
	if(gHidden)
	glDisable(GL_TEXTURE_2D);

	if(GenQueries == nullptr) {
		GenQueries = (PFNGLGENQUERIESPROC) SDL_GL_GetProcAddress("glGenQueries");
		DeleteQueries = (PFNGLDELETEQUERIESPROC) SDL_GL_GetProcAddress("glDeleteQueries");
		BeginQuery = (PFNGLBEGINQUERYPROC) SDL_GL_GetProcAddress("glBeginQuery");
		EndQuery = (PFNGLENDQUERYPROC) SDL_GL_GetProcAddress("glEndQuery");
		GetQueryObjectuiv = (PFNGLGETQUERYOBJECTUIVPROC) SDL_GL_GetProcAddress("glGetQueryObjectuiv");
	}
	GLuint query;
	GenQueries(1, &query);
	BeginQuery(GL_SAMPLES_PASSED, query);
	gQueries.push_back({(GLuint) texture, query});
	gCounting = true;
}

static void AfterDraw()
{
	if(gCounting)
	EndQuery(GL_SAMPLES_PASSED);
	if(gHidden)
	glEnable(GL_TEXTURE_2D);
	if(gMoved)
	MoveViewport(-1);
	gCounting = gHidden = gMoved = false;
}

void glBegin(GLenum mode)
{
	REAL(glBegin);
	BeforeDraw();
	real(mode);
}

void glEnd()
{
	REAL(glEnd);
	real();
	AfterDraw();
}

void glDrawElements(GLenum mode, GLsizei count, GLenum type, const void* indices)
{
	REAL(glDrawElements);
	BeforeDraw();
	real(mode, count, type, indices);
	AfterDraw();
}

void glReadPixels(GLint x, GLint y, GLsizei width, GLsizei height, GLenum format, GLenum type, void* pixels)
{
	REAL(glReadPixels);
	real(x, y, width, height, strcmp(gFault, "swap") == 0 && format == GL_RGBA ? GL_BGRA : format, type, pixels);
	if(strcmp(gFault, "move") == 0 && format == GL_RGBA && type == GL_UNSIGNED_BYTE)	// as the test driver reads a snapshot
	for(GLsizei row = 0; row < height; row++) {
		char* line = (char*) pixels + (size_t) row * width * 4;
		memmove(line + width / 20 * 4, line, (size_t) (width - width / 20) * 4);
		memset(line, 0, (size_t) (width / 20) * 4);
	}
}

bool SDL_GL_SwapWindow(SDL_Window* window)
{
	static const auto swap = (bool (*)(SDL_Window*)) dlsym(RTLD_NEXT, "SDL_GL_SwapWindow");
	std::map<GLuint, uint64_t> covered;
	std::vector<std::pair<uint64_t, GLuint>> order;

	for(auto [texture, query] : gQueries) {
		GLuint samples = 0;
		GetQueryObjectuiv(query, GL_QUERY_RESULT, &samples);
		DeleteQueries(1, &query);
		covered[texture] += samples;
	}
	gQueries.clear();
	for(auto [texture, samples] : covered)
	if(samples != 0)
	order.push_back({samples, texture});
	std::sort(order.rbegin(), order.rend());
	gMissing = gRank >= 0 && gRank < (int) order.size() ? order[gRank].second : 0;
	return swap(window);
}
