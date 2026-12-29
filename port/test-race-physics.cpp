// The game, but in place of the intro it puts a ship in a race where a player can hardly steer it, for test-race.py --physics (#76):
// - past each edge and corner of the terrain, by 1 m to 1000 km. No memory can be read before or after the collision map: it lies
//   between two unreadable regions. Then the race puts the ship back on the track;
// - against a model, a wall, a moving model and another ship, and on a bonus, when no sound was loaded. It must still bounce, and
//   take the bonus.
// Prints one line "FAIL: ..." per failure, then "done". A crash prints what the ship was doing. The exit code is 0 or 1.
// Linked with every game file but Demo.cp: this file defines what main.cp calls there.

#include "WaterRace.h"
#include "Data Files.h"
#include "Drivers.h"
#include "Game.h"
#include "Infinity Terrain.h"

#include <algorithm>
#include <cmath>
#include <csignal>
#include <cstdio>
#include <cstring>
#include <sys/mman.h>
#include <unistd.h>

void Boot_GetWindowSize(int* width, int* height);

static const float kSpeed = 25, kHeard = 10;	// m/s: a slower collision has no sound
static const size_t kGuard = (size_t) 1 << 40;	// more than the collision map would need for the farthest ship

static char gDoing[200] = "start";
static int gFailures = 0;

static void Expect(bool ok, const char* message)
{
	if(ok)
	return;
	++gFailures;
	printf("FAIL: %s: %s\n", gDoing, message);
	fflush(stdout);
}

static void Crashed(int)
{
	static const char message[] = ": the game crashed\n";

	(void) !write(STDOUT_FILENO, "FAIL: ", 6);
	(void) !write(STDOUT_FILENO, gDoing, strlen(gDoing));
	(void) !write(STDOUT_FILENO, message, sizeof(message) - 1);
	_exit(1);
}

static void ExitOnError(OSErr theError, const char* what)
{
	if(theError == noErr)
	return;
	printf("FAIL: %s gives error %d\n", what, theError);
	fflush(stdout);
	_Exit(1);
}

// Moves the collision map between two regions that nothing may read.
static void GuardCollisionMap()
{
	const size_t page = sysconf(_SC_PAGESIZE), size = collisionMapWidth * collisionMapHeight * sizeof(CollisionTile);
	const size_t room = (size + page - 1) / page * page;

	char* memory = (char*) mmap(nullptr, 2 * kGuard + room, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
	ExitOnError(memory == MAP_FAILED || mprotect(memory + kGuard, room, PROT_READ | PROT_WRITE) != 0, "the guarded memory");
	char* map = memory + kGuard + (room - size);	// the end is exact: an index one past the last tile is a crash
	memcpy(map, collisionMap, size);
	collisionMap = (CollisionTilePtr) map;
}

// Puts the ship on the water, heading along (x, z), at kSpeed.
static void Place(ExtendedShipPtr ship, float x, float z, float directionX, float directionZ)
{
	MatrixPtr m = &ship->megaObject.object.pos;

	m->x = {directionZ, 0, -directionX};
	m->y = {0, 1, 0};
	m->z = {directionX, 0, directionZ};
	m->w = {x, 0, z};
	ship->dynamics.velocityG = {directionX * kSpeed, 0, directionZ * kSpeed};
	ship->dynamics.rotationspeedL = {0, 0, 0};
	ship->dynamics.motorPower = ship->dynamics.targetPower = ship->params->power_idle;
	ship->dynamics.collisionSoundTime = 0;
	ship->motorStartTime = 0;
}

static bool IsFinite(const Vector& v) { return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); }

static void CheckEdges(ExtendedShipPtr ship)
{
	const float middleX = (terrain_MinX + terrain_MaxX) / 2, middleZ = (terrain_MinZ + terrain_MaxZ) / 2;
	const Vector& position = ship->megaObject.object.pos.w;

	for(float distance : {1.f, 20.f, 1000.f, 1e6f})
	for(int sideX = -1; sideX <= 1; ++sideX)
	for(int sideZ = -1; sideZ <= 1; ++sideZ) {
		if(sideX == 0 && sideZ == 0)
		continue;
		snprintf(gDoing, sizeof(gDoing), "a ship %g m past the edge of the terrain (x %+d, z %+d)", distance, sideX, sideZ);
		Place(ship, sideX < 0 ? terrain_MinX - distance : sideX > 0 ? terrain_MaxX + distance : middleX,
			sideZ < 0 ? terrain_MinZ - distance : sideZ > 0 ? terrain_MaxZ + distance : middleZ, sideX, sideZ);
		const Vector before = position;
		for(unsigned long time = worldState->frameTime; time < worldState->frameTime + 10; ++time)
		Physic_UpdateShip(ship, time);
		Expect(IsFinite(position), "it is nowhere");
		// kSpeed for 0.1 s. A float has steps of 0.06 m at 1000 km
		Expect(std::fabs(position.x - before.x - sideX * 2.5) < 1 && std::fabs(position.z - before.z - sideZ * 2.5) < 1, "it does not go on");
		Physic_UpdateShip_Start(ship);
		Expect(position.x >= border_MinX && position.x <= border_MaxX && position.z >= border_MinZ && position.z <= border_MaxZ,
			"the race does not put it back on the track");
	}
}

// Sends the ship to a point from eight sides. Returns how often a collision changes its velocity at once, by this part of its speed.
// A model or a wall sends it back, with 15% of its speed: 1.15. Another ship takes half of it.
static int Shoot(ExtendedShipPtr ship, float x, float z, float distance, float change = 1)
{
	int bounces = 0;

	for(int i = 0; i < 8; ++i) {
		const float directionX = std::cos(i * M_PI / 4), directionZ = std::sin(i * M_PI / 4);
		Place(ship, x - directionX * distance, z - directionZ * distance, directionX, directionZ);
		for(unsigned long time = worldState->frameTime; time < worldState->frameTime + 2 * distance / kSpeed * kTimeUnit; ++time) {
			const Vector before = ship->dynamics.velocityG;
			Physic_UpdateShip(ship, time);
			const Vector& after = ship->dynamics.velocityG;
			const float speed = std::hypot(before.x, before.z);
			if(speed > kHeard && std::hypot(after.x - before.x, after.z - before.z) > change * speed) {
				++bounces;
				break;
			}
		}
	}
	return bounces;
}

static void CheckCollisions(ExtendedShipPtr ship)
{
	const long tiles = collisionMapWidth * collisionMapHeight, enclosures = theTerrain.enclosureCount, anims = theTerrain.animCount;
	int bounces = 0;

	for(Handle& sound : gameFXSounds)
	sound = nil;

	strcpy(gDoing, "a collision with a model, without sounds");
	theTerrain.enclosureCount = theTerrain.animCount = 0;
	for(long i = 0; i < tiles && bounces == 0; ++i)
	for(long j = 0; j < collisionMap[i].referenceCount && bounces == 0; ++j) {
		const Vector& position = collisionMap[i].referenceList[j]->pos.w;
		bounces = Shoot(ship, position.x, position.z, 20);
	}
	Expect(bounces > 0, "the ship goes through every model");

	for(long i = 0; i < tiles; ++i)
	collisionMap[i].referenceCount = 0;

	strcpy(gDoing, "a collision with a wall, without sounds");
	theTerrain.enclosureCount = enclosures;
	bounces = 0;
	for(long i = 0; i < enclosures && bounces == 0; ++i) {
		const CollisionEnclosure& enclosure = *theTerrain.enclosureList[i];
		const float width = enclosure.bounding_max_x - enclosure.bounding_min_x, depth = enclosure.bounding_max_z - enclosure.bounding_min_z;
		bounces = Shoot(ship, (enclosure.bounding_min_x + enclosure.bounding_max_x) / 2, (enclosure.bounding_min_z + enclosure.bounding_max_z) / 2,
			std::max(width, depth) / 2 + 20);
	}
	Expect(enclosures == 0 || bounces > 0, "the ship goes through every wall");
	printf("walls: %ld\n", enclosures);
	theTerrain.enclosureCount = 0;

	strcpy(gDoing, "a collision with a moving model, without sounds");
	theTerrain.animCount = anims;
	bounces = 0;
	long solid = 0;
	for(long i = 0; i < anims && bounces == 0; ++i)
	if(theTerrain.animList[i]->flags & kAnimFlag_CollisionDetection) {
		++solid;
		bounces = Shoot(ship, theTerrain.animList[i]->pos.w.x, theTerrain.animList[i]->pos.w.z, 20);
	}
	Expect(solid == 0 || bounces > 0, "the ship goes through every moving model");
	printf("moving models: %ld\n", solid);
	theTerrain.animCount = 0;

	strcpy(gDoing, "a collision with another ship, without sounds");
	Place(&shipList[1], 0, 0, 0, 1);
	Expect(Shoot(ship, 0, 0, 20, 0.3) > 0, "the ship goes through it");
}

static void CheckBonus(ExtendedShipPtr ship)
{
	strcpy(gDoing, "a bonus, without sounds");
	const unsigned long items = theTerrain.itemReferenceCount;
	printf("bonuses: %lu\n", items);
	if(items == 0)
	return;
	const Vector position = theTerrain.itemReferenceList[0].position;
	Place(ship, position.x, position.z, 0, 1);
	ship->megaObject.object.pos.w.y = position.y;
	Physic_UpdateShip_End(ship);
	Expect(theTerrain.itemReferenceCount != items, "the ship does not take it");
}

OSErr Demo_PracticeFlyThrough()
{
	Point	size, offset = {0, 0};
	int		width, height;
	Vector	position = {0.0, 0.0, 0.0};

	for(int crash : {SIGSEGV, SIGBUS, SIGFPE, SIGILL})
	signal(crash, Crashed);

	gameConfig.gameMode = gameConfig.gameMode_save = kGameMode_Practice;
	gameConfig.gameSubMode = gameConfig.gameSubMode_save = kGameSubMode_None;
	gameConfig.terrainDifficulty = kDifficulty_Easy;
	gameConfig.startTime = 0;
	gameConfig.playerCount = 2;

	Boot_GetWindowSize(&width, &height);
	size.h = width;
	size.v = height;
	ExitOnError(Infinity_GameInit(Get_GameEngine(), &worldState, size, offset), "Infinity_GameInit");
	ExitOnError(World_Load(worldState, &practiceTerrainData.fileSpec, kDifficulty_Easy, kNoFlyThrough), "World_Load");
	for(long i = 0; i < 2; ++i) {
		gameConfig.playerList[i].shipTextureID = kNoID;
		gameConfig.playerList[i].shipPilotType = kPilot_Local;
		ExitOnError(World_InstallShip(&GetShipData_ByID(&coreData, 'Frm1')->fileSpec, &gameConfig.playerList[i], &position, 0.0), "World_InstallShip");
		// The edges and the walls are for one ship: the other is far above
		shipList[i].megaObject.object.pos.w.y = 1000;
	}
	localShip = cameraTargetShip = &shipList[0];
	worldState->frameTime = worldState->lastFrameTime = 1000;	// 10 s after the start
	World_Prepare();
	worldState->frameTime = 1000;
	GuardCollisionMap();

	CheckEdges(localShip);
	CheckBonus(localShip);
	CheckCollisions(localShip);
	printf("done\n");
	fflush(stdout);
	_Exit(gFailures != 0);	// not back to the main menu
}

OSErr Demo_Play()
{
	return Demo_PracticeFlyThrough();
}
