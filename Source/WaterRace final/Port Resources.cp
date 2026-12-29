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

// Resource Manager and File Manager calls of the game that Pomme does not have, or does differently (PORTING.md sec. 5.3).

#include				<cstdio>
#include				<cstring>
#include				<vector>
#include				<map>
#include				<algorithm>
#include				<strings.h>
#include				<sys/stat.h>

#include				"Boot.h"
#include				"PommeFiles.h"
#include				"WaterRace.h"
#include				"Data Files.h"
#include				"Interface.h"

#include				"stb_image.h"	// implementation in port/TextureLoader.cpp

//ROUTINES:

// Loads a PNG file as a Pomme picture. Returns nil if it is missing, damaged or too large.
PicHandle Port_NewPictureFromPNG(const char* path)
{
	int				width,
					height,
					i;
	unsigned char*	rgba;
	PicHandle		thePic;
	unsigned char*	dst;

	rgba = stbi_load(path, &width, &height, nil, 4);
	if(rgba == nil)
	return nil;

	thePic = Port_NewPicture(width, height);
	if(thePic == nil) {
		stbi_image_free(rgba);
		return nil;
	}
	dst = (unsigned char*) (**thePic).__pomme_pixelsARGB32;
	for(i = 0; i < width * height; ++i) {
		dst[i * 4 + 0] = rgba[i * 4 + 3];
		dst[i * 4 + 1] = rgba[i * 4 + 0];
		dst[i * 4 + 2] = rgba[i * 4 + 1];
		dst[i * 4 + 3] = rgba[i * 4 + 2];
	}
	stbi_image_free(rgba);

	return thePic;
}

// Loads "WaterRace Data/Interface PNG/<id>.png" (tools/convert_interface.py). Returns nil if missing.
static PicHandle Boot_LoadInterfacePNG(SInt16 theID)
{
	char			path[64];

	snprintf(path, sizeof(path), kDataFolderName "/Interface PNG/%d.png", theID);
	return Port_NewPictureFromPNG(path);
}

// shortcut: searches every open resource file, not only the current one; upgrade if a second
// resource file is ever opened at the same time.
// Interface PICTs come from their converted PNGs (PORTING.md sec. 5.3): Pomme can't decode all of them.
// 'Btns' (ButtonList, all shorts) and 'FtDf' (TE_ResFontDefinition) are swapped from big-endian here: every
// caller detaches them right away, so each load is a fresh copy, swapped once.
Handle Get1Resource(ResType theType, SInt16 theID)
{
	PicHandle		thePic;
	Handle			theResource;
	SInt16*			data;
	long			i;
	TE_ResFontDefinitionPtr	fontDef;
	TE_ResFontSpecPtr		spec;

	if(theType == 'PICT' && CurResFile() == interfaceResFileID && (thePic = Boot_LoadInterfacePNG(theID)) != nil)
	return (Handle) thePic;

	theResource = GetResource(theType, theID);
	if(theType == kButtonsResType && theResource != nil) {
		data = (SInt16*) *theResource;
		for(i = 0; i < GetHandleSize(theResource) / 2; ++i)
		data[i] = SDL_Swap16BE(data[i]);
	}
	if(theType == kTE_FontResSpecID && theResource != nil) {
		fontDef = (TE_ResFontDefinitionPtr) *theResource;
		fontDef->fontSpecCount = SDL_Swap16BE(fontDef->fontSpecCount);
		for(i = 0; i < fontDef->fontSpecCount; ++i) {
			spec = &fontDef->fontSpecList[i];
			spec->fontSize = SDL_Swap16BE(spec->fontSize);
			spec->fontID = SDL_Swap16BE(spec->fontID);
			spec->colorRed = SDL_Swap16BE(spec->colorRed);
			spec->colorGreen = SDL_Swap16BE(spec->colorGreen);
			spec->colorBlue = SDL_Swap16BE(spec->colorBlue);
		}
	}

	return theResource;
}

// The 'clut' resource as is: Pomme's NewGWorld ignores it (every GWorld is ARGB32), the callers only release it.
CTabHandle GetCTable(short ctID)
{
	return (CTabHandle) GetResource('clut', ctID);
}

// GetIndString with a Pascal string out: GetIndString is Pomme's GetIndStringC (C string) everywhere else.
void GetIndStringP(Str255 theString, short strListID, short index)
{
	size_t			length;

	GetIndStringC(theString, strListID, index);
	length = strlen(theString);
	memmove(theString + 1, theString, length);
	theString[0] = length;
}

// fileName is a C string: the callers get it from GetIndString, which is GetIndStringC here.
short HOpenResFile(short vRefNum, long dirID, ConstStr255Param fileName, SInt8 permission)
{
	FSSpec			spec;

	if(FSMakeFSSpec(vRefNum, dirID, (const char*) fileName, &spec) != noErr)
	return -1;

	return FSpOpenResFile(&spec, permission);
}

// Host files are never aliases: checks that the spec exists and tells a folder (no data fork) from a file.
OSErr ResolveAliasFile(FSSpec* theSpec, Boolean resolveChains, Boolean* targetIsFolder, Boolean* wasAliased)
{
	FSSpec			spec;
	short			refNum;

	*wasAliased = false;
	if(FSMakeFSSpec(theSpec->vRefNum, theSpec->parID, theSpec->cName, &spec) != noErr)
	return fnfErr;

	*targetIsFolder = FSpOpenDF(&spec, fsRdPerm, &refNum) != noErr;
	if(!*targetIsFolder)
	FSClose(refNum);

	return noErr;
}

// Host path of a Pomme directory ID: 0 is the game root; the others are found by walking the data folder, as
// ScanForFolderAlias registers a folder (the parent ID of a file inside it). The build links to the folders.
static fs::path Port_DirectoryPath(long dirID)
{
	static std::map<long, fs::path>		paths;
	std::error_code						error;

	if(dirID == 0)
	return fs::current_path();
	if(paths.count(dirID) == 0)
	for(auto& entry : fs::recursive_directory_iterator(fs::current_path() / kDataFolderName, fs::directory_options::follow_directory_symlink, error))
	if(entry.is_directory())
	paths[Pomme::Files::HostPathToFSSpec(entry.path() / "_").parID] = entry.path();

	return paths.count(dirID) ? paths[dirID] : fs::path();
}

// Indexed catalog scan (ioFDirIndex > 0) of a host folder, in the Mac's case-insensitive name order.
// A folder reports ioFlAttrib 16 and its ID; a file reports type 'Meta' when it starts with the MetaFile
// version (0x0104), '????' otherwise. Resource forks (NAME.rsrc) are not entries. ioNamePtr gets a C
// string, as Pomme's FSSpec names: names over 31 characters (the HFS limit, Str31 buffers) are skipped.
OSErr PBGetCatInfo(CInfoPBRec* paramBlock, Boolean async)
{
	HFileInfo*					fpb = &paramBlock->hFileInfo;
	fs::path					folder = Port_DirectoryPath(fpb->ioDirID);
	std::vector<std::string>	names;
	std::error_code				error;
	unsigned char				header[2] = {0, 0};
	FILE*						file;

	if(folder.empty() || fpb->ioFDirIndex <= 0)
	return fnfErr;
	for(auto& entry : fs::directory_iterator(folder, error)) {
		std::string name = entry.path().filename().string();
		if(name[0] != '.' && name.size() <= 31 && entry.path().extension() != ".rsrc")
		names.push_back(name);
	}
	if(fpb->ioFDirIndex > (long) names.size())
	return fnfErr;
	std::sort(names.begin(), names.end(), [](const std::string& a, const std::string& b) { return strcasecmp(a.c_str(), b.c_str()) < 0; });

	fs::path path = folder / names[fpb->ioFDirIndex - 1];
	strcpy((char*) fpb->ioNamePtr, names[fpb->ioFDirIndex - 1].c_str());
	memset(&fpb->ioFlFndrInfo, 0, sizeof(fpb->ioFlFndrInfo));
	if(fs::is_directory(path)) {
		fpb->ioFlAttrib = 16;
		paramBlock->dirInfo.ioDrDirID = Pomme::Files::HostPathToFSSpec(path / "_").parID;
	}
	else {
		fpb->ioFlAttrib = 0;
		if((file = fopen(path.c_str(), "rb")) != nil) {
			fread(header, 1, sizeof(header), file);
			fclose(file);
		}
		fpb->ioFlFndrInfo.fdType = (header[0] == 0x01 && header[1] == 0x04) ? kMetaFileType : '????';
	}

	return noErr;
}

// The game calls this one only for the file ID of a pilot file, by its name (ioFDirIndex 0): the inode, which a copy does
// not share either.
OSErr PBGetCatInfoSync(CInfoPBRec* paramBlock)
{
	HFileInfo*					fpb = &paramBlock->hFileInfo;
	fs::path					folder = Port_DirectoryPath(fpb->ioDirID);
	struct stat					info;

	if(fpb->ioFDirIndex != 0)
	return paramErr;
	if(folder.empty() || stat((folder / (const char*) fpb->ioNamePtr).c_str(), &info) != 0 || !S_ISREG(info.st_mode))
	return fnfErr;
	fpb->ioDirID = info.st_ino;

	return noErr;
}
