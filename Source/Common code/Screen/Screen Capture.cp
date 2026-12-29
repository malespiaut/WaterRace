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


#include				<cstdio>

#include				"Screen Capture.h"

//ROUTINES:

//File: Port Screen.cp
SDL_Surface* Boot_CopyScreen();

//Copies what the screen shows. Returns nil if it can't.
SDL_Surface* Capture_VRAM()
{
	SDL_Surface*		thePic = Boot_CopyScreen();
	
	if(thePic == nil) {
		fprintf(stderr, "Screenshot: cannot read the screen\n");
		SysBeep(0);
	}
	
	return thePic;
}

OSErr Capture_WriteFile(SDL_Surface* pic, const char* path)
{
	if(!SDL_SaveBMP(pic, path)) {
		fprintf(stderr, "Screenshot: cannot write \"%s\" (%s)\n", path, SDL_GetError());
		SysBeep(0);
		return ioErr;
	}
	
	return noErr;
}
