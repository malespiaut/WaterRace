// Test driver (#86): WaterRace --test-script FILE plays the game from a script. port/playscript.py describes the script.
// The script runs inside the game's own calls (event pump, presented frame), on a clock that only the game advances:
// a run depends on nothing but the script, however fast the machine is.
#include "TestDriver.h"

#include <algorithm>
#include <climits>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <fstream>
#include <limits>
#include <sstream>
#include <string>
#include <unistd.h>
#include <vector>

#include <SDL3/SDL.h>
#include <SDL3/SDL_opengl.h>

#include "CompilerSupport/filesystem.h"
#include "WaterRace.h"
#include "Drivers.h"
#include "Game.h"
#include "Preferences.h"

#define STB_IMAGE_WRITE_STATIC	// a test may have its own copy
#define STB_IMAGE_WRITE_IMPLEMENTATION
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wmissing-field-initializers"
#pragma GCC diagnostic ignored "-Wunused-function"
#include "stb_image_write.h"
#pragma GCC diagnostic pop

extern SDL_Window* gSDLWindow;	// Boot.cp

static const unsigned kDeadlineSeconds = 240;	// real time: only a hang should reach it, not a busy machine
static const Uint64 kPollNS = 10000;	// for the loops that only read the clock or the input, and present nothing
static const long kPressTicks = 6;	// how long a key or button stays down, then up: the menus poll once per frame

struct Step	// an event to push (type 0: none), then a wait
{
	SDL_Event event;
	long ticks;
};

static bool gPlaying = false, gAzerty = false;
static bool gKeyHeld[SDL_SCANCODE_COUNT];	// by the command "down"
static std::ifstream gScript;
static fs::path gFolder;	// where the game was started: Boot_Startup changes the working directory
static Uint64 gNow = 0, gResumeTime = 0, gFrameNS = SDL_NS_PER_SECOND / 60;
static std::deque<Step> gSteps;
static std::string gScreen, gAwaitedScreen, gSnapshot;	// the last two are empty when not waited for
static std::deque<std::string> gReadyScreens;	// since the one that the last "wait" took
static std::vector<SDL_Joystick*> gPads;	// the ones that "plug" has connected, the last one at the end

static const Uint16 kPadVendor = 0x5752, kPadProduct = 1;	// no real pad has these

[[noreturn]] static void Fail(const std::string& message)
{
	fprintf(stderr, "Test script: %s\n", message.c_str());
	SDL_Quit();
	exit(1);
}

// Writes the back buffer to a PNG (top row first). Returns true on success.
static Boolean Boot_WriteScreenshot(const char* path)
{
	int							width,
								height;
	std::vector<unsigned char>	pixels;

	SDL_GetWindowSizeInPixels(gSDLWindow, &width, &height);
	pixels.resize((size_t) width * height * 4);
	glReadBuffer(GL_BACK);
	glPixelStorei(GL_PACK_ALIGNMENT, 1);
	glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
	stbi_flip_vertically_on_write(1);
	return stbi_write_png(path, width, height, 4, pixels.data(), width * 4) != 0;
}

// The game may hang anywhere, so this can't wait for the next call.
static void DeadlinePassed(int)
{
	static const char message[] = "Test script: deadline passed\n";

	(void) !write(STDERR_FILENO, message, sizeof(message) - 1);
	_exit(1);
}

bool TestDriver_Start(const char* path)
{
	gScript.open(path);
	if(!gScript) {
		fprintf(stderr, "Test script: cannot read \"%s\"\n", path);
		return false;
	}
	gFolder = fs::current_path();
	gPlaying = true;
	SDL_srand(1);
	SDL_SetHint(SDL_HINT_GAMECONTROLLER_IGNORE_DEVICES_EXCEPT, "0x5752/0x0001");	// a pad of this computer must not play
	SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");	// the window of the offscreen driver never has the focus
	signal(SIGALRM, DeadlinePassed);
	alarm(kDeadlineSeconds);
	return true;
}

static void AddMove(float x, float y)
{
	Step step = {};

	step.event.motion.type = SDL_EVENT_MOUSE_MOTION;
	step.event.motion.windowID = SDL_GetWindowID(gSDLWindow);
	step.event.motion.x = x;
	step.event.motion.y = y;
	gSteps.push_back(step);
}

static void AddButton(float x, float y, bool down, long ticks = kPressTicks)
{
	Step step = {};

	step.event.button.type = down ? SDL_EVENT_MOUSE_BUTTON_DOWN : SDL_EVENT_MOUSE_BUTTON_UP;
	step.event.button.windowID = SDL_GetWindowID(gSDLWindow);
	step.event.button.button = SDL_BUTTON_LEFT;
	step.event.button.down = down;
	step.event.button.clicks = 1;
	step.event.button.x = x;
	step.event.button.y = y;
	step.ticks = ticks;
	gSteps.push_back(step);
}

static void AddKeyEvent(SDL_Scancode scancode, SDL_Keymod mod, bool down, bool repeat, long ticks)
{
	static const SDL_Keycode azertyDigits[] = {'&', 0xE9, '"', '\'', '(', '-', 0xE8, '_', 0xE7, 0xE0};	// keys 1 to 9, then 0
	Step step = {};

	step.event.key.type = down ? SDL_EVENT_KEY_DOWN : SDL_EVENT_KEY_UP;
	step.event.key.windowID = SDL_GetWindowID(gSDLWindow);
	step.event.key.scancode = scancode;
	if(gAzerty && scancode >= SDL_SCANCODE_1 && scancode <= SDL_SCANCODE_0)
	step.event.key.key = azertyDigits[scancode - SDL_SCANCODE_1];
	else
	step.event.key.key = SDL_GetKeyFromScancode(scancode, mod, true);
	step.event.key.mod = mod;
	step.event.key.down = down;
	step.event.key.repeat = repeat;
	step.ticks = ticks;
	gSteps.push_back(step);
}

static void AddKey(SDL_Scancode scancode, SDL_Keymod mod, long ticks, long upTicks = kPressTicks)
{
	AddKeyEvent(scancode, mod, true, false, ticks);
	AddKeyEvent(scancode, mod, false, false, upTicks);
}

static SDL_Scancode ScancodeFromName(const std::string& name)
{
	SDL_Scancode scancode = SDL_GetScancodeFromName(name.c_str());

	if(scancode == SDL_SCANCODE_UNKNOWN)
	Fail("no key \"" + name + "\"");
	return scancode;
}

// A pad as SDL shows a real one: the game gets its events, and must open it.
static void PlugPad()
{
	SDL_VirtualJoystickDesc desc;
	SDL_JoystickID id;
	SDL_Joystick* pad;

	if(!SDL_WasInit(SDL_INIT_GAMEPAD))
	Fail("the game does not use gamepads: it has not started SDL_INIT_GAMEPAD");
	SDL_INIT_INTERFACE(&desc);
	desc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
	desc.vendor_id = kPadVendor;
	desc.product_id = kPadProduct;
	desc.naxes = SDL_GAMEPAD_AXIS_COUNT;	// in the order of SDL_GamepadAxis and SDL_GamepadButton
	desc.nbuttons = SDL_GAMEPAD_BUTTON_DPAD_RIGHT + 1;
	desc.axis_mask = (1u << desc.naxes) - 1;
	desc.button_mask = (1u << desc.nbuttons) - 1;
	desc.name = "Test pad";
	id = SDL_AttachVirtualJoystick(&desc);
	pad = id != 0 ? SDL_OpenJoystick(id) : nullptr;
	if(pad == nullptr || !SDL_IsGamepad(id))
	Fail(std::string("cannot plug a pad: ") + SDL_GetError());
	gPads.push_back(pad);
}

static void UnplugPad()
{
	SDL_JoystickID id = SDL_GetJoystickID(gPads.back());

	SDL_CloseJoystick(gPads.back());
	gPads.pop_back();
	if(!SDL_DetachVirtualJoystick(id))
	Fail(std::string("cannot unplug the pad: ") + SDL_GetError());
}

// "axis NAME PERCENT" and "button NAME 0|1", on the last pad.
static void MovePad(const std::string& command, const std::string& rest)
{
	std::istringstream in(rest);
	std::string name;
	long value;
	bool moved = false;

	if(gPads.empty() || !(in >> name >> value) || !(in >> std::ws).eof())
	Fail("bad command");
	if(command == "axis") {
		SDL_GamepadAxis axis = SDL_GetGamepadAxisFromString(name.c_str());
		bool trigger = axis == SDL_GAMEPAD_AXIS_LEFT_TRIGGER || axis == SDL_GAMEPAD_AXIS_RIGHT_TRIGGER;
		if(axis == SDL_GAMEPAD_AXIS_INVALID || value < (trigger ? 0 : -100) || value > 100)
		Fail("bad command");
		if(trigger)	// at rest, the raw value of a trigger is the least one
		value = 2 * value - 100;
		moved = SDL_SetJoystickVirtualAxis(gPads.back(), axis, value * SDL_JOYSTICK_AXIS_MAX / 100 - (value == -100));
	}
	else {
		SDL_GamepadButton button = SDL_GetGamepadButtonFromString(name.c_str());
		if(button == SDL_GAMEPAD_BUTTON_INVALID || value < 0 || value > 1)
		Fail("bad command");
		moved = SDL_SetJoystickVirtualButton(gPads.back(), button, value != 0);
	}
	if(!moved)
	Fail(std::string("cannot use the pad: ") + SDL_GetError());
	SDL_UpdateJoysticks();	// the event: a press and a release in the same poll must be two
}

// The object "race" of a state file: what the player of the race sees and hears.
static void WriteRace(std::ostream& out)
{
	static const char* const cameras[] = {"follow", "head", "onboard", "chase", "tv", "fly-through", "track", "fake"};
	const PlayerConfiguration& player = *shipList[0].player;
	const Vector& camera = worldCamera.camera.w;

	out.precision(std::numeric_limits<float>::max_digits10);	// two states are the same only if the race is
	out << ", \"race\": {\"clock\": " << worldState->frameTime << ", \"lap\": " << player.lapCount << ", \"bestLap\": ";
	if(player.bestLapTime < kMaxRaceTime)
	out << player.bestLapTime;
	else
	out << "null";
	out << ", \"checkpoint\": " << shipList[0].lastCheckPoint << ", \"camera\": \"" << cameras[cameraMode] << "\", \"onboard\": " << onboardCameraNum
		<< ", \"eye\": [" << camera.x << ", " << camera.y << ", " << camera.z << "], \"target\": " << cameraTargetShip - shipList
		<< ", \"text\": \"" << (worldState->frameTime < player.infoMaxTime ? std::string((const char*) &player.infoText[1], player.infoText[0]) : "")
		<< "\", \"turbo\": " << (shipList[0].turboState ? "true" : "false") << ", \"turbos\": " << player.turboCount
		<< ", \"music\": " << thePrefs.musicVolume << ", \"effects\": " << thePrefs.soundFXVolume << ", \"ships\": [";
	for(long i = 0; i < shipCount; ++i) {
		const Matrix& place = shipList[i].megaObject.object.pos;
		out << (i > 0 ? ", " : "") << "{\"position\": [" << place.w.x << ", " << place.w.y << ", " << place.w.z << "], \"ahead\": ["
			<< place.z.x << ", " << place.z.y << ", " << place.z.z << "], \"speed\": " << shipList[i].player->speed << "}";
	}
	out << "]}";
}

// Reads exactly these numbers, each from 0 to INT_MAX.
template<typename... Numbers> static bool ReadNumbers(const std::string& text, Numbers&... numbers)
{
	std::istringstream in(text);

	return (in >> ... >> numbers) && ((numbers >= 0 && numbers <= INT_MAX) && ...) && (in >> std::ws).eof();
}

// Before the window opens: SDL's offscreen driver can't change the size of its GL surface afterwards.
void TestDriver_GetWindowSize(int* width, int* height)
{
	std::string line;
	long w, h;

	if(!gPlaying)
	return;
	std::getline(gScript, line);
	if(line.compare(0, 7, "window ") != 0) {
		gScript.clear();
		gScript.seekg(0);
		return;
	}
	fprintf(stderr, "Test script: %s\n", line.c_str());
	if(!ReadNumbers(line.substr(7), w, h) || w == 0 || h == 0)
	Fail("bad command");
	*width = w;
	*height = h;
}

static void RunCommand(const std::string& line)
{
	size_t space = line.find(' ');
	std::string command = line.substr(0, space), rest = space == std::string::npos ? "" : line.substr(space + 1);
	long x, y, ticks = kPressTicks;

	fprintf(stderr, "Test script: %s\n", line.c_str());
	if(command == "wait" && !rest.empty()) {
		auto ready = std::find(gReadyScreens.begin(), gReadyScreens.end(), rest);
		if(ready == gReadyScreens.end()) {
			gReadyScreens.clear();
			gAwaitedScreen = rest;
		}
		else
		gReadyScreens.erase(gReadyScreens.begin(), ready + 1);
	}
	else if(command == "ticks" && ReadNumbers(rest, ticks))
	gSteps.push_back({{}, ticks});
	else if(command == "move" && ReadNumbers(rest, x, y))
	AddMove(x, y);
	else if(command == "click" && ReadNumbers(rest, x, y)) {
		AddMove(x, y);
		AddButton(x, y, true);
		AddButton(x, y, false);
	}
	else if(command == "key" || command == "hold") {
		if(command == "hold") {
			size_t last = rest.rfind(' ');	// names have spaces: "Left Shift"
			if(last == std::string::npos || !ReadNumbers(rest.substr(last), ticks))
			Fail("bad command");
			rest.resize(last);
		}
		AddKey(ScancodeFromName(rest), SDL_KMOD_NONE, ticks);
	}
	else if(command == "down" || command == "up") {
		SDL_Scancode scancode = ScancodeFromName(rest);
		bool down = command == "down";
		AddKeyEvent(scancode, SDL_KMOD_NONE, down, down && gKeyHeld[scancode], 0);
		gKeyHeld[scancode] = down;
	}
	else if(command == "azerty" && rest.empty())
	gAzerty = true;
	else if(command == "unfocus" && rest.empty()) {
		Step step = {};
		step.event.window.type = SDL_EVENT_WINDOW_FOCUS_LOST;
		step.event.window.windowID = SDL_GetWindowID(gSDLWindow);
		gSteps.push_back(step);
		std::fill(std::begin(gKeyHeld), std::end(gKeyHeld), false);
	}
	else if(command == "plug" && rest.empty())
	PlugPad();
	else if(command == "unplug" && rest.empty() && !gPads.empty())
	UnplugPad();
	else if(command == "axis" || command == "button")
	MovePad(command, rest);
	else if((command == "press" || command == "release") && ReadNumbers(rest, x, y))
	AddButton(x, y, command == "press", 0);
	else if(command == "close" && rest.empty()) {
		Step step = {};
		step.event.type = SDL_EVENT_QUIT;
		gSteps.push_back(step);
	}
	else if(command == "refresh" && ReadNumbers(rest, ticks) && ticks > 0)
	gFrameNS = SDL_NS_PER_SECOND / ticks;
	else if((command == "type" || command == "burst") && !rest.empty())
	for(unsigned char c : rest) {
		SDL_Keymod mod = SDL_KMOD_NONE;
		SDL_Scancode scancode = SDL_GetScancodeFromKey(c, &mod);
		if(scancode == SDL_SCANCODE_UNKNOWN)
		Fail(std::string("no key types '") + (char) c + "'");
		ticks = command == "type" ? kPressTicks : 0;
		AddKey(scancode, mod, ticks, ticks);
	}
	else if(command == "snapshot" && !rest.empty())
	gSnapshot = rest;
	else if(command == "state" && !rest.empty()) {
		std::ofstream out(gFolder / rest);
		out << "{\"screen\": \"" << gScreen << "\", \"ticks\": " << gNow * 60 / SDL_NS_PER_SECOND << ", \"ns\": " << gNow;
		if(gScreen == "race" && run && shipCount > 0)	// not after the race, while its ships are unloaded
		WriteRace(out);
		out << "}\n";
		out.close();
		if(!out)
		Fail("cannot write " + rest);
	}
	else if(command == "deadline" && ReadNumbers(rest, ticks) && ticks > 0)
	alarm(ticks);
	else if(command == "quit" && rest.empty())
	ExitToShell();
	else
	Fail("bad command");
}

// Plays the script up to the first thing it has to wait for.
static void RunScript()
{
	std::string line;

	while(gPlaying && gAwaitedScreen.empty() && gSnapshot.empty() && gNow >= gResumeTime)
	if(!gSteps.empty()) {
		Step step = gSteps.front();
		gSteps.pop_front();
		if(step.event.type != 0 && !SDL_PushEvent(&step.event))
		Fail(std::string("cannot push an event: ") + SDL_GetError());
		gResumeTime = gNow + (step.ticks * SDL_NS_PER_SECOND + 59) / 60;
	}
	else if(!std::getline(gScript, line))
	return;	// the game goes on, until it exits or the deadline passes
	else if(!line.empty())
	RunCommand(line);
}

bool TestDriver_GetTicksNS(Uint64* now)
{
	if(!gPlaying)
	return false;

	gNow += kPollNS;
	*now = gNow;
	return true;
}

bool TestDriver_DelayNS(Uint64 duration)
{
	if(!gPlaying)
	return false;

	gNow += duration;
	return true;
}

void TestDriver_PumpEvents()
{
	gNow += kPollNS;
	RunScript();
}

void TestDriver_PresentFrame()
{
	RunScript();
	if(!gSnapshot.empty()) {
		if(!Boot_WriteScreenshot((gFolder / gSnapshot).c_str()))
		Fail("cannot write " + gSnapshot);
		gSnapshot.clear();
		RunScript();
	}
	gNow += gFrameNS;
}

void TestDriver_ScreenReady(const char* screen)
{
	gScreen = screen;
	if(gAwaitedScreen.empty())
	gReadyScreens.push_back(gScreen);
	else if(gScreen == gAwaitedScreen) {
		gAwaitedScreen.clear();
		gResumeTime = gNow + kPressTicks * SDL_NS_PER_SECOND / 60;	// the screen first drops the keys pressed before it
	}
}
