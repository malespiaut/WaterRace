#pragma once
// What Preferences.cp uses of InputSprocket: the dialog to choose the keys, before M4 (#7). ISpRoutines.cp defines it.
#include "Pomme.h"

typedef void (*ISpEventProcPtr)(unsigned long refCon);

OSStatus	ISpConfigure(ISpEventProcPtr eventProc);
