// The row profiles of text lines, for test-text.py (#94). Draws "gjpqy", whole and letter by letter, white on black, in every
// font definition ('FtDf') that a screen of the game loads, with every drawing function of Text Engine.cp. Prints one line each:
// "FTDF/SPEC SIZE FUNCTION TEXT: sum sum ...", the sum of the coverage (0 to 1) in each row of pixels.

#include <cstdio>
#include <cstring>
#include <unistd.h>

#define main WaterRace_Main
#include "Boot.cp"
#undef main

#include "Text Engine.h"

static const short	kWidth = 640, kHeight = 80, kTop = 20;
static const short	kNoClip = 30000;	// a fade this high is invisible in the first rows

extern short		interfaceResFileID;

int main()
{
	static const short	fontIDs[] = {128, 129, 130, 131, 133, 134};	// kFontDefID of the screens: Credits, New, Pilot, Score, Browser, Characters
	static const char*	texts[] = {"gjpqy", "g", "j", "p", "q", "y"};
	static const char*	functions[] = {"Line_Left", "Line_Centered", "Line_Right", "Text_Left", "FormattedText", "FormattedText_WithFade"};
	GWorldPtr			world;
	Rect				bounds = {0, 0, kHeight, kWidth};

	if(chdir(WATERRACE_ROOT) != 0) {
		perror(WATERRACE_ROOT);
		return 1;
	}
	Pomme::Init();
	interfaceResFileID = OpenResFile(":WaterRace Data:Interface");
	if(interfaceResFileID == -1 || NewGWorld(&world, 32, &bounds, nil, nil, 0) != noErr || TextEngine_Init(32, kWidth) != noErr) {
		fprintf(stderr, "cannot open Interface.rsrc, or no memory\n");
		return 1;
	}
	UseResFile(interfaceResFileID);
	PixMapPtr			pixMap = *GetGWorldPixMap(world);
	unsigned char*		pixels = (unsigned char*) GetPixBaseAddr(GetGWorldPixMap(world));
	long				rowBytes = pixMap->rowBytes & 0x3FFF;

	TextEngine_Settings_Margings(100, 500);
	for(short id : fontIDs) {
		TE_ResFontDefinitionHandle	fonts = (TE_ResFontDefinitionHandle) Get1Resource(kTE_FontResSpecID, id);
		if(fonts == nil || (**fonts).fontSpecCount < 1) {
			fprintf(stderr, "no FtDf %d\n", id);
			return 1;
		}
		for(short i = 0; i < (**fonts).fontSpecCount; ++i)
		for(int function = 0; function < 6; ++function)
		for(const char* text : texts) {
			TE_FontSpec		spec = {(**fonts).fontSpecList[i].fontID, (**fonts).fontSpecList[i].fontSize, (**fonts).fontSpecList[i].fontStyle, 0xFFFFFF};
			Point			destPoint = {kTop, 300};	// v, h
			short			length = strlen(text);
			char			tagged[16];

			snprintf(tagged, sizeof tagged, "<L1>%s", text);
			memset(pixels, 0, rowBytes * kHeight);
			TextEngine_Settings_Clipping(0, function == 5 ? kNoClip : kHeight);
			TextEngine_Settings_Text(spec.fontNum, spec.fontSize, spec.fontStyle);
			switch(function) {
				case 0: TextEngine_DrawLine_Left((Ptr) text, length, spec.fontColor, pixMap, destPoint); break;
				case 1: TextEngine_DrawLine_Centered((Ptr) text, length, spec.fontColor, pixMap, destPoint); break;
				case 2: TextEngine_DrawLine_Right((Ptr) text, length, spec.fontColor, pixMap, destPoint); break;
				case 3: TextEngine_DrawText_Left((Ptr) text, length, spec.fontColor, pixMap, destPoint); break;
				case 4: TextEngine_DrawFormattedText(tagged, length + 4, &spec, pixMap, destPoint); break;
				case 5: TextEngine_DrawFormattedText_WithFade(tagged, length + 4, &spec, pixMap, destPoint, kNoClip); break;
			}
			printf("%d/%d %d %s %s:", id, i + 1, spec.fontSize, functions[function], text);
			for(int y = 0; y < kHeight; ++y) {
				long		sum = 0;
				for(int x = 0; x < kWidth; ++x)
				sum += pixels[y * rowBytes + x * 4 + 1];	// red
				printf(" %.3f", sum / 255.0);
			}
			printf("\n");
		}
	}
	return 0;
}
