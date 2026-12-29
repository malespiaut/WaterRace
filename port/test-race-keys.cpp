// The game with more to look at in the Practice race, for test-race-keys.py (#77): five more ships without a driver, and the first
// location that has cameras in place of the Practice Zone, which has none. The keys, and all that they do, are the game's own.
// Linked with -Wl,--wrap=_Z8Game_Newv: Interface.cp calls the function below, which changes the race that Game_SetupLocal has set up.
// The variable TEST_RACE_LOCATION is the name of the location.

#include "WaterRace.h"
#include "Data Files.h"
#include "Game.h"

#include <cstdlib>
#include <cstring>

static const long kShips = 6;	// fewer than the keys 1 to 8

extern "C" OSErr __real__Z8Game_Newv();

extern "C" OSErr __wrap__Z8Game_Newv()
{
	const char* location = getenv("TEST_RACE_LOCATION");

	for(long i = 0; location != nullptr && i < coreData.terrainCount; ++i)
	if(strcmp(coreData.terrainList[i].fileSpec.cName, location) == 0)
	practiceTerrainData = coreData.terrainList[i];

	for(long i = 1; i < kShips; ++i) {
		PlayerConfiguration& player = gameConfig.playerList[i];
		player.shipID = coreData.shipList[i % coreData.shipCount].ID;
		player.shipTextureID = kNoID;
		player.shipPilotType = kPilot_RemoteOffLine;
	}
	gameConfig.playerCount = kShips;
	return __real__Z8Game_Newv();
}
