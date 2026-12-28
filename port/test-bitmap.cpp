// Bitmaps and backgrounds whose size is not a power of two (#89), as the ship preview of the Browser: 312x178 pixels at (80, 165).
// Draws them in the game's window and compares every pixel of it:
// - QADrawBitmap at 1:1 shows each pixel of the image, edges included, and nothing next to it, from RGBA pixels and from a part of
//   a larger GWorld, whose other pixels must not show;
// - the image-buffer copy shows its image the same way in a context of that size;
// - an image of one colour is of that colour up to its edges when it is scaled: the unused part of its texture does not show.
// The images are noise, so that a shifted, mirrored or filtered picture differs. With MESA_GL_VERSION_OVERRIDE set, checks first
// that the driver really refuses such sizes. Exits 0 or 1, also on a crash or a timeout.

#include <algorithm>
#include <csignal>
#include <random>
#include <unistd.h>
#include <vector>

#define main WaterRace_Main
#include "Boot.cp"
#undef main

#include "RAVE.h"

struct Pixel { unsigned char r, g, b; };

static const int	kLeft = 80, kTop = 165, kWidth = 312, kHeight = 178;
static const Pixel	kAround = {255, 0, 255};

static int						gFailures = 0;
static std::vector<UInt32>		gBackground;

static void Expect(bool ok, const char* message)
{
	if(!ok) {
		fprintf(stderr, "FAIL: %s\n", message);
		++gFailures;
	}
}

// Compares the whole window with image, width x height at (left, top), and kAround everywhere else.
static void CheckWindow(const char* message, const std::vector<Pixel>& image, int left, int top, int width, int height)
{
	std::vector<unsigned char>	window(kWindowWidth * kWindowHeight * 4);
	int							wrong = 0;

	glReadBuffer(GL_BACK);
	glPixelStorei(GL_PACK_ALIGNMENT, 1);
	glReadPixels(0, 0, kWindowWidth, kWindowHeight, GL_RGBA, GL_UNSIGNED_BYTE, window.data());
	for(int y = 0; y < kWindowHeight; ++y)
	for(int x = 0; x < kWindowWidth; ++x) {
		bool					inside = x >= left && x < left + width && y >= top && y < top + height;
		Pixel					expected = inside ? image[(y - top) * width + x - left] : kAround;
		const unsigned char*	p = &window[((kWindowHeight - 1 - y) * kWindowWidth + x) * 4];

		if((p[0] != expected.r || p[1] != expected.g || p[2] != expected.b) && wrong++ == 0)
		fprintf(stderr, "FAIL: %s: pixel (%d, %d) is %d,%d,%d, expected %d,%d,%d\n", message, x - left, y - top, p[0], p[1], p[2],
			expected.r, expected.g, expected.b);
	}
	if(wrong != 0) {
		fprintf(stderr, "FAIL: %s: %d wrong pixels\n", message, wrong);
		++gFailures;
	}
}

static void CopyBackground(const TQADrawContext*, const TQADevice* buffer, const TQARect*, void*)
{
	const TQADeviceMemory&	memory = buffer->device.memoryDevice;

	for(int y = 0; y < kHeight; ++y)
	memcpy((char*) memory.baseAddr + y * memory.rowBytes, &gBackground[y * kWidth], kWidth * 4);
}

static void DrawBitmap(TQAEngine* engine, TQADrawContext* context, long format, long width, long height, long rowBytes, void* pixels,
	float left, float top, float scale)
{
	TQAImage		image = {width, height, rowBytes, (Ptr) pixels};
	TQABitmap*		bitmap = nil;
	TQAVGouraud		corner = {};

	if(QABitmapNew(engine, kQABitmap_None, format, &image, &bitmap) != kQANoErr) {
		Expect(false, "QABitmapNew");
		return;
	}
	corner.x = left;
	corner.y = top;
	corner.invW = corner.a = 1;
	QASetFloat(context, kQATag_BitmapScale_x, scale);
	QASetFloat(context, kQATag_BitmapScale_y, scale);
	QARenderStart(context, nil, nil);	// clears the window to kAround
	QADrawBitmap(context, &corner, bitmap);
	QABitmapDelete(engine, bitmap);
}

int main()
{
	TQARect					window = {0, 0, kWindowWidth, kWindowHeight},
							preview = {kLeft, kTop, kLeft + kWidth, kTop + kHeight};
	TQAEngine*				engine = QADeviceGetFirstEngine(nil);
	TQADrawContext			*context,
							*small;
	TQANoticeMethod			method;
	std::mt19937			random(1);
	std::vector<Pixel>		noise(kWidth * kHeight);
	std::vector<unsigned char>	rgba,
							gworld(kWindowWidth * kWindowHeight * 4, 0xFF);	// white around the part to draw

	for(int sig : {SIGSEGV, SIGABRT, SIGFPE, SIGALRM})
	signal(sig, [](int) {
		static const char	message[] = "FAIL: crash or timeout\n";

		(void) !write(STDERR_FILENO, message, sizeof(message) - 1);
		_exit(1);
	});
	alarm(120);

	Pomme::Init();
	if(!Boot_InitGL()) {
		fprintf(stderr, "FAIL: no GL window\n");
		return 1;
	}
	while(glGetError() != GL_NO_ERROR)
	;
	if(getenv("MESA_GL_VERSION_OVERRIDE") != nil) {
		glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 3, 5, 0, GL_RGBA, GL_UNSIGNED_BYTE, nil);
		if(glGetError() != GL_INVALID_VALUE) {
			fprintf(stderr, "FAIL: the driver accepts a 3x5 texture, so this test proves nothing\n");
			return 1;
		}
	}

	for(Pixel& p : noise)
	p = {(unsigned char) random(), (unsigned char) random(), (unsigned char) random()};
	for(const Pixel& p : noise)
	rgba.insert(rgba.end(), {p.r, p.g, p.b, 255});
	for(int i = 0; i < kWidth * kHeight; ++i) {
		const unsigned char	argb[4] = {255, noise[i].r, noise[i].g, noise[i].b};
		memcpy(&gworld[((kTop + i / kWidth) * kWindowWidth + kLeft + i % kWidth) * 4], argb, 4);
	}

	if(QADrawContextNew(nil, &window, nil, engine, 0, &context) != kQANoErr || QADrawContextNew(nil, &preview, nil, engine, 0, &small) != kQANoErr) {
		fprintf(stderr, "FAIL: no draw context\n");
		return 1;
	}
	QASetInt(context, kQATag_ZFunction, kQAZFunction_None);
	QASetFloat(context, kQATag_ColorBG_r, 1);
	QASetFloat(context, kQATag_ColorBG_g, 0);
	QASetFloat(context, kQATag_ColorBG_b, 1);

	DrawBitmap(engine, context, kQAPixel_ARGB32, kWidth, kHeight, kWidth * 4, rgba.data(), kLeft, kTop, 1);
	CheckWindow("RGBA bitmap at 1:1", noise, kLeft, kTop, kWidth, kHeight);
	DrawBitmap(engine, context, kQAPixel_RGB32, kWidth, kHeight, kWindowWidth * 4, &gworld[(kTop * kWindowWidth + kLeft) * 4], kLeft, kTop, 1);
	CheckWindow("part of a GWorld at 1:1", noise, kLeft, kTop, kWidth, kHeight);

	QARenderStart(context, nil, nil);
	gBackground.resize(kWidth * kHeight);
	for(int y = 0; y < kHeight; ++y)
	memcpy(&gBackground[y * kWidth], &gworld[((kTop + y) * kWindowWidth + kLeft) * 4], kWidth * 4);
	method.bufferNoticeMethod = CopyBackground;
	QASetNoticeMethod(small, kQAMethod_ImageBufferInitialize, method, nil);
	QARenderStart(small, nil, nil);
	CheckWindow("image-buffer copy", noise, kLeft, kTop, kWidth, kHeight);

	std::vector<UInt32>		plain(kWidth * kHeight, 0xFFFFFFFF);
	for(float scale : {0.5f, 1.5f, 2.0f}) {
		char				message[64];
		int					width = kWidth * scale,
							height = kHeight * scale;

		snprintf(message, sizeof(message), "white bitmap at %g:1", scale);
		DrawBitmap(engine, context, kQAPixel_ARGB32, kWidth, kHeight, kWidth * 4, plain.data(), 8, 8, scale);
		CheckWindow(message, std::vector<Pixel>(width * height, Pixel{255, 255, 255}), 8, 8, width, height);
	}

	Expect(glGetError() == GL_NO_ERROR, "a GL error");
	QADrawContextDelete(small);
	QADrawContextDelete(context);
	SDL_Quit();
	if(gFailures == 0)
	printf("OK\n");
	return gFailures ? 1 : 0;
}
