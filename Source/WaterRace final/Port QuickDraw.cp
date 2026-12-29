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

// QuickDraw and Font Manager calls of the game that Pomme does not have, or does differently (PORTING.md sec. 5.3).

#include				<cstdio>
#include				<sstream>

#include				"Boot.h"
#include				"PommeGraphics.h"
#include				"WaterRace.h"

//ROUTINES:

// Text Engine draws one built-in font for every font spec: no font is installed, callers fall back to the spec's fontID.
void GetFNum(ConstStr255Param name, short* familyID)
{
	*familyID = 0;
}

// QuickDraw's Random: uniform in -32767..32767. The game set qd.randSeed from the clock: SDL_rand seeds itself, unless SDL_srand came first.
short Random(void)
{
	return (short) (SDL_rand(65535) - 32767);
}

// DrawPicture for Pomme pictures, scaled (nearest pixel) to dstRect and clipped to the current port.
void Port_DrawPicture(PicHandle myPicture, const Rect* dstRect)
{
	GrafPtr			port;
	PixMapHandle	pixMap;
	UInt32*			src;
	UInt32*			dst;
	int				portWidth,
					portHeight,
					srcWidth = (**myPicture).picFrame.right - (**myPicture).picFrame.left,
					srcHeight = (**myPicture).picFrame.bottom - (**myPicture).picFrame.top,
					dstWidth = dstRect->right - dstRect->left,
					dstHeight = dstRect->bottom - dstRect->top,
					x,
					y;

	if(dstWidth <= 0 || dstHeight <= 0)
	return;

	GetPort(&port);
	pixMap = GetGWorldPixMap((GWorldPtr) port);
	portWidth = (**pixMap).bounds.right - (**pixMap).bounds.left;
	portHeight = (**pixMap).bounds.bottom - (**pixMap).bounds.top;
	src = (UInt32*) (**myPicture).__pomme_pixelsARGB32;
	dst = (UInt32*) GetPixBaseAddr(pixMap);

	for(y = SDL_max(dstRect->top, 0); y < SDL_min(dstRect->bottom, portHeight); ++y)
	for(x = SDL_max(dstRect->left, 0); x < SDL_min(dstRect->right, portWidth); ++x)
	dst[y * portWidth + x] = src[(y - dstRect->top) * srcHeight / dstHeight * srcWidth + (x - dstRect->left) * srcWidth / dstWidth];

	DamagePortRegion(dstRect);
}

// A Picture followed by its ARGB32 pixels (A,R,G,B in memory), which the caller fills. Freed by DisposeHandle.
// Returns nil if picFrame cannot hold the size.
PicHandle Port_NewPicture(int width, int height)
{
	PicHandle		thePic;

	if(width <= 0 || width > 32767 || height <= 0 || height > 32767)
	return nil;

	thePic = (PicHandle) NewHandle(sizeof(Picture) + (size_t) width * height * 4);
	(**thePic).picSize = -1;
	SetRect(&(**thePic).picFrame, 0, 0, width, height);
	(**thePic).__pomme_pixelsARGB32 = (Ptr) *thePic + sizeof(Picture);

	return thePic;
}

// Pomme's GetPictureFromStream for a PICT held in memory (no 512-byte file header).
PicHandle Port_NewPictureFromPICT(Ptr data, long size)
{
	std::istringstream				stream(std::string(data, size));
	Pomme::Graphics::ARGBPixmap		pixmap;
	PicHandle						thePic;

	try {
		pixmap = Pomme::Graphics::ReadPICT(stream, false);
	}
	catch(const std::exception& e) {
		fprintf(stderr, "Boot: PICT not decoded (%s)\n", e.what());
		return nil;
	}

	thePic = Port_NewPicture(pixmap.width, pixmap.height);
	if(thePic == nil)
	return nil;
	BlockMove(pixmap.data.data(), (**thePic).__pomme_pixelsARGB32, pixmap.data.size());

	return thePic;
}

// Pomme's CopyBits damages the current port, not the destination: also damage the screen port when
// it is the destination, so the compositor uploads what was copied to the window.
#undef CopyBits	// Pomme's from here on
void Port_CopyBits(const PixMap* srcBits, PixMap* dstBits, const Rect* srcRect, const Rect* dstRect, short mode, void* maskRgn)
{
	CGrafPtr		screen = Pomme::Graphics::GetScreenPort();
	GrafPtr			savePort;

	CopyBits(srcBits, dstBits, srcRect, dstRect, mode, maskRgn);
	if(dstBits != GetPortBitMapForCopyBits(screen))
	return;

	GetPort(&savePort);
	SetPort(screen);
	DamagePortRegion(dstRect);
	SetPort(savePort);
}

Boolean PtInRect(Point pt, const Rect* r)
{
	return pt.h >= r->left && pt.h < r->right && pt.v >= r->top && pt.v < r->bottom;
}
