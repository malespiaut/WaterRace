// The game with eyes, for test-race.py (#76). Linked with -Wl,--wrap for the function below, which Game.cp calls in place of that of
// Drawing.cp:
// - each second of the race prints "race: TIME X Y Z SPEED", in 1/100 s, metres and metres per second;
// - the variable TEST_RACE_HIDE leaves one thing out of the pictures: "sky", "sea", "terrain", "ship" or "wake". The race goes on as
//   with it, so that the difference between two pictures of the same moment is the thing itself.
// Without the variable, the game is the original one.

#include "WaterRace.h"
#include "Game.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>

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
