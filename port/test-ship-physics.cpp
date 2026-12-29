// The game, but in place of the intro it installs ships as Game_Start does, for test-ship-physics.py (#109): it loads the
// Practice Zone, then calls World_InstallShip for every file of "WaterRace Data/Test ships", in order of name.
// It prints for each, fields separated by tabs:
//   install FILE ERROR SHIPS           SHIPS: how many ships are in the race after it. Before it, there is none
//   param FILE NAME VALUE[,VALUE...]   if ERROR is 0: each parameter of the ship that the game reads
// After an error, it shows the message that Game_Start shows. It prints "done" at the end.
// These are the parameters after Physic_InitShip, which changes some of them. The difficulty is kDifficulty_Hard, the only one
// that leaves bot_Turn_Target alone.
// Linked with every game file but Demo.cp: this file defines what main.cp calls there.

#include "WaterRace.h"
#include "Data Files.h"
#include "Game.h"

#include <SDL3/SDL.h>

#include <algorithm>
#include <cstdio>
#include <filesystem>
#include <string>
#include <vector>

void Boot_GetWindowSize(int* width, int* height);

static void Print(double value) { printf("%.9g", value); }
static void Print(const Vector& v) { printf("%.9g,%.9g,%.9g", v.x, v.y, v.z); }

static void PrintParams(const char* file, const Data_ShipPhysicParameter& params)
{
#define PARAM(name) printf("param\t%s\t" #name "\t", file), Print(params.name), printf("\n")
	PARAM(propulsionType);
	PARAM(propulsionSteering);
	PARAM(turboSteering);
	PARAM(rudderType);
	PARAM(area_frontal);
	PARAM(area_lateral);
	PARAM(area_floor);
	PARAM(Cx_H);
	PARAM(Cx_L);
	PARAM(Cx_V);
	PARAM(Cw);
	PARAM(Cf);
	PARAM(archimedeCorrectionFactor_front);
	PARAM(archimedeCorrectionFactor_back);
	PARAM(area_rotationnal);
	PARAM(Cx_R);
	PARAM(mass);
	PARAM(inertia_roll);
	PARAM(inertia_pitch);
	PARAM(inertia_yaw);
	PARAM(power_Max);
	PARAM(power_Turbo);
	PARAM(power_MaxReverse);
	PARAM(power_ChangePerSec);
	PARAM(power_idle);
	PARAM(propulsion_position);
	PARAM(propulsion_MaxRotate);
	PARAM(propulsion_Angle);
	PARAM(turbo_position);
	PARAM(turbo_MaxRotate);
	PARAM(turbo_Angle);
	PARAM(propulsion_fakePosition);
	PARAM(rudder_position);
	PARAM(rudder_width);
	PARAM(rudder_MaxRotate);
	PARAM(rudder_fakePosition);
	PARAM(rudder_height);
	PARAM(stabilityCorrection);
	PARAM(turbo_duration);
	PARAM(power_MaxSoundPitchRatio);
	PARAM(turbo_SoundPitch);
	PARAM(wakeHalfWidth);
	PARAM(wakeMinDistance);
	PARAM(wakeLength);
	PARAM(wakeShipInWaterOffset);
	PARAM(wakePositionOffset);
	PARAM(wakeLifeTime);
	PARAM(bot_flags);
	PARAM(bot_Turn_Target);
	PARAM(bot_Turn_TargetToleranceAngle);
	PARAM(bot_Turn_MinTargetAngle);
	PARAM(bot_Turn_Max);
	PARAM(bot_Turn_Opposite);
	PARAM(bot_Turn_MaxRotationSpeed);
	PARAM(bot_Power_Max);
	PARAM(bot_Power_Min);
	PARAM(bot_Power_LowPowerTurnAngle);
	PARAM(bot_Power_InAir);
	PARAM(bot_Turbo_TargetToleranceAngle);
	PARAM(bot_Turbo_MinDistance);
	PARAM(bot_Turbo_MaxAngle);
	PARAM(bot_Turbo_CollisionDistance);
	PARAM(bot_Turbo_CollisionAngle);
	PARAM(bot_Anticipation);
	PARAM(autoPilotThrottle);
	PARAM(power_MinSoundPitchRatio);
	PARAM(power_SoundVolume);
#undef PARAM
}

static void ExitOnError(OSErr theError, const char* what)
{
	if(theError == noErr)
	return;
	printf("%s: error %d\n", what, theError);
	fflush(stdout);
	_Exit(1);
}

OSErr Demo_PracticeFlyThrough()
{
	FSSpec						file;
	Point						size, offset = {0, 0};
	int							width, height;
	Vector						position = {0.0, 0.0, 0.0};
	std::vector<std::string>	names;

	gameConfig.gameMode = gameConfig.gameMode_save = kGameMode_Practice;
	gameConfig.gameSubMode = gameConfig.gameSubMode_save = kGameSubMode_None;
	gameConfig.terrainDifficulty = kDifficulty_Hard;
	gameConfig.playerCount = 1;
	gameConfig.playerList[0].shipTextureID = kNoID;

	Boot_GetWindowSize(&width, &height);
	size.h = width;
	size.v = height;
	ExitOnError(Infinity_GameInit(Get_GameEngine(), &worldState, size, offset), "Infinity_GameInit");
	ExitOnError(World_Load(worldState, &practiceTerrainData.fileSpec, kDifficulty_Hard, kNoFlyThrough), "World_Load");

	for(const auto& entry : std::filesystem::directory_iterator("WaterRace Data/Test ships"))
	names.push_back(entry.path().filename().string());
	std::sort(names.begin(), names.end());
	for(const std::string& name : names) {
		shipCount = 0;
		ExitOnError(FSMakeFSSpec(0, 0, (":WaterRace Data:Test ships:" + name).c_str(), &file), name.c_str());
		OSErr	theError = World_InstallShip(&file, &gameConfig.playerList[0], &position, 0.0);

		printf("install\t%s\t%d\t%ld\n", name.c_str(), theError, (long) shipCount);
		if(theError == noErr)
		PrintParams(name.c_str(), *shipList[0].params);
		fflush(stdout);
		if(theError != noErr)
		Wrapper_Error_Display(159, theError, nil, false);
	}
	printf("done\n");
	fflush(stdout);
	_Exit(0);	// not back to the main menu
}

OSErr Demo_Play()
{
	return Demo_PracticeFlyThrough();
}
