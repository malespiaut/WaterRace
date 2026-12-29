// The game without the race itself (#75), for test-browser.py. Linked with -Wl,--wrap=_Z8Game_Newv: Interface.cp calls the
// function below in place of the Game_New of Game.cp. It prints the game that Game_SetupLocal has set up, then goes back to the
// Browser as after a race: "Game_New: mode Prtc, 1 player(s), character SkBb, ship AbCd".

#include "WaterRace.h"
#include "Game.h"

static void PrintType(const char* label, OSType type)
{
	fprintf(stderr, "%s %c%c%c%c", label, (char) (type >> 24), (char) (type >> 16), (char) (type >> 8), (char) type);
}

extern "C" OSErr __wrap__Z8Game_Newv()
{
	PrintType("Game_New: mode", gameConfig.gameMode);
	fprintf(stderr, ", %ld player(s)", (long) gameConfig.playerCount);
	PrintType(", character", gameConfig.playerList[0].characterID);
	PrintType(", ship", gameConfig.playerList[0].shipID);
	fprintf(stderr, "\n");
	return noErr;
}
