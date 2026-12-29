// The game with a throttle and eyes, for test-race.py (#76). Linked with -Wl,--wrap for the two functions below, which Drivers Ship.cp
// and Game.cp call in place of those of ISpRoutines.cp and Drawing.cp:
// - the arrow keys of the script drive the ship. The game itself has no keyboard in the race before #77, and a ship that does not
//   move has no wake;
// - each second of the race prints "race: TIME X Y Z SPEED", in 1/100 s, metres and metres per second;
// - the variable TEST_RACE_HIDE leaves one thing out of the pictures: "sky", "sea", "terrain", "ship" or "wake". The race goes on as
//   with it, so that the difference between two pictures of the same moment is the thing itself.
// Without keys and without the variable, the game is the original one.

#include "WaterRace.h"
#include "Game.h"

#include <SDL3/SDL.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>

static bool gUp = false, gDown = false, gLeft = false, gRight = false;

// The test driver pushes the keys as events. A watch sees them whether the race reads the queue or not.
static bool WatchKeys(void*, SDL_Event* event)
{
	if(event->type == SDL_EVENT_KEY_DOWN || event->type == SDL_EVENT_KEY_UP)
	switch(event->key.scancode) {
		case SDL_SCANCODE_UP: gUp = event->key.down; break;
		case SDL_SCANCODE_DOWN: gDown = event->key.down; break;
		case SDL_SCANCODE_LEFT: gLeft = event->key.down; break;
		case SDL_SCANCODE_RIGHT: gRight = event->key.down; break;
		default: break;
	}
	return true;
}

// The game's own answer, if no arrow is down.
void Real_GetShipInput(float*, float*, Boolean*) __asm__("__real__Z26InputSprocket_GetShipInputPfS_Ph");
void Test_GetShipInput(float*, float*, Boolean*) __asm__("__wrap__Z26InputSprocket_GetShipInputPfS_Ph");

void Test_GetShipInput(float* deviceHPos, float* deviceVPos, Boolean* button)
{
	static const bool watching = SDL_AddEventWatch(WatchKeys, nullptr);

	(void) watching;
	Real_GetShipInput(deviceHPos, deviceVPos, button);
	if(gUp || gDown || gLeft || gRight) {
		*deviceHPos = (float) gRight - (float) gLeft;
		*deviceVPos = (float) gUp - (float) gDown;
		*button = false;
	}
}

void Real_DrawFrame(StatePtr) __asm__("__real_" "_Z10Draw_FrameP5State");
void Test_DrawFrame(StatePtr) __asm__("__wrap_" "_Z10Draw_FrameP5State");

void Test_DrawFrame(StatePtr state)
{
	static const char* const	hide = getenv("TEST_RACE_HIDE") != nullptr ? getenv("TEST_RACE_HIDE") : "";
	static unsigned long		nextPrint = 0;
	const long					meshes = theTerrain.meshCount, seas = theTerrain.seaCount, ships = shipCount;
	const float					skyHeight = theTerrain.skyHeight;

	if(gameConfig.gameMode == kGameMode_Practice && run && shipCount > 0 && state->frameTime >= nextPrint) {
		const Vector& position = shipList[0].megaObject.object.pos.w;

		fprintf(stderr, "race: %lu %.3f %.3f %.3f %.3f\n", (unsigned long) state->frameTime, position.x, position.y, position.z,
			shipList[0].player->speed);
		nextPrint = state->frameTime - state->frameTime % 100 + 100;
	}

	if(strcmp(hide, "sky") == 0)
	theTerrain.skyHeight = 1e6;	// beyond the clipping distance
	else if(strcmp(hide, "sea") == 0)
	theTerrain.seaCount = 0;
	else if(strcmp(hide, "terrain") == 0)
	theTerrain.meshCount = 0;
	else if(strcmp(hide, "ship") == 0)
	shipCount = 0;
	else if(strcmp(hide, "wake") == 0)
	for(long i = 0; i < shipCount; ++i) {
		memset(shipList[i].wakeTime, 0, sizeof(shipList[i].wakeTime));	// too old to be drawn
		shipList[i].wakeLastPosition = shipList[i].megaObject.object.pos.w;	// too near to make another
	}
	Real_DrawFrame(state);
	theTerrain.meshCount = meshes;
	theTerrain.seaCount = seas;
	theTerrain.skyHeight = skyHeight;
	shipCount = ships;
}
