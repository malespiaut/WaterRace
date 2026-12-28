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


#include			<cstdio>
#include			<cstdlib>
#include			<string>

#include			<SDL3/SDL.h>

#include			"Boot.h"
#include			"Utilities/structpack.h"

//CONSTANTES:

#define			kError_ActionDataResType		'ErAc'
#define			kError_CodeDataResType			'ErCd'

#define			kError_ActionDataResID			150
#define			kError_CodeDataResID_Local		150

#define			kError_CodeDataResID_GlobalSystem		128
#define			kError_CodeDataResID_GlobalInfinity		129

//VARIABLES:

static std::string	paramTexts[4];

//ROUTINES:

//Linux port: these two read the big-endian resources, and return false at the end of the data
static Boolean Error_ReadShort(Ptr* thePtr, Ptr endPtr, short* value)
{
	if(endPtr - *thePtr < 2)
	return false;
	*value = UnpackI16BE(*thePtr);
	*thePtr += 2;
	
	return true;
}

static Boolean Error_ReadText(Ptr* thePtr, Ptr endPtr, Str255 text)
{
	long					size;
	
	if(*thePtr == endPtr)
	return false;
	size = *((unsigned char*) *thePtr) + 1;
	if(endPtr - *thePtr < size)
	return false;
	BlockMove(*thePtr, text, size);
	*thePtr += size;
	
	return true;
}

static Boolean Error_ParseErrorActionData(Ptr thePtr, long size, short actionID, OSErr errorID, Str255 actionText, Str255 solutionText)
{
	Ptr						endPtr = thePtr + size;
	short					numEntries,
							numSolutions,
							theID;
	Str255					theText;
	
	//Parse error data
	if(!Error_ReadShort(&thePtr, endPtr, &numEntries))
	return false;
	while(numEntries-- > 0) {
		if(!Error_ReadShort(&thePtr, endPtr, &theID) || !Error_ReadText(&thePtr, endPtr, theText)
			|| !Error_ReadShort(&thePtr, endPtr, &numSolutions))
		return false;
		
		//Check action ID
		if(theID == actionID) {
			//Copy text
			BlockMove(theText, actionText, sizeof(Str255));
			//Look for solution if any
			while(numSolutions-- > 0) {
				if(!Error_ReadShort(&thePtr, endPtr, &theID) || !Error_ReadText(&thePtr, endPtr, theText))
				return false;
				//Check error ID
				if(theID == errorID) {
					//Copy text
					BlockMove(theText, solutionText, sizeof(Str255));
					return true;
				}
			}
			
			return true;
		}
		
		//Skip solution text
		while(numSolutions-- > 0) {
			if(!Error_ReadShort(&thePtr, endPtr, &theID) || !Error_ReadText(&thePtr, endPtr, theText))
			return false;
		}
	}
	
	return false;
}

static Boolean Get_ActionText(short actionID, OSErr errorID, Str255 actionText, Str255 solutionText)
{
	Handle					data;
	Boolean					found;
	
	//Search local
	data = GetResource(kError_ActionDataResType, kError_ActionDataResID);
	if(ResError())
	return false;
	DetachResource(data);
	HLock(data);
	found = Error_ParseErrorActionData(*data, GetHandleSize(data), actionID, errorID, actionText, solutionText);
	DisposeHandle(data);
	
	return found;
}

static Boolean Error_ParseErrorCodeData(Ptr thePtr, long size, OSErr errorID, Str255 errorText, Str255 solutionText)
{
	Ptr						endPtr = thePtr + size;
	short					numEntries,
							theID;
	Str255					theText,
							theSolution;
	
	//Parse error data
	if(!Error_ReadShort(&thePtr, endPtr, &numEntries))
	return false;
	while(numEntries-- > 0) {
		if(!Error_ReadShort(&thePtr, endPtr, &theID) || !Error_ReadText(&thePtr, endPtr, theText)
			|| !Error_ReadText(&thePtr, endPtr, theSolution))
		return false;
		
		//Check error ID
		if(theID == errorID) {
			//Copy text
			if(errorText[0] == 0)
			BlockMove(theText, errorText, sizeof(Str255));
			//Copy text
			if(solutionText[0] == 0)
			BlockMove(theSolution, solutionText, sizeof(Str255));
			
			return true;
		}
	}
	
	return false;
}

static Boolean Get_ErrorText(OSErr errorID, Str255 errorText, Str255 solutionText)
{
	Handle					data;
	Boolean					found;
	
	//Search local
	data = GetResource(kError_CodeDataResType, kError_CodeDataResID_Local);
	if(ResError())
	return false;
	DetachResource(data);
	HLock(data);
	found = Error_ParseErrorCodeData(*data, GetHandleSize(data), errorID, errorText, solutionText);
	DisposeHandle(data);
	if(found)
	return true;
	
	//Search global - SYSTEM
	data = GetResource(kError_CodeDataResType, kError_CodeDataResID_GlobalSystem);
	if(ResError())
	return false;
	DetachResource(data);
	HLock(data);
	found = Error_ParseErrorCodeData(*data, GetHandleSize(data), errorID, errorText, solutionText);
	DisposeHandle(data);
	
	//Search global - INFINITY
	data = GetResource(kError_CodeDataResType, kError_CodeDataResID_GlobalInfinity);
	if(ResError())
	return false;
	DetachResource(data);
	HLock(data);
	found = Error_ParseErrorCodeData(*data, GetHandleSize(data), errorID, errorText, solutionText);
	DisposeHandle(data);
	
	return found;
}

//Linux port: the texts that replace ^0 to ^3. C strings in UTF-8, as FSSpec.cName
void ParamText(const char* param0, const char* param1, const char* param2, const char* param3)
{
	const char*				params[4] = {param0, param1, param2, param3};
	long					i;
	
	for(i = 0; i < 4; ++i)
	paramTexts[i] = params[i] != nil ? params[i] : "";
}

//Returns a text of the resources in UTF-8, with the texts of ParamText in it
static std::string Error_ConvertText(ConstStr255Param text)
{
	std::string				source(&text[1], (unsigned char) text[0]),
							result;
	char*					converted = SDL_iconv_string("UTF-8", "MACINTOSH", source.c_str(), source.size() + 1);
	size_t					i;
	
	if(converted != nil)
	source = converted;
	SDL_free(converted);
	
	for(i = 0; i < source.size(); ++i) {
		if(source[i] == '\r')
		result += '\n';
		else if(source[i] == '^' && i + 1 < source.size() && source[i + 1] >= '0' && source[i + 1] <= '3')
		result += paramTexts[source[++i] - '0'];
		else
		result += source[i];
	}
	
	return result;
}

void Error_Display(short actionID, OSErr errorID, ModalFilterProcPtr eventFilterProc, Boolean fatal)
{
	Str255					actionText,
							errorText,
							solutionText;
	std::string				message;
	
	//Find texts
	actionText[0] = 0;
	errorText[0] = 0;
	solutionText[0] = 0;
	
	Get_ActionText(actionID, errorID, actionText, solutionText);
	Get_ErrorText(errorID, errorText, solutionText);
	
	if(actionText[0] == 0)
	BlockMove("\021An error occured.", actionText, 18);
	if(errorText[0] == 0)
	BlockMove("\016Unknown error.", errorText, 15);
	
	message = Error_ConvertText(actionText) + "\n(" + std::to_string(errorID) + ": " + Error_ConvertText(errorText) + ")";
	if(solutionText[0])
	message += "\n\n" + Error_ConvertText(solutionText);
	
	//Display error dialog
	InitCursor();
	fprintf(stderr, "WaterRace: Action %d failed with error %d.%s\n%s\n", actionID, errorID, fatal ? " Quitting." : "", message.c_str());
	if(!SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, "WaterRace", message.c_str(), gSDLWindow))
	fprintf(stderr, "WaterRace: no message box (%s)\n", SDL_GetError());
	
	//Linux port: ExitToShell would report success
	if(fatal) {
		SDL_Quit();
		exit(1);
	}
}
