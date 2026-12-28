// The game with another intro (#47, #88): it flies once along the Practice Zone's own camera path ('flth', fly ID kNoID, as the
// Browser preview plays it), full window, then goes on to the main menu. test-screens.py plays it with a test script, which
// waits for the screen "fly-through". Linked with every game file but Demo.cp: this file defines what main.cp calls there.

#include "WaterRace.h"
#include "Clock.h"
#include "Model Animation Utils.h"
#include "Data Files.h"
#include "Drivers.h"
#include "Game.h"
#include "Interface.h"
#include "Local ColorGamma.h"

void Boot_GetWindowSize(int* width, int* height);

OSErr Demo_PracticeFlyThrough()
{
	OSErr	theError;
	FSSpec	practiceFile;
	Point	size, offset = {0, 0};
	int		width, height;

	gameConfig.gameMode = gameConfig.gameMode_save = kGameMode_Demo;
	gameConfig.gameSubMode = gameConfig.gameSubMode_save = kGameSubMode_None;
	gameConfig.startTime = 0;

	Boot_GetWindowSize(&width, &height);
	size.h = width;
	size.v = height;
	theError = Infinity_GameInit(Get_GameEngine(), &worldState, size, offset, true);
	if(theError)
	return theError;

	practiceFile.vRefNum = coreFolder.vRefNum;
	practiceFile.parID = coreFolder.parID;
	GetIndString(practiceFile.cName, folderFileNameResID, filePractice);
	theError = World_Load(worldState, &practiceFile, kDifficulty_Easy, kNoID);
	if(theError)
	return theError;

	// shortcut: no World_InstallAudio, the ambient sounds (absd) still read raw; install them with the audio work (P5)
	Set1MonitorState(mainGDHandle, mainGamma);	// Screen_Init faded to black
	RClock_SetTime(0);
	World_Prepare();
	DriverCamera_FlyThrough_Init();
	Port_ScreenReady("fly-through");

	while((long) (RClock_GetTime() - theTerrain.animStartTime) < flyThroughCameraAnimation->endTime) {
		worldState->lastFrameTime = worldState->frameTime;
		worldState->frameTime = RClock_GetTime();
		Anim_Run(&theTerrain, worldState->frameTime);
		World_UpdateSea();
		DriverCamera_FlyThrough_Callback();
		Draw_Frame(worldState);
	}

	World_Unload();
	return noErr;
}

OSErr Demo_Play()
{
	return Demo_PracticeFlyThrough();
}
