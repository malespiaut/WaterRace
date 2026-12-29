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


#include				<InputSprocket.h>

#include				"Boot.h"
#include				"WaterRace.h"
#include				"Strings.h"
#include				"Preferences.h"
#include				"Game.h"
#include				"Drivers.h"
#include				"ISpRoutines.h"

#include				"Infinity Audio Engine.h"

#if __USE_AUDIO_CD_TRACKS__
#include				"Audio CD.h"
#elif __USE_AUDIO_FILES__
#include				"QDesign Player.h"
#endif

//CONSTANTES:

#define					kVolume_Step				16
#define					kVolume_Max					255

enum
{
	kShip_Turbo = 0,
	kShip_Left,
	kShip_Right,
	kShip_Down,
	kShip_Up,
	kShip_NumNeeds
};

enum
{
	kGame_ShipDrop = 0,
	kGame_Escape,
	kGame_Camera_Follow,
	kGame_Camera_Head,
	kGame_Camera_Onboard,
	kGame_Camera_Track,
	kGame_Camera_Terrain,
	kGame_Target_Local,
	kGame_Target_1,
	kGame_Target_2,
	kGame_Target_3,
	kGame_Target_4,
	kGame_Target_5,
	kGame_Target_6,
	kGame_Target_7,
	kGame_Target_8,
	kGame_TakeScreenshot,
	kGame_MusicVolumeDown,
	kGame_MusicVolumeUp,
	kGame_FXVolumeDown,
	kGame_FXVolumeUp,
	kGame_NumNeeds
};

#define					kNumNeeds					(kShip_NumNeeds + kGame_NumNeeds)

//VARIABLES:

//Linux port: the default keys of ISpRoutines.r, by their place on the keyboard
static const SDL_Scancode		theElements[] = {
									SDL_SCANCODE_SPACE,		//kShip_Turbo
									SDL_SCANCODE_LEFT,		//kShip_Left
									SDL_SCANCODE_RIGHT,		//kShip_Right
									SDL_SCANCODE_DOWN,		//kShip_Down
									SDL_SCANCODE_UP,		//kShip_Up
									SDL_SCANCODE_TAB,		//kGame_ShipDrop
									SDL_SCANCODE_ESCAPE,	//kGame_Escape
									SDL_SCANCODE_F1,		//kGame_Camera_Follow
									SDL_SCANCODE_F2,		//kGame_Camera_Head
									SDL_SCANCODE_F3,		//kGame_Camera_Onboard
									SDL_SCANCODE_F4,		//kGame_Camera_Track
									SDL_SCANCODE_F5,		//kGame_Camera_Terrain
									SDL_SCANCODE_0,			//kGame_Target_Local
									SDL_SCANCODE_1,			//kGame_Target_1
									SDL_SCANCODE_2,			//kGame_Target_2
									SDL_SCANCODE_3,			//kGame_Target_3
									SDL_SCANCODE_4,			//kGame_Target_4
									SDL_SCANCODE_5,			//kGame_Target_5
									SDL_SCANCODE_6,			//kGame_Target_6
									SDL_SCANCODE_7,			//kGame_Target_7
									SDL_SCANCODE_8,			//kGame_Target_8
									SDL_SCANCODE_BACKSPACE,	//kGame_TakeScreenshot
									SDL_SCANCODE_F9,		//kGame_MusicVolumeDown
									SDL_SCANCODE_F10,		//kGame_MusicVolumeUp
									SDL_SCANCODE_F11,		//kGame_FXVolumeDown
									SDL_SCANCODE_F12		//kGame_FXVolumeUp
								};
static_assert(sizeof(theElements) / sizeof(theElements[0]) == kNumNeeds, "one key for each need");

//FONCTIONS:

//Linux port: no dialog to choose the keys before M4 (#7)
OSStatus ISpConfigure(ISpEventProcPtr eventProc)
{
	return unimpErr;
}

//Linux port: Port Events.cp keeps the state of the keys at all times. Nothing to start or stop here.

OSErr InputSprocket_Init()
{
	return noErr;
}

void InputSprocket_Quit()
{
}

OSErr InputSprocket_Prepare()
{
	return noErr; //Port_ScreenReady drops the keys that were pressed before the race
}

void InputSprocket_Finished()
{
}

void InputSprocket_GetShipInput(float* deviceHPos, float* deviceVPos, Boolean* button)
{
	*deviceHPos = (float) Port_IsKeyDown(theElements[kShip_Right]) - (float) Port_IsKeyDown(theElements[kShip_Left]);
	*deviceVPos = (float) Port_IsKeyDown(theElements[kShip_Up]) - (float) Port_IsKeyDown(theElements[kShip_Down]);
	*button = Port_IsKeyDown(theElements[kShip_Turbo]);
}

void InputSprocket_HandleGameInput()
{
	SDL_KeyboardEvent	theEvent;
	long				need,
						num;
	
	//Read the next press of a game key, if any
	do {
		if(!Port_GetKeyPress(&theEvent))
		return;
		for(need = 0; need < kGame_NumNeeds; ++need)
		if(theElements[kShip_NumNeeds + need] == theEvent.scancode)
		break;
	} while(theEvent.repeat || (need == kGame_NumNeeds));
	
	//Dispatch event
	switch(need) {
		
		case kGame_ShipDrop:
		if((gameConfig.gameMode == kGameMode_Replay) || (localShip == nil))
		break;
		Physic_DropShip(localShip, localShip->lastCheckPoint, kString_Drop_Manual);
		break;
		
		case kGame_Escape:
		if((gameConfig.gameMode == kGameMode_Replay) || (gameConfig.gameMode == kGameMode_Practice) || (localShip && !localShip->player->finished))
		run = false;
		else
		forceQuit = true;
		break;
		
		case kGame_Camera_Follow:
		if(!shipCount)
		break;
		if(gameConfig.gameMode == kGameMode_Replay)
		DriverCamera_Chase_Init();
		else
		DriverCamera_Follow_Init();
		break;
		
		case kGame_Camera_Head:
		if(!shipCount || (cameraTargetShip->headShape == nil))
		break;
		DriverCamera_PilotHead_Init();
		break;
		
		case kGame_Camera_Onboard:
		if(!shipCount || !cameraTargetShip->megaObject.cameraCount)
		break;
		DriverCamera_OnBoard_Init();
		break;
		
		case kGame_Camera_Track:
		if(!shipCount)
		break;
		DriverCamera_Track_Init();
		break;
		
		case kGame_Camera_Terrain:
		if(!shipCount || !theTerrain.cameraCount)
		break;
		DriverCamera_TV_Init();
		break;
		
		case kGame_TakeScreenshot:
		Take_ScreenShot();
		break;
		
		case kGame_Target_Local:
		case kGame_Target_1:
		case kGame_Target_2:
		case kGame_Target_3:
		case kGame_Target_4:
		case kGame_Target_5:
		case kGame_Target_6:
		case kGame_Target_7:
		case kGame_Target_8:
		if(!shipCount)
		break;
		if(need == kGame_Target_Local) {
			if(localShip == nil)
			break;
			
			num = localShip->shipNum;
		}
		else {
			num = need - kGame_Target_1;
			if(num >= shipCount)
			num = shipCount - 1;
		}
		switch(cameraMode) {
			
			case kCameraMode_Follow:
			case kCameraMode_Chase:
			case kCameraMode_Track:
#if !__TV_TARGET_FIRST__
			case kCameraMode_TV:
#endif
			cameraTargetShip = &shipList[num];
			break;
			
			case kCameraMode_Head:
			if(shipList[num].headShape != nil)
			cameraTargetShip = &shipList[num];
			break;
			
			case kCameraMode_OnBoard:
			if(shipList[num].megaObject.cameraCount) {
				cameraMode = 0; //Hack
				cameraTargetShip = &shipList[num];
				DriverCamera_OnBoard_Init();
			}
			break;
			
			/*case kCameraMode_FlyThrough:
			case kCameraMode_Fake:
			
			break;*/
			
		}
		break;
		
		case kGame_MusicVolumeDown:
		if(thePrefs.musicVolume > kVolume_Step)
		thePrefs.musicVolume -= kVolume_Step;
		else
		thePrefs.musicVolume = 0;
#if __USE_AUDIO_CD_TRACKS__
		AudioCD_SetVolume(thePrefs.musicVolume, thePrefs.musicVolume);
#elif __USE_AUDIO_FILES__
		QDPlayer_Volume(thePrefs.musicVolume);
#endif
		break;
		
		case kGame_MusicVolumeUp:
		if(thePrefs.musicVolume < kVolume_Max - kVolume_Step)
		thePrefs.musicVolume += kVolume_Step;
		else
		thePrefs.musicVolume = kVolume_Max;
#if __USE_AUDIO_CD_TRACKS__
		AudioCD_SetVolume(thePrefs.musicVolume, thePrefs.musicVolume);
#elif __USE_AUDIO_FILES__
		QDPlayer_Volume(thePrefs.musicVolume);
#endif
		break;
		
		case kGame_FXVolumeDown:
		if(thePrefs.soundFXVolume > kVolume_Step)
		thePrefs.soundFXVolume -= kVolume_Step;
		else
		thePrefs.soundFXVolume = 0;
		InfinityAudio_Volume(thePrefs.soundFXVolume);
		break;
		
		case kGame_FXVolumeUp:
		if(thePrefs.soundFXVolume < kVolume_Max - kVolume_Step)
		thePrefs.soundFXVolume += kVolume_Step;
		else
		thePrefs.soundFXVolume = kVolume_Max;
		InfinityAudio_Volume(thePrefs.soundFXVolume);
		break;
		
	}
}
