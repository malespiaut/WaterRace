/*****************************************************************************
 * Copyright (c) 1998-2001, French Touch, SARL
 * http://www.french-touch.net
 * info@french-touch.net
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program; if not, write to the Free Software
 * Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA  02111, USA.
 *****************************************************************************/

// From the game's 2D port and 3D contexts to the window, and the fades (PORTING.md sec. 6.3).

#include				<cstdio>
#include				<cstdlib>
#include				<cstring>

#include				<SDL3/SDL_opengl.h>

#include				"Boot.h"
#include				"PommeGraphics.h"
#include				"WaterRace.h"
#include				"Local ColorGamma.h"

#if WATERRACE_TESTING
#include				"TestDriver.h"
#endif

//CONSTANTES:

#define					kFadeStepNS					(10 * SDL_NS_PER_MS)	// one gamma step per 10 ms, as on the Mac
#define					kFrameNS					(SDL_NS_PER_SECOND / 60)	// how old the picture gets while the game only waits

//STRUCTURES:

// The "monitor state" is the fade overlay: premultiplied colour and alpha (PORTING.md sec. 6.3).
struct OpaqueGammaInfo
{
	float					red,
							green,
							blue,
							alpha;
};
typedef struct OpaqueGammaInfo GammaInfo;

//VARIABLES:

static GLuint			gPortTexture = 0,
						gScreenTexture = 0;			// the last frame, without the fade: what the Mac's screen kept
static int				gScreenWidth = 0,			// the window's size in that frame
						gScreenHeight = 0,
						gScreenTextureWidth = 0,	// 0: the driver has no texture that large
						gScreenTextureHeight = 0;
static Uint64			gPresentTime = 0;
static GammaInfo		gOverlay = {0, 0, 0, 0};
static Boolean			gFrameBegun = false;

//ROUTINES:

int OGL_TextureSize(int size);	// OGL_Support.cp
void OGL_UploadImage(GLenum format, GLenum type, const void* pixels, int rowLength, int width, int height, const Rect* part);

// The window's drawable size in pixels: the size of a kInfinityRenderingFlag_FullWindow context.
void Boot_GetWindowSize(int* width, int* height)
{
	SDL_GetWindowSizeInPixels(gSDLWindow, width, height);
}

// Maps a rectangle of the 640x480 interface to the letterboxed window, in GL window pixels
// (origin bottom-left), ready for glViewport and glScissor.
void Boot_InterfaceToWindow(const Rect* r, int* x, int* y, int* width, int* height)
{
	int				windowWidth,
					windowHeight;
	float			scale,
					left,
					bottom;

	SDL_GetWindowSizeInPixels(gSDLWindow, &windowWidth, &windowHeight);
	scale = SDL_min((float) windowWidth / kWindowWidth, (float) windowHeight / kWindowHeight);
	left = (windowWidth - kWindowWidth * scale) / 2;
	bottom = (windowHeight - kWindowHeight * scale) / 2;

	*x = SDL_lroundf(left + r->left * scale);
	*y = SDL_lroundf(bottom + (kWindowHeight - r->bottom) * scale);
	*width = SDL_lroundf(left + r->right * scale) - *x;
	*height = SDL_lroundf(bottom + (kWindowHeight - r->top) * scale) - *y;
}

// Every place where the game waits for the player comes here: a loop that draws only in 2D, or nothing, still shows its picture.
void Port_PollEvents()
{
	Port_PumpEvents();
	if(!gFrameBegun && Port_GetTicksNS() - gPresentTime >= kFrameNS)
	Boot_PresentFrame();
}

// Uploads the damaged region of Pomme's screen port (ARGB32, A first in memory) to the port texture, and returns it in r.
// Returns false if there is none.
static Boolean Boot_UploadPort(Rect* damage)
{
	CGrafPtr		port = Pomme::Graphics::GetScreenPort();
	GrafPtr			savePort;
	Rect			r = {0, 0, 0, 0};

	GetPort(&savePort);
	SetPort(port);

	if(gPortTexture == 0) {
		glGenTextures(1, &gPortTexture);
		glBindTexture(GL_TEXTURE_2D, gPortTexture);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
		glTexImage2D(GL_TEXTURE_2D, 0, GL_RGB8, OGL_TextureSize(kWindowWidth), OGL_TextureSize(kWindowHeight), 0, GL_BGRA, GL_UNSIGNED_BYTE, nil);
		DamagePortRegion(&port->portRect);
	}

	if(IsPortDamaged()) {
		GetPortDamageRegion(&r);
		r.left = SDL_max(r.left, 0);
		r.top = SDL_max(r.top, 0);
		r.right = SDL_min(r.right, kWindowWidth);
		r.bottom = SDL_min(r.bottom, kWindowHeight);
		if(r.left < r.right && r.top < r.bottom) {
			glBindTexture(GL_TEXTURE_2D, gPortTexture);
			// Bytes A,R,G,B read as a native 32-bit word: 8_8_8_8 on little endian, 8_8_8_8_REV on big endian.
			OGL_UploadImage(GL_BGRA, SDL_BYTEORDER == SDL_LIL_ENDIAN ? GL_UNSIGNED_INT_8_8_8_8 : GL_UNSIGNED_INT_8_8_8_8_REV,
				GetPixBaseAddr(GetGWorldPixMap(port)), kWindowWidth, kWindowWidth, kWindowHeight, &r);
		}
		ClearPortDamage();
	}

	SetPort(savePort);
	*damage = r;
	return r.left < r.right && r.top < r.bottom;
}

// Draws a quad over the current viewport, in 0..1 coordinates with y down, texture coordinates 0..s, 0..t.
static void Boot_DrawQuad(float s, float t)
{
	glBegin(GL_QUADS);
	glTexCoord2f(0, 0);	glVertex2f(0, 0);
	glTexCoord2f(s, 0);	glVertex2f(1, 0);
	glTexCoord2f(s, t);	glVertex2f(1, 1);
	glTexCoord2f(0, t);	glVertex2f(0, 1);
	glEnd();
}

// Whole window, 0..1 coordinates with y down, every 3D state off (RAVE contexts may have left it on).
static void Boot_Set2D()
{
	int				width,
					height;

	SDL_GetWindowSizeInPixels(gSDLWindow, &width, &height);
	glViewport(0, 0, width, height);
	glDisable(GL_SCISSOR_TEST);
	glMatrixMode(GL_PROJECTION);
	glLoadIdentity();
	glOrtho(0, 1, 1, 0, -1, 1);
	glMatrixMode(GL_MODELVIEW);
	glLoadIdentity();
	glDisable(GL_DEPTH_TEST);
	glDisable(GL_CULL_FACE);
	glDisable(GL_FOG);
	glDisable(GL_BLEND);
	glDisable(GL_TEXTURE_2D);
	glDisable(GL_COLOR_SUM);
	glColor4f(1, 1, 1, 1);
}

// Makes the screen texture for a window of this size. GL 1.4 needs powers of two.
// shortcut: resizing the window loses the 3D image until the next 3D frame; scale the old one if a still screen shows it
static void Boot_NewScreenTexture(int width, int height)
{
	GLint			maxSize;

	gScreenWidth = width;
	gScreenHeight = height;
	gScreenTextureWidth = OGL_TextureSize(width);
	gScreenTextureHeight = OGL_TextureSize(height);
	glGetIntegerv(GL_MAX_TEXTURE_SIZE, &maxSize);
	if(gScreenTextureWidth > maxSize || gScreenTextureHeight > maxSize) {
		fprintf(stderr, "Boot: no texture for a %dx%d window, fades will not show the 3D image\n", width, height);
		gScreenTextureWidth = 0;
		return;
	}

	if(gScreenTexture == 0)
	glGenTextures(1, &gScreenTexture);
	glBindTexture(GL_TEXTURE_2D, gScreenTexture);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
	glTexImage2D(GL_TEXTURE_2D, 0, GL_RGB8, gScreenTextureWidth, gScreenTextureHeight, 0, GL_BGRA, GL_UNSIGNED_BYTE, nil);
}

// Starts the frame (PORTING.md sec. 6.3) as the Mac's screen was: the last frame, and over it what the interface port
// drew since. What is drawn last hides the rest, in 2D or 3D. Runs once per frame; QARenderStart calls it, so RAVE
// contexts draw over the interface.
void Boot_BeginFrame()
{
	const Rect		interfaceRect = {0, 0, kWindowHeight, kWindowWidth};
	Rect			damage;
	Boolean			damaged;
	int				x,
					y,
					width,
					height;

	if(gFrameBegun)
	return;
	gFrameBegun = true;

	damaged = Boot_UploadPort(&damage);
	SDL_GetWindowSizeInPixels(gSDLWindow, &width, &height);
	if(width != gScreenWidth || height != gScreenHeight) {
		Boot_NewScreenTexture(width, height);
		damage = interfaceRect;
		damaged = true;
	}
	if(gScreenTextureWidth == 0) {
		damage = interfaceRect;
		damaged = true;
	}

	Boot_Set2D();
	glClearColor(0, 0, 0, 1);
	glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
	glEnable(GL_TEXTURE_2D);
	glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_REPLACE);

	// A port redrawn whole replaces everything, also what a full-window context left around the letterbox.
	if(!damaged || memcmp(&damage, &interfaceRect, sizeof(Rect)) != 0) {
		glBindTexture(GL_TEXTURE_2D, gScreenTexture);
		glMatrixMode(GL_PROJECTION);
		glPushMatrix();
		glScalef(1, -1, 1);	// glCopyTexSubImage2D keeps the bottom row first
		glTranslatef(0, -1, 0);
		Boot_DrawQuad((float) width / gScreenTextureWidth, (float) height / gScreenTextureHeight);
		glPopMatrix();
	}

	if(damaged) {
		Boot_InterfaceToWindow(&damage, &x, &y, &width, &height);
		glScissor(x, y, width, height);
		glEnable(GL_SCISSOR_TEST);
		Boot_InterfaceToWindow(&interfaceRect, &x, &y, &width, &height);
		glViewport(x, y, width, height);
		glBindTexture(GL_TEXTURE_2D, gPortTexture);
		Boot_DrawQuad((float) kWindowWidth / OGL_TextureSize(kWindowWidth), (float) kWindowHeight / OGL_TextureSize(kWindowHeight));
		glDisable(GL_SCISSOR_TEST);
	}
	glDisable(GL_TEXTURE_2D);
}

#ifndef NDEBUG
// Reports a GL error made since the last frame. In a build with WATERRACE_TESTING it ends the program, so that tests fail.
static void Boot_CheckGLError()
{
	GLenum			error = glGetError();

	if(error == GL_NO_ERROR)
	return;

	fprintf(stderr, "Boot: GL error 0x%04X in this frame\n", error);
#if WATERRACE_TESTING
	SDL_Quit();
	exit(1);
#endif
}
#endif

// The one way to the window, for QARenderEnd, the fades and the loops that wait (Port_PollEvents): keeps the frame for the
// next one, puts the fade overlay over everything, presents it and takes the events that came meanwhile.
void Boot_PresentFrame()
{
	Boot_BeginFrame();

	if(gScreenTextureWidth != 0) {
		glBindTexture(GL_TEXTURE_2D, gScreenTexture);
		glReadBuffer(GL_BACK);
		glCopyTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 0, 0, gScreenWidth, gScreenHeight);
	}

	// The gamma fade covered the whole monitor, so the overlay covers the whole window.
	if(gOverlay.alpha > 0) {
		Boot_Set2D();
		glEnable(GL_BLEND);
		glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
		glColor4f(gOverlay.red, gOverlay.green, gOverlay.blue, gOverlay.alpha);
		Boot_DrawQuad(0, 0);
		glDisable(GL_BLEND);
	}

#ifndef NDEBUG
	Boot_CheckGLError();
#endif
#if WATERRACE_TESTING
	TestDriver_PresentFrame();
#endif
	SDL_GL_SwapWindow(gSDLWindow);
	gFrameBegun = false;
	gPresentTime = Port_GetTicksNS();
	Port_PumpEvents();
}

// A copy of the last frame, without the fade, as the Mac read it from the video memory. nil if there is none.
SDL_Surface* Boot_CopyScreen()
{
	SDL_Surface*	surface;

	if(gScreenTextureWidth == 0)
	return nil;
	Boot_BeginFrame();	// draws the last frame: the back buffer holds nothing certain after a swap
	surface = SDL_CreateSurface(gScreenWidth, gScreenHeight, SDL_PIXELFORMAT_RGBX32);
	if(surface == nil)
	return nil;

	glReadBuffer(GL_BACK);
	glPixelStorei(GL_PACK_ROW_LENGTH, surface->pitch / 4);
	glReadPixels(0, 0, gScreenWidth, gScreenHeight, GL_RGBA, GL_UNSIGNED_BYTE, surface->pixels);
	glPixelStorei(GL_PACK_ROW_LENGTH, 0);
	SDL_FlipSurface(surface, SDL_FLIP_VERTICAL);	// GL has the bottom row first
	return surface;
}

// Gamma fades (Local ColorGamma.h) as an animated overlay. GDHandle arguments are ignored: one window.

static void SetVolume(SndChannelPtr chan, short volume)
{
	SndCommand		theCommand;

	theCommand.cmd		= volumeCmd;
	theCommand.param1	= 0;
	theCommand.param2	= ((long) volume << 16) + volume;
	SndDoImmediate(chan, &theCommand);
}

static short GetVolume(SndChannelPtr chan)
{
	SndCommand		theCommand;
	long			volume = 0;

	theCommand.cmd		= getVolumeCmd;
	theCommand.param1	= 0;
	theCommand.param2	= (long) &volume;
	SndDoImmediate(chan, &theCommand);

	return (volume & 0x0000FFFF);
}

// Fades the overlay from its current state to "to", ramping the channel volume as the Mac version did, on the curves of
// XHighLevelFade in Local ColorGamma.cp. Its steps lasted 10 ms each: the time that passed gives the progress, so that a
// fade takes as long on any display.
static OSErr Boot_Fade(const GammaInfo* to, UInt16 numSteps, FadeType typeOfFade, SndChannelPtr chan, short volume)
{
	GammaInfo		from = gOverlay;
	short			startVolume = chan != nil ? GetVolume(chan) : volume;
	Uint64			startTime = Port_GetTicksNS(),
					frameTime,
					elapsed;
	float			progress,
					t;

	do {
		frameTime = Port_GetTicksNS();
		progress = numSteps == 0 ? 1 : SDL_min((frameTime - startTime) / ((float) numSteps * kFadeStepNS), 1.0f);

		switch(typeOfFade) {
			case linearFade:			t = progress;									break;
			case quadraticFade:			t = progress * progress;						break;
			case inverseQuadraticFade:	t = 1 - (1 - progress) * (1 - progress);		break;
			default:					return invalidFadeType;
		}
		gOverlay.red = from.red + (to->red - from.red) * t;
		gOverlay.green = from.green + (to->green - from.green) * t;
		gOverlay.blue = from.blue + (to->blue - from.blue) * t;
		gOverlay.alpha = from.alpha + (to->alpha - from.alpha) * t;

		if(startVolume != volume)
		SetVolume(chan, volume + (startVolume - volume) * (1 - progress));

		Boot_PresentFrame();

		// Without vsync: one frame per step at most
		elapsed = Port_GetTicksNS() - frameTime;
		if(elapsed < kFadeStepNS)
		Port_DelayNS(kFadeStepNS - elapsed);
	} while(progress < 1);
	gOverlay = *to;

	return noErr;
}

// A nil state is the unfaded screen.
static GammaInfo Boot_StateOf(GammaRef state)
{
	GammaInfo		clear = {0, 0, 0, 0};

	return state != nil ? **state : clear;
}

pascal OSErr StartFading(GammaRef* returnedInitialState)
{
	*returnedInitialState = (GammaRef) NewHandle(sizeof(GammaInfo));
	if(*returnedInitialState == nil)
	return memFullErr;

	***returnedInitialState = gOverlay;
	return noErr;
}

pascal void StopFading(GammaRef initialState, Boolean restore)
{
	if(restore)
	SetMonitorState(initialState);
	if(initialState != nil)
	DisposeHandle((Handle) initialState);
}

pascal OSErr SetMonitorState(GammaRef state)
{
	gOverlay = Boot_StateOf(state);
	return noErr;
}

pascal OSErr Set1MonitorState(GDHandle theDevice, GammaRef state)
{
	return SetMonitorState(state);
}

pascal OSErr Fade1ToColor(GDHandle theDevice, const RGBColor* color, UInt16 numSteps, FadeType typeOfFade, SndChannelPtr chan, short volume)
{
	GammaInfo		to = {color->red / 65535.0f, color->green / 65535.0f, color->blue / 65535.0f, 1};

	return Boot_Fade(&to, numSteps, typeOfFade, chan, volume);
}

pascal OSErr Fade1ToGamma(GDHandle theDevice, GammaRef to, UInt16 numSteps, FadeType typeOfFade, SndChannelPtr chan, short volume)
{
	GammaInfo		state = Boot_StateOf(to);

	return Boot_Fade(&state, numSteps, typeOfFade, chan, volume);
}

pascal OSErr Fade1ToBlack(GDHandle theDevice, UInt16 numSteps, FadeType typeOfFade, SndChannelPtr chan, short volume)
{
	RGBColor		black = {0, 0, 0};

	return Fade1ToColor(theDevice, &black, numSteps, typeOfFade, chan, volume);
}
