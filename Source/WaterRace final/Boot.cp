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

// Linux start-up and main() (PORTING.md sec. 6.1). Replaces the Mac boot in main.cp. The rest of the platform code is in
// Port Events.cp, Port Screen.cp, Port QuickDraw.cp and Port Resources.cp.
// The game root is the folder that holds "WaterRace Data/" and the app's resource fork: the executable's
// folder, else the working directory. Boot_Startup makes it the working directory, and Pomme resolves every
// FSSpec against it (HostVolume directory 0).

#include				<cstdio>
#include				<cstring>
#include				<string>

#include				<SDL3/SDL.h>
#include				<SDL3/SDL_opengl.h>

#include				"Boot.h"
#include				"PommeInit.h"
#include				"PommeFiles.h"
#include				"WaterRace.h"
#include				"Data Files.h"
#include				"Interface.h"

#if WATERRACE_TESTING
#include				"TestDriver.h"
#endif

//CONSTANTES:

#define					kAppResourceFile			"WaterRace 1.0.1 [English]"
#define					kCheckStringListID			200

//VARIABLES:

extern short			mainResFileID;	// defined in main.cp

SDL_Window*				gSDLWindow = nil;
static SDL_GLContext	gGLContext = nil;

//ROUTINES:

// Opens the app's resource fork and makes it current. Returns noErr or fnfErr.
OSErr Boot_OpenAppResources()
{
	mainResFileID = OpenResFile(kAppResourceFile);
	if(mainResFileID < 0)
	return fnfErr;

	UseResFile(mainResFileID);
	return noErr;
}

// P1 check: the data-folder name comes out of STR# 129 through Pomme, and a resource read
// through Get1Resource returns data. Returns true when both hold.
Boolean Boot_CheckResources()
{
	Str255			name;
	Handle			list;

	GetIndString(name, folderFileNameResID, 1);
	if(strcmp((char*) name, kDataFolderName) != 0)
	return false;

	list = Get1Resource('STR#', kCheckStringListID);
	if(list == nil || GetHandleSize(list) == 0)
	return false;

	return true;
}

// Shows a fatal error to the user (and on stderr).
static void Boot_Error(const char* message)
{
	fprintf(stderr, "Boot: %s\n", message);
	SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, "WaterRace", message, gSDLWindow);
}

// Creates the window and a GL context, then checks for GL 1.4 (PORTING.md sec. 4.1). Returns true when usable.
Boolean Boot_InitGL()
{
	const char*		version;
	int				major = 0,
					minor = 0,
					width = kWindowWidth,
					height = kWindowHeight;
	Boolean			ok;
	std::string		message;

	if(!SDL_Init(SDL_INIT_VIDEO)) {
		Boot_Error(SDL_GetError());
		return false;
	}

#if WATERRACE_TESTING
	TestDriver_GetWindowSize(&width, &height);
#endif

	// No profile: SDL then takes the driver's highest compatible version, on drivers that know no profiles too
	SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 1);
	SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 4);
	SDL_GL_SetAttribute(SDL_GL_DOUBLEBUFFER, 1);
	SDL_GL_SetAttribute(SDL_GL_DEPTH_SIZE, 24);

	// 4 samples per pixel, the 2x2 antialiasing that the menu previews asked RAVE for (Interface.cp), or none if the driver can't
	for(int samples = 4; ; samples = 0) {
		SDL_GL_SetAttribute(SDL_GL_MULTISAMPLEBUFFERS, samples != 0);
		SDL_GL_SetAttribute(SDL_GL_MULTISAMPLESAMPLES, samples);
		gSDLWindow = SDL_CreateWindow("WaterRace", width, height, SDL_WINDOW_OPENGL | SDL_WINDOW_RESIZABLE);
		if(gSDLWindow != nil && (gGLContext = SDL_GL_CreateContext(gSDLWindow)) != nil)
		break;
		if(samples == 0) {
			message = std::string("WaterRace could not open an OpenGL window. It needs OpenGL 1.4 or later.\n") + SDL_GetError();
			Boot_Error(message.c_str());
			return false;
		}
		SDL_DestroyWindow(gSDLWindow);
	}
	SDL_GL_SetSwapInterval(1);
	glGetError();	// SDL asks for GL_MAJOR_VERSION, which a driver below 3.0 refuses

	version = (const char*) glGetString(GL_VERSION);
	if(version != nil)
	sscanf(version, "%d.%d", &major, &minor);
	fprintf(stderr, "Boot: GL_VERSION %s, GL_RENDERER %s\n", version ? version : "?", (const char*) glGetString(GL_RENDERER));

	ok = major > 1 || (major == 1 && minor >= 4);
	if(!ok) {
		message = std::string("WaterRace needs OpenGL 1.4 or later. This computer's driver has version ") + (version ? version : "?") + ".";
		Boot_Error(message.c_str());
	}

	return ok;
}

// Boot the game on Linux: Pomme, the app's resources and the GL window. Returns 0 when ready for
// Boot_Sequence (main.cp).
int Boot_Startup()
{
	const char*		executableFolder = SDL_GetBasePath();
	std::error_code	error;

	if(executableFolder != nil && fs::is_directory(fs::path(executableFolder) / kDataFolderName, error)) {
		fs::current_path(executableFolder, error);
		if(error)
		fprintf(stderr, "Boot: cannot use the data in \"%s\" (%s)\n", executableFolder, error.message().c_str());
	}

	Pomme::Init();

	if(Boot_OpenAppResources() != noErr) {
		fprintf(stderr, "Boot: cannot open resource file \"%s\" in the game root\n", kAppResourceFile);
		return 1;
	}

	if(!Boot_CheckResources()) {
		fprintf(stderr, "Boot: resource check failed (STR# %d or 'STR#' %d)\n", folderFileNameResID, kCheckStringListID);
		return 1;
	}

	fprintf(stderr, "Boot: resource check passed\n");

	if(!Boot_InitGL())
	return 1;

	return 0;
}

int Game_Main(); // main.cp

// "--test-script FILE" plays a script (port/playscript.py), in a build with WATERRACE_TESTING only.
int main(int argc, char** argv)
{
	if(argc > 1 && strcmp(argv[1], "--test-script") == 0) {
#if WATERRACE_TESTING
		if(argc != 3) {
			fprintf(stderr, "usage: WaterRace --test-script FILE\n");
			return 1;
		}
		if(!TestDriver_Start(argv[2]))
		return 1;
#else
		fprintf(stderr, "Boot: --test-script needs a build with WATERRACE_TESTING\n");
		return 1;
#endif
	}

	try {
		return Game_Main();
	}
	catch(const Pomme::QuitRequest&) {	// thrown by ExitToShell
		SDL_Quit();
		return 0;
	}
}
