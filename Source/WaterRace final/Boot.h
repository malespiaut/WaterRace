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

// What Boot.cp shares with the files of the Linux port next to it. What the game calls is in WaterRace.h.
#pragma once

#include				<SDL3/SDL.h>

#define					kDataFolderName				"WaterRace Data"
#define					kWindowWidth				640
#define					kWindowHeight				480

extern SDL_Window*		gSDLWindow;

Uint64 Port_GetTicksNS();
void Port_DelayNS(Uint64 duration);
void Port_PumpEvents();
Boolean Port_IsKeyDown(SDL_Scancode scancode);
Boolean Port_GetKeyPress(SDL_KeyboardEvent* key);
Boolean Port_GetPadPress(Uint8* button);
