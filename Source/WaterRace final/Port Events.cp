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

// Clock, mouse, keyboard and gamepads of the game, on SDL (PORTING.md sec. 6.4).

#include				<cstdio>
#include				<cstring>
#include				<deque>

#include				"Boot.h"
#include				"WaterRace.h"
#include				"Keys.h"

#if WATERRACE_TESTING
#include				"TestDriver.h"
#endif

//VARIABLES:

static Boolean			gKeyDown[SDL_SCANCODE_COUNT],
						gMouseDown = false,
						gMousePressed = false;	// a press that Button has not returned yet
static float			gMouseX = 0,
						gMouseY = 0;
static std::deque<SDL_KeyboardEvent>	gKeyPresses;	// the ones that Port_GetKeyPress has not returned yet
static std::deque<Uint8>	gPadPresses;	// SDL_GamepadButton: the ones that Port_GetPadPress has not returned yet

//ROUTINES:

// The game's only clock: RClock, TickCount and the frame rate limits all read it.
Uint64 Port_GetTicksNS()
{
#if WATERRACE_TESTING
	Uint64			now;

	if(TestDriver_GetTicksNS(&now))
	return now;
#endif
	return SDL_GetTicksNS();
}

void Port_DelayNS(Uint64 duration)
{
#if WATERRACE_TESTING
	if(TestDriver_DelayNS(duration))
	return;
#endif
	SDL_DelayNS(duration);
}

// Clock.h's time base (OTGetTimeStamp on the Mac): time since start in 1/timeUnit seconds.
unsigned long GetCurrentAbsoluteTime(long timeUnit)
{
	return Port_GetTicksNS() * timeUnit / SDL_NS_PER_SECOND;
}

UInt32 Port_TickCount()
{
	return Port_GetTicksNS() * 60 / SDL_NS_PER_SECOND;
}

// Each screen calls this when it starts to take input. Test scripts wait for it (port/playscript.py).
// Forgets the keys, pad buttons and clicks that came before: they were not meant for this screen.
void Port_ScreenReady(const char* screen)
{
	Port_PumpEvents();
	gKeyPresses.clear();
	gPadPresses.clear();
	gMousePressed = false;
	fprintf(stderr, "Interface: %s ready\n", screen);
#if WATERRACE_TESTING
	TestDriver_ScreenReady(screen);
#endif
}

// Takes every event off the SDL queue and keeps the key and mouse state from them. The only reader of the queue once
// the game runs: SDL_GetKeyboardState and SDL_GetMouseState do not see the events that SDL_PushEvent adds.
// A closed window leaves the game from here, through every caller, up to main().
void Port_PumpEvents()
{
	SDL_Event		event;

#if WATERRACE_TESTING
	TestDriver_PumpEvents();
#endif
	while(SDL_PollEvent(&event))
	switch(event.type) {
		case SDL_EVENT_KEY_DOWN:
		if(!event.key.repeat || gKeyPresses.empty())	// a key held while nobody reads must not repeat afterwards
		gKeyPresses.push_back(event.key);
		// fallthrough
		case SDL_EVENT_KEY_UP:
		gKeyDown[event.key.scancode] = event.key.down;
		break;

		case SDL_EVENT_WINDOW_FOCUS_LOST:	// another window gets the events of the keys that are down
		memset(gKeyDown, 0, sizeof(gKeyDown));
		break;

		case SDL_EVENT_MOUSE_MOTION:
		gMouseX = event.motion.x;
		gMouseY = event.motion.y;
		break;

		case SDL_EVENT_MOUSE_BUTTON_DOWN:
		case SDL_EVENT_MOUSE_BUTTON_UP:
		if(event.button.button == SDL_BUTTON_LEFT) {
			gMouseDown = event.button.down;
			gMousePressed |= event.button.down;
		}
		break;

		case SDL_EVENT_GAMEPAD_ADDED:	// also for each pad that is there at the start
		if(!SDL_OpenGamepad(event.gdevice.which))
		fprintf(stderr, "Gamepad: %s\n", SDL_GetError());
		break;

		case SDL_EVENT_GAMEPAD_REMOVED:
		SDL_CloseGamepad(SDL_GetGamepadFromID(event.gdevice.which));
		break;

		case SDL_EVENT_GAMEPAD_BUTTON_DOWN:
		gPadPresses.push_back(event.gbutton.button);
		break;

		case SDL_EVENT_QUIT:
		ExitToShell();
	}
}

// GetMouse in 640x480 interface coordinates: the inverse of the letterbox above (PORTING.md sec. 6.4).
void Port_GetMouse(Point* mouseLoc)
{
	int				windowWidth,
					windowHeight;
	float			scale;

	Port_PollEvents();
	SDL_GetWindowSize(gSDLWindow, &windowWidth, &windowHeight);
	scale = SDL_min((float) windowWidth / kWindowWidth, (float) windowHeight / kWindowHeight);
	mouseLoc->h = (short) SDL_floorf((gMouseX - (windowWidth - kWindowWidth * scale) / 2) / scale);
	mouseLoc->v = (short) SDL_floorf((gMouseY - (windowHeight - kWindowHeight * scale) / 2) / scale);
}

// A click that starts and ends between two calls is still seen, once.
Boolean Port_Button()
{
	Boolean			down;

	Port_PollEvents();
	down = gMouseDown || gMousePressed;
	gMousePressed = false;
	return down;
}

// By the place of the key on the keyboard, whatever character it types.
Boolean Port_IsKeyDown(SDL_Scancode scancode)
{
	return gKeyDown[scancode];
}

// Takes the oldest key press. Returns false if there is none.
Boolean Port_GetKeyPress(SDL_KeyboardEvent* key)
{
	if(gKeyPresses.empty())
	return false;
	*key = gKeyPresses.front();
	gKeyPresses.pop_front();
	return true;
}

// Takes the oldest button press of the gamepads. Returns false if there is none.
Boolean Port_GetPadPress(Uint8* button)
{
	if(gPadPresses.empty())
	return false;
	*button = gPadPresses.front();
	gPadPresses.pop_front();
	return true;
}

// Mac virtual key code of the keys the menus test (Keys.h); the event's keyCode byte.
static UInt32 Port_MacKeyCode(SDL_Scancode scancode)
{
	switch(scancode) {
		case SDL_SCANCODE_RETURN: return keyReturn;
		case SDL_SCANCODE_KP_ENTER: return keyEnter;
		case SDL_SCANCODE_ESCAPE: return keyEscape;
		case SDL_SCANCODE_LEFT: return keyArrowLeft;
		case SDL_SCANCODE_RIGHT: return keyArrowRight;
		case SDL_SCANCODE_UP: return keyArrowUp;
		case SDL_SCANCODE_DOWN: return keyArrowDown;
		case SDL_SCANCODE_BACKSPACE: return keyBackSpace;
		case SDL_SCANCODE_TAB: return keyTab;
		case SDL_SCANCODE_SPACE: return keySpace;
		default: return 0xFF;
	}
}

// The keys that are down, by Mac key code, in the byte order of IsKeyDown (Keys.h). A key that Port_MacKeyCode does not
// know sets the unused code 0x7F, for the screens that any key ends. Scancodes after the right GUI key are not on a
// Mac keyboard (volume, media...).
void Port_GetKeys(KeyMap theKeys)
{
	int				i;
	UInt32			code;

	Port_PollEvents();
	memset(theKeys, 0, sizeof(KeyMap));
	for(i = 0; i <= SDL_SCANCODE_RGUI; ++i)
	if(gKeyDown[i]) {
		code = Port_MacKeyCode((SDL_Scancode) i) & 0x7F;
		((unsigned char*) theKeys)[code / 8] |= 1 << (code % 8);
	}
}

// Takes the oldest key press as a keyDown/autoKey event, with the key's character (SDL keycodes are ASCII for letters)
// and its Mac key code. The mask is ignored: the callers pass everyEvent. They call FlushEvents after each event: it is a
// no-op in Pomme, so that the presses that came with this one stay for the next calls.
Boolean OSEventAvail(SInt16 mask, EventRecord* theEvent)
{
	SDL_KeyboardEvent	key;

	Port_PollEvents();
	if(!Port_GetKeyPress(&key))
	return false;

	theEvent->what = key.repeat ? autoKey : keyDown;
	theEvent->message = (key.key & charCodeMask) | (Port_MacKeyCode(key.scancode) << 8);
	theEvent->when = TickCount();
	Port_GetMouse(&theEvent->where);
	theEvent->modifiers = 0;

	return true;
}
