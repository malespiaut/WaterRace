// The ship and location previews that the game keeps after its preload, for test-previews.py (#74). Runs the game's own
// Resolve_DataFolders and Preload_DataFolders on the data folder in the current directory, without a window, and draws every
// preview with DrawPicture as the Browser does. Prints one line for each:
//   preview SET KIND FILE ID WIDTH HEIGHT STATE        SET: core, addon or special (Preload_Core); fields separated by tabs
// STATE is "drawn", or why the preview can't be drawn: "nil", "raw PICT", "outside the page", "not all drawn".
// It writes the drawn pixels to OUT/SET-FILE-ID.rgb, and what Pomme decodes from the PICT in the MetaFile to
// OUT/SET-FILE-ID.pict.rgb, 3 bytes per pixel. No picture there: Pomme can't decode it.
// Usage: test-previews OUT

#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#define main WaterRace_Main
#include "Boot.cp"
#undef main

#include "MetaFile Utils.h"

static const short	kPageWidth = 640, kPageHeight = 480;	// the Browser's
static const short	kLeft = 30, kTop = 20;

static GWorldPtr	gPage;
static std::string	gOut;

static void WritePixels(const std::string& path, const std::vector<unsigned char>& pixels)
{
	FILE*			file = fopen(path.c_str(), "wb");

	if(file == nil || fwrite(pixels.data(), 1, pixels.size(), file) != pixels.size() || fclose(file) != 0) {
		perror(path.c_str());
		exit(1);
	}
}

// What DrawPicture leaves on a page filled with one byte
static std::vector<unsigned char> Draw(PicHandle picture, short width, short height, int fill)
{
	Rect						rect = {kTop, kLeft, (SInt16) (kTop + height), (SInt16) (kLeft + width)};
	unsigned char*				page = (unsigned char*) GetPixBaseAddr(GetGWorldPixMap(gPage));
	std::vector<unsigned char>	pixels;

	memset(page, fill, kPageWidth * kPageHeight * 4);
	DrawPicture(picture, &rect);
	for(int y = kTop; y < rect.bottom; ++y)
	for(int x = kLeft; x < rect.right; ++x) {
		unsigned char*	argb = page + (y * kPageWidth + x) * 4;
		pixels.insert(pixels.end(), argb + 1, argb + 4);
	}
	return pixels;
}

static const char* DrawPreview(PicHandle preview, const std::string& path, short* width, short* height)
{
	static const char			version2[] = {0x00, 0x11, 0x02, (char) 0xFF};	// a raw PICT has this after its frame
	std::vector<unsigned char>	pixels;

	*width = *height = 0;
	if(preview == nil || *preview == nil)
	return "nil";
	if(GetHandleSize((Handle) preview) >= 14 && memcmp((Ptr) *preview + 10, version2, sizeof version2) == 0)
	return "raw PICT";
	*width = (**preview).picFrame.right - (**preview).picFrame.left;
	*height = (**preview).picFrame.bottom - (**preview).picFrame.top;
	if(*width <= 0 || *height <= 0 || kLeft + *width > kPageWidth || kTop + *height > kPageHeight)
	return "outside the page";
	pixels = Draw(preview, *width, *height, 0x00);
	WritePixels(path + ".rgb", pixels);
	return pixels == Draw(preview, *width, *height, 0xFF) ? "drawn" : "not all drawn";
}

static void DumpOriginal(const FSSpec& spec, OSType id, const std::string& path)
{
	FSSpec						file = spec;
	MetaFile_ReferencePtr		reference;
	OSType						type = kSubTag_Image;
	Ptr							data;
	PicHandle					picture;

	if(MetaFile_Read_OpenFile(&file, &reference) != noErr) {
		fprintf(stderr, "cannot open %s again\n", spec.cName);
		exit(1);
	}
	if(MetaFile_Read_Data(reference, &type, kMetaFile_UseID, &data, &id) == noErr) {
		picture = Port_NewPictureFromPICT(data, GetPtrSize(data));
		if(picture != nil)
		WritePixels(path + ".pict.rgb", Draw(picture, (**picture).picFrame.right, (**picture).picFrame.bottom, 0));
		DisposePtr(data);
	}
	MetaFile_Read_CloseFile(reference);
}

template <class Entry> static void Dump(const char* set, const char* kind, const Entry& entry)
{
	const struct {const char* name; OSType id; PicHandle preview;} previews[] = {
		{"Enbl", kEnablePreviewID, entry.enablePreview}, {"Dsbl", kDisablePreviewID, entry.disablePreview}};

	for(auto& p : previews) {
		std::string	path = gOut + "/" + set + "-" + entry.fileSpec.cName + "-" + p.name;
		short		width,
					height;
		const char*	state = DrawPreview(p.preview, path, &width, &height);

		printf("preview\t%s\t%s\t%s\t%s\t%d\t%d\t%s\n", set, kind, entry.fileSpec.cName, p.name, width, height, state);
		DumpOriginal(entry.fileSpec, p.id, path);
	}
}

int main(int argc, char** argv)
{
	Rect			bounds = {0, 0, kPageHeight, kPageWidth};
	OSErr			theError;

	if(argc != 2) {
		fprintf(stderr, "usage: test-previews OUT\n");
		return 1;
	}
	gOut = argv[1];
	Pomme::Init();
	if(Boot_OpenAppResources() != noErr || (theError = Resolve_DataFolders()) != noErr) {
		fprintf(stderr, "no game data in the current directory\n");
		return 1;
	}
	theError = Preload_DataFolders();
	if(theError != noErr) {
		fprintf(stderr, "Preload_DataFolders: error %d\n", theError);
		return 1;
	}
	if(NewGWorld(&gPage, 32, &bounds, nil, nil, 0) != noErr)
	return 1;
	SetGWorld(gPage, nil);

	Dump("special", "location", practiceTerrainData);
	Dump("special", "location", leahTerrainData);
	Dump("special", "ship", leahShipData);
	for(auto& [set, data] : {std::pair<const char*, DataSet&>("core", coreData), {"addon", addOnData}}) {
		for(long i = 0; i < data.shipCount; ++i)
		Dump(set, "ship", data.shipList[i]);
		for(long i = 0; i < data.terrainCount; ++i)
		Dump(set, "location", data.terrainList[i]);
	}
	Preload_ReleaseMemory();
	printf("done\n");
	return 0;
}
